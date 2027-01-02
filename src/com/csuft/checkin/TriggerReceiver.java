package com.csuft.checkin;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import org.json.JSONArray;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 闹钟班次 / 开机完成 / 窗口后复核 / 后台心跳 / 换票。
 * 多账号：按列表顺序 1..N 执行；停用账号跳过；单个失败继续后面的账号，最后汇总。
 */
public class TriggerReceiver extends BroadcastReceiver {

    public static final String ACTION_RUN = "com.csuft.checkin.ACTION_RUN";
    /** 单次后台广播的换票时间预算；到点立即用闹钟接力，避免被系统 60 秒上限掐断 */
    private static final long EXCHANGE_ROUND_BUDGET_MS = 20_000L;
    /** 补换在途标记：上一轮没结束时不再叠线程，由它在结束时排下一棒 */
    private static final AtomicBoolean RETRY_RUNNING = new AtomicBoolean(false);
    private static volatile long retryRunningSince = 0;

    @Override
    public void onReceive(final Context ctx, Intent it) {
        Store.migrate(ctx);
        final boolean boot = Intent.ACTION_BOOT_COMPLETED.equals(it.getAction());
        final boolean recheck = it.getBooleanExtra("recheck", false);
        final boolean heartbeat = it.getBooleanExtra("heartbeat", false);
        final boolean keepalive = it.getBooleanExtra("keepalive", false);
        final boolean exchange = it.getBooleanExtra("exchange", false);
        final boolean exchangeRetry = it.getBooleanExtra("exchangeRetry", false);
        final boolean retry = it.getBooleanExtra("retry", false);

        if (exchange) {
            Store.addLog(ctx, "换票闹钟：触发");
            final PendingResult pr = goAsync();
            final Context app = ctx.getApplicationContext();
            new Thread(new Runnable() {
                @Override
                public void run() {
                    try {
                        // 先排下一轮再干活：本轮广播被系统掐掉也不会断掉整条换票链
                        if (Store.accountCount(app) > 0) {
                            CheckinScheduler.armExchange(app, CheckinScheduler.EXCHANGE_INTERVAL_MS);
                        } else {
                            CheckinScheduler.cancelExchange(app);
                        }
                        exchangeAll(app);
                    } finally {
                        pr.finish();
                    }
                }
            }).start();
            return;
        }

        if (exchangeRetry) {
            final long now = System.currentTimeMillis();
            if (RETRY_RUNNING.get() && now - retryRunningSince < 120_000L) {
                Store.addLog(ctx, "换票补换：上一轮仍在执行，稍后继续");
                CheckinScheduler.armExchangeRetryWatchdog(ctx);
                return;
            }
            RETRY_RUNNING.set(true);
            retryRunningSince = now;
            final PendingResult pr = goAsync();
            final Context app = ctx.getApplicationContext();
            new Thread(new Runnable() {
                @Override
                public void run() {
                    try {
                        Store.addLog(app, "换票补换：触发");
                        exchangeRetryAll(app);
                    } finally {
                        RETRY_RUNNING.set(false);
                        pr.finish();
                    }
                }
            }).start();
            return;
        }

        if (keepalive) {
            CheckinScheduler.armKeepAlive(ctx);
            final PendingResult pr = goAsync();
            final Context app = ctx.getApplicationContext();
            new Thread(new Runnable() {
                @Override
                public void run() {
                    try {
                        touchAll(app);
                    } finally {
                        pr.finish();
                    }
                }
            }).start();
            return;
        }

        if (heartbeat) {
            Store.addLog(ctx, "心跳（后台存活）");
            CheckinScheduler.armHeartbeat(ctx);
            if (Store.hasLoggedIn(ctx) && !CheckinScheduler.inWindowNow()) {
                final Context app = ctx.getApplicationContext();
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        touchAll(app);
                    }
                }).start();
            }
            if (Store.auto(ctx) && Store.hasLoggedIn(ctx) && CheckinScheduler.inWindowNow()) {
                if (System.currentTimeMillis() - Store.lastAttempt(ctx) >= 90000) {
                    runAsync(ctx, false);
                } else {
                    Store.addLog(ctx, "心跳：距上次执行不足 90 秒，跳过打卡");
                }
            }
            return;
        }

        CheckinScheduler.scheduleAll(ctx);
        if (boot) {
            Store.addLog(ctx, "开机完成广播到达（闹钟已重挂）");
        }
        String label = recheck ? "复核班次" : (retry ? "重试班次"
                : (it.hasExtra("slot") ? "班次 " + fmtSlot(it.getIntExtra("slot", 0)) : "班次"));
        Store.addLog(ctx, label + " 触发");

        if (!Store.auto(ctx)) {
            Store.addLog(ctx, label + "：自动开关关闭，跳过");
            return;
        }
        if (!Store.hasAccounts(ctx)) {
            Store.addLog(ctx, label + "：没有账号，跳过");
            return;
        }
        if (!Store.hasLoggedIn(ctx)) {
            Store.addLog(ctx, label + "：没有已登录账号，跳过");
            return;
        }
        if (recheck && !Store.recheck(ctx)) {
            return;
        }
        if (boot) {
            if (recheck || !CheckinScheduler.inWindowNow()) {
                return;
            }
        }
        runAsync(ctx, recheck);
    }

    private void runAsync(final Context ctx, final boolean recheck) {
        final PendingResult pr = goAsync();
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    if (recheck) {
                        doRecheck(ctx);
                    } else {
                        doCheckin(ctx);
                    }
                } finally {
                    pr.finish();
                }
            }
        }).start();
    }

    private static String fmtSlot(int m) {
        return String.format(java.util.Locale.US, "%02d:%02d", m / 60, m % 60);
    }

    /** 所有已登录账号按顺序轻触 CAS 会话（保活），不换票。 */
    private static void touchAll(Context ctx) {
        synchronized (Store.ACCOUNT_LOCK) {
            String prev = Store.activePhone(ctx);
            JSONArray arr = Store.accounts(ctx);
            for (int i = 0; i < arr.length(); i++) {
                String phone = arr.optString(i);
                if (!Store.enabled(ctx, phone) || !Store.isLoggedIn(ctx, phone)
                        || Store.tgcDead(ctx, phone)) {
                    continue;
                }
                Store.setActive(ctx, phone);
                if (!phone.equals(Store.activePhone(ctx))) {
                    continue;
                }
                Auth.touchSession(ctx);
            }
            if (!prev.isEmpty()) {
                Store.setActive(ctx, prev);
            }
        }
    }

    /** 固定 2 小时一轮：所有启用且已登录账号按顺序同时换票；失败账号立即接力重试。 */
    private static void exchangeAll(Context ctx) {
        JSONArray arr = Store.accounts(ctx);
        if (arr.length() == 0) {
            Store.addLog(ctx, "换票闹钟：没有账号，跳过");
            CheckinScheduler.cancelExchange(ctx);
            return;
        }
        int ok = 0;
        int fail = 0;
        int skip = 0;
        boolean cutShort = false;
        StringBuilder retryTags = new StringBuilder();
        StringBuilder loginTags = new StringBuilder();
        synchronized (Store.ACCOUNT_LOCK) {
            long deadline = System.currentTimeMillis() + EXCHANGE_ROUND_BUDGET_MS;
            CheckinScheduler.armExchangeRetryWatchdog(ctx);
            String prev = Store.activePhone(ctx);
            for (int i = 0; i < arr.length(); i++) {
                if (System.currentTimeMillis() >= deadline) {
                    cutShort = true;
                    Store.addLog(ctx, "换票：本轮时间用尽，剩余账号立即进入下一轮");
                    for (int j = i; j < arr.length(); j++) {
                        String rest = arr.optString(j);
                        Store.setActive(ctx, rest);
                        if (!rest.equals(Store.activePhone(ctx))) {
                            continue;
                        }
                        if (Store.enabled(ctx, rest) && Store.isLoggedIn(ctx)
                                && !Store.tgc(ctx).isEmpty()) {
                            Store.setExchangeFail(ctx, rest, true);
                            appendTag(retryTags, String.valueOf(j + 1) + "号");
                        }
                    }
                    break;
                }
                String phone = arr.optString(i);
                String tag = String.valueOf(i + 1) + "号";
                if (!Store.enabled(ctx, phone)) {
                    Store.addLog(ctx, "换票闹钟：" + tag + " 已停用，跳过");
                    skip++;
                    continue;
                }
                Store.setActive(ctx, phone);
                if (!phone.equals(Store.activePhone(ctx))) {
                    Store.addLog(ctx, "换票闹钟：" + tag + " 账号已变更，跳过");
                    continue;
                }
                if (!Store.isLoggedIn(ctx)) {
                    Store.setExchangeFail(ctx, phone, false);
                    Store.addLog(ctx, "换票闹钟：" + tag + " 未登录，跳过");
                    skip++;
                    continue;
                }
                if (Store.tgcDead(ctx, phone)) {
                    Store.setExchangeFail(ctx, phone, false);
                    skip++;
                    continue;
                }
                if (Store.tgc(ctx).isEmpty()) {
                    Store.setExchangeFail(ctx, phone, false);
                    Store.setTgcDead(ctx, phone, true);
                    Store.addLog(ctx, "换票闹钟：" + tag + " 没有登录会话，需重新登录");
                    fail++;
                    appendTag(loginTags, tag);
                    continue;
                }
                try {
                    Auth.silentRenewFast(ctx, deadline);
                    Store.setExchangeFail(ctx, phone, false);
                    Store.setTgcDead(ctx, phone, false);
                    ok++;
                    Store.addLog(ctx, "换票闹钟：" + tag + " 成功，有效期至 "
                            + Store.fmt(Store.refreshExp(ctx) * 1000, "MM-dd HH:mm"));
                } catch (Auth.NeedLogin e) {
                    fail++;
                    Store.setExchangeFail(ctx, phone, false);
                    Store.setTgcDead(ctx, phone, true);
                    appendTag(loginTags, tag);
                    Store.addLog(ctx, "换票闹钟：" + tag + " 需要重新登录（" + e.getMessage() + "）");
                } catch (Exception e) {
                    fail++;
                    Store.setExchangeFail(ctx, phone, true);
                    appendTag(retryTags, tag);
                    Store.addLog(ctx, "换票闹钟：" + tag + " 失败（" + e.getMessage() + "）");
                }
            }
            if (!prev.isEmpty()) {
                Store.setActive(ctx, prev);
            }
        }
        Store.addLog(ctx, "换票完成：成功 " + ok + "，失败 " + fail + "，跳过 " + skip
                + (cutShort ? "（本轮已到时间上限）" : ""));
        if (retryTags.length() > 0) {
            Store.addLog(ctx, "换票补换：立即继续（直到成功）");
            CheckinScheduler.armExchangeRetry(ctx, 0);
        } else {
            CheckinScheduler.cancelExchangeRetryWatchdog(ctx);
        }
        if (loginTags.length() > 0) {
            Notify.done(ctx, loginTags + " 登录会话已失效，请抽空重新登录（现有令牌到期前打卡不受影响）。");
        }
        warnExpiringTokens(ctx, arr, System.currentTimeMillis());
    }

    /** 只补换失败的账号，成功账号不重复换；不等待，轮转起点避免慢账号饿死后面的账号。 */
    private static void exchangeRetryAll(Context ctx) {
        StringBuilder failedTags = new StringBuilder();
        StringBuilder loginTags = new StringBuilder();
        int ok = 0;
        int fail = 0;
        boolean cutShort = false;
        synchronized (Store.ACCOUNT_LOCK) {
            long deadline = System.currentTimeMillis() + EXCHANGE_ROUND_BUDGET_MS;
            String prev = Store.activePhone(ctx);
            JSONArray arr = Store.accounts(ctx);
            List<String> targets = new ArrayList<>();
            List<String> tags = new ArrayList<>();
            for (int i = 0; i < arr.length(); i++) {
                String phone = arr.optString(i);
                if (Store.exchangeFail(ctx, phone)) {
                    targets.add(phone);
                    tags.add(String.valueOf(i + 1) + "号");
                }
            }
            if (targets.isEmpty()) {
                Store.setRetryCursor(ctx, 0);
                Store.addLog(ctx, "换票补换：没有待补换的账号，跳过");
                CheckinScheduler.cancelExchangeRetryWatchdog(ctx);
                if (!prev.isEmpty()) {
                    Store.setActive(ctx, prev);
                }
                return;
            }
            CheckinScheduler.armExchangeRetryWatchdog(ctx);
            int start = Store.retryCursor(ctx) % targets.size();
            if (start < 0) {
                start = 0;
            }
            for (int k = 0; k < targets.size(); k++) {
                if (System.currentTimeMillis() >= deadline) {
                    cutShort = true;
                    break;
                }
                int idx = (start + k) % targets.size();
                String phone = targets.get(idx);
                String tag = tags.get(idx);
                // 先把下轮起点挪到下一个账号：本轮慢账号吃满预算也不会饿死后面的账号
                Store.setRetryCursor(ctx, (idx + 1) % targets.size());
                if (!Store.enabled(ctx, phone)) {
                    Store.setExchangeFail(ctx, phone, false);
                    Store.addLog(ctx, "换票补换：" + tag + " 已停用，取消补换");
                    continue;
                }
                Store.setActive(ctx, phone);
                if (!phone.equals(Store.activePhone(ctx))) {
                    Store.addLog(ctx, "换票补换：" + tag + " 账号已变更，跳过");
                    continue;
                }
                if (!Store.isLoggedIn(ctx) || Store.tgc(ctx).isEmpty()) {
                    Store.setExchangeFail(ctx, phone, false);
                    if (Store.isLoggedIn(ctx) && !Store.tgcDead(ctx, phone)) {
                        appendTag(loginTags, tag);
                    }
                    if (Store.isLoggedIn(ctx)) {
                        Store.setTgcDead(ctx, phone, true);
                    }
                    fail++;
                    Store.addLog(ctx, "换票补换：" + tag + " 需要重新登录，取消补换");
                    continue;
                }
                try {
                    Auth.silentRenewFast(ctx, deadline);
                    Store.setExchangeFail(ctx, phone, false);
                    Store.setTgcDead(ctx, phone, false);
                    ok++;
                    Store.addLog(ctx, "换票补换：" + tag + " 成功，有效期至 "
                            + Store.fmt(Store.refreshExp(ctx) * 1000, "MM-dd HH:mm"));
                } catch (Auth.NeedLogin e) {
                    Store.setExchangeFail(ctx, phone, false);
                    if (!Store.tgcDead(ctx, phone)) {
                        appendTag(loginTags, tag);
                    }
                    Store.setTgcDead(ctx, phone, true);
                    fail++;
                    Store.addLog(ctx, "换票补换：" + tag + " 需要重新登录（" + e.getMessage() + "）");
                } catch (Exception e) {
                    fail++;
                    appendTag(failedTags, tag);
                    Store.addLog(ctx, "换票补换：" + tag + " 仍失败（" + e.getMessage() + "）");
                }
            }
            if (!prev.isEmpty()) {
                Store.setActive(ctx, prev);
            }
        }
        if (ok == 0 && fail == 0 && !cutShort) {
            Store.addLog(ctx, "换票补换：没有待补换的账号，跳过");
            CheckinScheduler.cancelExchangeRetryWatchdog(ctx);
            return;
        }
        Store.addLog(ctx, "换票补换完成：成功 " + ok + "，失败 " + fail
                + (cutShort ? "（本轮已到时间上限）" : ""));
        if (failedTags.length() > 0 || cutShort) {
            Store.addLog(ctx, "换票补换：仍未成功，立即继续");
            CheckinScheduler.armExchangeRetry(ctx, 0);
        } else {
            CheckinScheduler.cancelExchangeRetryWatchdog(ctx);
        }
        // 连续失败超过 10 分钟：只提醒一次，不停止重试
        StringBuilder slowTags = new StringBuilder();
        long now = System.currentTimeMillis();
        JSONArray all = Store.accounts(ctx);
        for (int i = 0; i < all.length(); i++) {
            String phone = all.optString(i);
            if (!Store.exchangeFail(ctx, phone)) {
                continue;
            }
            long since = Store.exchangeFailSince(ctx, phone);
            if (since > 0 && now - since >= 10 * 60 * 1000L
                    && !Store.exchangeFailNotified(ctx, phone)) {
                Store.setExchangeFailNotified(ctx, phone, true);
                appendTag(slowTags, String.valueOf(i + 1) + "号");
            }
        }
        if (slowTags.length() > 0) {
            Notify.done(ctx, slowTags + " 已连续换票失败超过 10 分钟，仍在自动重试；"
                    + "如持续失败请重新登录或检查网络。");
        }
        if (loginTags.length() > 0) {
            Notify.done(ctx, loginTags + " 登录会话已失效，请抽空重新登录（现有令牌到期前打卡不受影响）。");
        }
        warnExpiringTokens(ctx, all, now);
    }

    private static void warnExpiringTokens(Context ctx, JSONArray arr, long now) {
        StringBuilder expTags = new StringBuilder();
        long minExpMs = Long.MAX_VALUE;
        for (int i = 0; i < arr.length(); i++) {
            String phone = arr.optString(i);
            if (!Store.enabled(ctx, phone) || !Store.isLoggedIn(ctx, phone)) {
                continue;
            }
            long expSec = Store.refreshExp(ctx, phone);
            if (expSec <= 0) {
                continue;
            }
            long expMs = expSec * 1000L;
            if (expMs > now && expMs - now <= 24L * 3600 * 1000
                    && Store.refreshWarnedExp(ctx, phone) != expSec) {
                Store.setRefreshWarnedExp(ctx, phone, expSec);
                appendTag(expTags, String.valueOf(i + 1) + "号");
                if (expMs < minExpMs) {
                    minExpMs = expMs;
                }
            }
        }
        if (expTags.length() > 0) {
            Notify.done(ctx, expTags + " 打卡令牌将在 24 小时内到期（最早至 "
                    + Store.fmt(minExpMs, "MM-dd HH:mm") + "），请尽快重新短信登录。");
        }
    }

    private static void appendTag(StringBuilder sb, String tag) {
        if (sb.length() > 0) {
            sb.append("、");
        }
        sb.append(tag);
    }

    private void doCheckin(Context ctx) {
        Store.setLastAttempt(ctx, System.currentTimeMillis());
        Store.addLog(ctx, "自动打卡：执行中…");
        JSONArray arr = Store.accounts(ctx);
        StringBuilder sb = new StringBuilder();
        boolean anyFail = false;
        boolean loginIssue = false;
        int enabledCount = 0;
        synchronized (Store.ACCOUNT_LOCK) {
            String prev = Store.activePhone(ctx);
            for (int i = 0; i < arr.length(); i++) {
                String phone = arr.optString(i);
                String tag = String.valueOf(i + 1) + "号";
                if (!Store.enabled(ctx, phone)) {
                    append(sb, tag + " 已停用");
                    continue;
                }
                Store.setActive(ctx, phone);
                if (!phone.equals(Store.activePhone(ctx))) {
                    append(sb, tag + " 账号已变更");
                    continue;
                }
                enabledCount++;
                if (!Store.isLoggedIn(ctx)) {
                    append(sb, tag + " 未登录");
                    loginIssue = true;
                    continue;
                }
                try {
                    String token = Auth.getValidToken(ctx);
                    CheckinCore.Res res = CheckinCore.runOnce(token, false, null);
                    append(sb, tag + " " + res.msg);
                    if (!res.ok) {
                        anyFail = true;
                    }
                } catch (Auth.NeedLogin e) {
                    append(sb, tag + " 登录失效");
                    loginIssue = true;
                } catch (Exception e) {
                    append(sb, tag + " 执行异常：" + e.getMessage());
                    anyFail = true;
                }
            }
            if (!prev.isEmpty()) {
                Store.setActive(ctx, prev);
            }
        }
        if (enabledCount == 0) {
            append(sb, "没有启用的账号");
        }
        String msg = sb.toString();
        boolean ok = enabledCount > 0 && !anyFail && !loginIssue;
        Store.setLast(ctx, ok, msg);
        Store.addRecord(ctx, ok, msg);
        Store.addLog(ctx, "自动打卡：" + msg);
        Notify.done(ctx, msg);
        if (anyFail && CheckinScheduler.inWindowNow()) {
            int n = Store.incRetry(ctx);
            if (n <= 3) {
                CheckinScheduler.retrySoon(ctx, 25);
            }
        }
    }

    /** 22:35 窗口结束后复核：所有启用账号按顺序只查询，汇总通知。 */
    private void doRecheck(Context ctx) {
        JSONArray arr = Store.accounts(ctx);
        StringBuilder sb = new StringBuilder();
        boolean allOk = true;
        int enabledCount = 0;
        synchronized (Store.ACCOUNT_LOCK) {
            String prev = Store.activePhone(ctx);
            for (int i = 0; i < arr.length(); i++) {
                String phone = arr.optString(i);
                String tag = String.valueOf(i + 1) + "号";
                if (!Store.enabled(ctx, phone)) {
                    append(sb, tag + " 已停用");
                    continue;
                }
                Store.setActive(ctx, phone);
                if (!phone.equals(Store.activePhone(ctx))) {
                    append(sb, tag + " 账号已变更");
                    allOk = false;
                    continue;
                }
                enabledCount++;
                if (!Store.isLoggedIn(ctx)) {
                    append(sb, tag + " 未登录");
                    allOk = false;
                    continue;
                }
                try {
                    CheckinCore.Res r = CheckinCore.queryStatus(Auth.getValidToken(ctx));
                    if (r.ok) {
                        append(sb, tag + " 已打卡"
                                + (r.signTime.isEmpty() ? "" : "（" + r.signTime + "）"));
                    } else if (r.msg.startsWith("查询失败")) {
                        append(sb, tag + " 查询失败："
                                + r.msg.substring("查询失败：".length()));
                        allOk = false;
                    } else {
                        append(sb, tag + " 未打卡");
                        allOk = false;
                    }
                } catch (Auth.NeedLogin e) {
                    append(sb, tag + " 登录失效");
                    allOk = false;
                } catch (Exception e) {
                    append(sb, tag + " 查询异常：" + e.getMessage());
                    allOk = false;
                }
            }
            if (!prev.isEmpty()) {
                Store.setActive(ctx, prev);
            }
        }
        if (enabledCount == 0) {
            append(sb, "没有启用的账号");
            allOk = false;
        }
        String msg = sb.toString();
        Store.setLast(ctx, allOk, msg);
        Store.addRecord(ctx, allOk, msg);
        Store.addLog(ctx, "复核：" + msg);
        Notify.done(ctx, msg);
    }

    private static void append(StringBuilder sb, String text) {
        if (sb.length() > 0) {
            sb.append("；");
        }
        sb.append(text);
    }
}

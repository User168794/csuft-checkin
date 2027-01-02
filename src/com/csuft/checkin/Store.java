package com.csuft.checkin;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** 本地存储：多账号列表（每账号独立令牌/TGC）+ 全局开关/记录/日志 */
final class Store {

    /** 账号切换锁：打卡、复核、换票循环在切换“当前账号”时使用 */
    static final Object ACCOUNT_LOCK = new Object();

    private static final int MAX_ACCOUNTS = 20;
    private static final String K_ACCOUNTS = "accounts";
    private static final String K_ACTIVE = "active_phone";
    private static final String[] ACCOUNT_KEYS = {
            "access", "refresh", "access_exp", "refresh_exp", "tgc_enc",
            "tgc_touch", "last_renew", "last_renew_ok", "tgc_saved_at",
            "tgc_ok_at", "tgc_fail_at", "tgc_7d_logged", "enabled", "note"
    };

    private Store() {
    }

    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences("checkin", Context.MODE_PRIVATE);
    }

    private static String active(Context c) {
        String a = sp(c).getString(K_ACTIVE, "");
        if (!a.isEmpty()) {
            JSONArray arr = accounts(c);
            for (int i = 0; i < arr.length(); i++) {
                if (a.equals(arr.optString(i))) {
                    return a;
                }
            }
        }
        JSONArray arr = accounts(c);
        if (arr.length() > 0) {
            a = arr.optString(0, "");
            if (!a.isEmpty()) {
                sp(c).edit().putString(K_ACTIVE, a).apply();
            }
        }
        return a;
    }

    private static String key(Context c, String name) {
        String a = active(c);
        return a.isEmpty() ? "noacct_" + name : "acct_" + a + "_" + name;
    }

    // ---------- 账号列表 ----------
    static JSONArray accounts(Context c) {
        try {
            return new JSONArray(sp(c).getString(K_ACCOUNTS, "[]"));
        } catch (Exception e) {
            return new JSONArray();
        }
    }

    static int accountCount(Context c) {
        return accounts(c).length();
    }

    static boolean hasAccounts(Context c) {
        return accountCount(c) > 0;
    }

    static boolean hasAccount(Context c, String phone) {
        JSONArray arr = accounts(c);
        for (int i = 0; i < arr.length(); i++) {
            if (phone.equals(arr.optString(i))) {
                return true;
            }
        }
        return false;
    }

    static void setActive(Context c, String phone) {
        if (phone == null || phone.isEmpty() || !hasAccount(c, phone)) {
            return;
        }
        sp(c).edit().putString(K_ACTIVE, phone).apply();
    }

    static String activePhone(Context c) {
        return active(c);
    }

    /** 添加账号并放到列表末尾；已存在返回 false。最多 20 个。 */
    static boolean addAccount(Context c, String phone) {
        if (phone == null || phone.isEmpty()) {
            return false;
        }
        JSONArray arr = accounts(c);
        for (int i = 0; i < arr.length(); i++) {
            if (phone.equals(arr.optString(i))) {
                return false;
            }
        }
        if (arr.length() >= MAX_ACCOUNTS) {
            return false;
        }
        arr.put(phone);
        sp(c).edit().putString(K_ACCOUNTS, arr.toString()).apply();
        if (active(c).isEmpty()) {
            setActive(c, phone);
        }
        return true;
    }

    static void removeAccount(Context c, String phone) {
        JSONArray arr = accounts(c);
        JSONArray out = new JSONArray();
        for (int i = 0; i < arr.length(); i++) {
            String p = arr.optString(i);
            if (!phone.equals(p)) {
                out.put(p);
            }
        }
        SharedPreferences.Editor e = sp(c).edit();
        e.putString(K_ACCOUNTS, out.toString());
        String prefix = "acct_" + phone + "_";
        for (String k : sp(c).getAll().keySet()) {
            if (k.startsWith(prefix)) {
                e.remove(k);
            }
        }
        if (phone.equals(sp(c).getString(K_ACTIVE, ""))) {
            e.putString(K_ACTIVE, out.length() > 0 ? out.optString(0) : "");
        }
        e.apply();
    }

    static void moveAccount(Context c, String phone, int delta) {
        JSONArray arr = accounts(c);
        List<String> list = new ArrayList<>();
        for (int i = 0; i < arr.length(); i++) {
            list.add(arr.optString(i));
        }
        int from = list.indexOf(phone);
        int to = from + delta;
        if (from < 0 || to < 0 || to >= list.size()) {
            return;
        }
        String tmp = list.get(from);
        list.set(from, list.get(to));
        list.set(to, tmp);
        JSONArray out = new JSONArray();
        for (String p : list) {
            out.put(p);
        }
        sp(c).edit().putString(K_ACCOUNTS, out.toString()).apply();
    }

    static boolean enabled(Context c, String phone) {
        return sp(c).getBoolean("acct_" + phone + "_enabled", true);
    }

    static void setEnabled(Context c, String phone, boolean b) {
        SharedPreferences.Editor e = sp(c).edit()
                .putBoolean("acct_" + phone + "_enabled", b);
        if (!b) {
            e.remove("acct_" + phone + "_exchange_fail")
                    .remove("acct_" + phone + "_exchange_fail_since")
                    .remove("acct_" + phone + "_exchange_fail_notified");
        }
        e.apply();
    }

    static String note(Context c, String phone) {
        return sp(c).getString("acct_" + phone + "_note", "");
    }

    static void setNote(Context c, String phone, String note) {
        sp(c).edit().putString("acct_" + phone + "_note", note == null ? "" : note).apply();
    }

    /** 旧单账号数据迁移为 1 号；只在第一次进入时执行。 */
    static void migrate(Context c) {
        SharedPreferences p = sp(c);
        if (!p.contains(K_ACCOUNTS)) {
            String phone = p.getString("phone", "");
            String refresh = p.getString("refresh", "");
            if (!phone.isEmpty() && !refresh.isEmpty()) {
                JSONArray arr = new JSONArray();
                arr.put(phone);
                SharedPreferences.Editor e = p.edit();
                e.putString(K_ACCOUNTS, arr.toString());
                e.putString(K_ACTIVE, phone);
                for (String k : ACCOUNT_KEYS) {
                    Object v = p.getAll().get(k);
                    if (v == null) {
                        continue;
                    }
                    String nk = "acct_" + phone + "_" + k;
                    if (v instanceof String) {
                        e.putString(nk, (String) v);
                    } else if (v instanceof Long) {
                        e.putLong(nk, (Long) v);
                    } else if (v instanceof Boolean) {
                        e.putBoolean(nk, (Boolean) v);
                    }
                }
                for (String k : ACCOUNT_KEYS) {
                    e.remove(k);
                }
                e.remove("phone");
                e.remove("next_exchange");
                e.apply();
                addLog(c, "账号列表：已从单账号迁移为 1 号，需要 2 小时内换票一次");
            } else {
                p.edit().putString(K_ACCOUNTS, "[]").apply();
            }
        }
        active(c);
    }

    // ---------- 当前账号的令牌/会话 ----------
    static String accessToken(Context c) {
        return sp(c).getString(key(c, "access"), "");
    }

    static long accessExp(Context c) {
        return sp(c).getLong(key(c, "access_exp"), 0);
    }

    static String refreshToken(Context c) {
        return sp(c).getString(key(c, "refresh"), "");
    }

    /** 加密保存 CAS 登录会话（TGC）；成功返回 true */
    static boolean saveTgc(Context c, String tgc) {
        if (tgc == null || tgc.isEmpty()) {
            return false;
        }
        String enc = SecureStore.encrypt(tgc);
        if (enc.isEmpty()) {
            return false;
        }
        sp(c).edit().putString(key(c, "tgc_enc"), enc).apply();
        return true;
    }

    static String tgc(Context c) {
        return SecureStore.decrypt(sp(c).getString(key(c, "tgc_enc"), ""));
    }

    static void clearTgc(Context c) {
        sp(c).edit().remove(key(c, "tgc_enc")).apply();
    }

    static long refreshExp(Context c) {
        return sp(c).getLong(key(c, "refresh_exp"), 0);
    }

    static long refreshExp(Context c, String phone) {
        return sp(c).getLong("acct_" + phone + "_refresh_exp", 0);
    }

    static void setRefreshExp(Context c, long exp) {
        if (exp > 0) {
            sp(c).edit().putLong(key(c, "refresh_exp"), exp).apply();
        }
    }

    static boolean tgcDead(Context c, String phone) {
        return sp(c).getBoolean("acct_" + phone + "_tgc_dead", false);
    }

    static void setTgcDead(Context c, String phone, boolean b) {
        sp(c).edit().putBoolean("acct_" + phone + "_tgc_dead", b).apply();
    }

    static long refreshWarnedExp(Context c, String phone) {
        return sp(c).getLong("acct_" + phone + "_refresh_warned_exp", 0);
    }

    static void setRefreshWarnedExp(Context c, String phone, long exp) {
        sp(c).edit().putLong("acct_" + phone + "_refresh_warned_exp", exp).apply();
    }

    static long lastTouch(Context c) {
        return sp(c).getLong(key(c, "tgc_touch"), 0);
    }

    static void setLastTouch(Context c, long ms) {
        sp(c).edit().putLong(key(c, "tgc_touch"), ms).apply();
    }

    static long lastRenew(Context c) {
        return sp(c).getLong(key(c, "last_renew"), 0);
    }

    static void setLastRenew(Context c, long ms) {
        sp(c).edit().putLong(key(c, "last_renew"), ms).apply();
    }

    static long lastRenewOk(Context c) {
        return sp(c).getLong(key(c, "last_renew_ok"), 0);
    }

    static void setLastRenewOk(Context c, long ms) {
        sp(c).edit().putLong(key(c, "last_renew_ok"), ms).apply();
    }

    static long lastRenewOk(Context c, String phone) {
        return sp(c).getLong("acct_" + phone + "_last_renew_ok", 0);
    }

    /** 该账号最近一轮换票是否失败（等待补换 / 下一轮） */
    static boolean exchangeFail(Context c, String phone) {
        return sp(c).getBoolean("acct_" + phone + "_exchange_fail", false);
    }

    static void setExchangeFail(Context c, String phone, boolean b) {
        SharedPreferences.Editor e = sp(c).edit()
                .putBoolean("acct_" + phone + "_exchange_fail", b);
        if (b) {
            long since = sp(c).getLong("acct_" + phone + "_exchange_fail_since", 0);
            if (!exchangeFail(c, phone) || since <= 0) {
                e.putLong("acct_" + phone + "_exchange_fail_since",
                        System.currentTimeMillis());
                e.putBoolean("acct_" + phone + "_exchange_fail_notified", false);
            }
        } else {
            e.remove("acct_" + phone + "_exchange_fail_since")
                    .remove("acct_" + phone + "_exchange_fail_notified");
        }
        e.apply();
    }

    static long exchangeFailSince(Context c, String phone) {
        return sp(c).getLong("acct_" + phone + "_exchange_fail_since", 0);
    }

    static boolean exchangeFailNotified(Context c, String phone) {
        return sp(c).getBoolean("acct_" + phone + "_exchange_fail_notified", false);
    }

    static void setExchangeFailNotified(Context c, String phone, boolean b) {
        sp(c).edit().putBoolean("acct_" + phone + "_exchange_fail_notified", b).apply();
    }

    /** 补换轮转起点：避免某个慢账号每轮都吃掉全部时间，后面的账号永远轮不到 */
    static int retryCursor(Context c) {
        return sp(c).getInt("exchange_retry_cursor", 0);
    }

    static void setRetryCursor(Context c, int v) {
        sp(c).edit().putInt("exchange_retry_cursor", v).apply();
    }

    /** 全局统一换票时间（所有账号同一时刻） */
    static long nextExchange(Context c) {
        return sp(c).getLong("next_exchange", 0);
    }

    static void setNextExchange(Context c, long ms) {
        sp(c).edit().putLong("next_exchange", ms).apply();
    }

    static long tgcSavedAt(Context c) {
        return sp(c).getLong(key(c, "tgc_saved_at"), 0);
    }

    static void setTgcSavedAt(Context c, long ms) {
        sp(c).edit().putLong(key(c, "tgc_saved_at"), ms).apply();
    }

    static long tgcOkAt(Context c) {
        return sp(c).getLong(key(c, "tgc_ok_at"), 0);
    }

    static void setTgcOkAt(Context c, long ms) {
        sp(c).edit().putLong(key(c, "tgc_ok_at"), ms).apply();
    }

    static long tgcFailAt(Context c) {
        return sp(c).getLong(key(c, "tgc_fail_at"), 0);
    }

    static void setTgcFailAt(Context c, long ms) {
        sp(c).edit().putLong(key(c, "tgc_fail_at"), ms).apply();
    }

    static boolean tgc7dLogged(Context c) {
        return sp(c).getBoolean(key(c, "tgc_7d_logged"), false);
    }

    static void setTgc7dLogged(Context c, boolean b) {
        sp(c).edit().putBoolean(key(c, "tgc_7d_logged"), b).apply();
    }

    static String phone(Context c) {
        return active(c);
    }

    static void setPhone(Context c, String p) {
        if (p == null || p.isEmpty()) {
            return;
        }
        if (!hasAccount(c, p) && !addAccount(c, p)) {
            return;
        }
        setActive(c, p);
    }

    static boolean isLoggedIn(Context c) {
        return !refreshToken(c).isEmpty();
    }

    static boolean isLoggedIn(Context c, String phone) {
        return !sp(c).getString("acct_" + phone + "_refresh", "").isEmpty();
    }

    static boolean hasLoggedIn(Context c) {
        JSONArray arr = accounts(c);
        for (int i = 0; i < arr.length(); i++) {
            if (isLoggedIn(c, arr.optString(i))) {
                return true;
            }
        }
        return false;
    }

    static void saveTokens(Context c, String access, String refresh, long expiresIn) {
        sp(c).edit()
                .putString(key(c, "access"), access)
                .putString(key(c, "refresh"), refresh)
                .putLong(key(c, "access_exp"),
                        System.currentTimeMillis() / 1000 + Math.max(60, expiresIn))
                .apply();
    }

    /** 从备份恢复：access_exp 是绝对秒级时间 */
    static void restoreTokens(Context c, String access, String refresh, long accessExpSec) {
        sp(c).edit()
                .putString(key(c, "access"), access)
                .putString(key(c, "refresh"), refresh)
                .putLong(key(c, "access_exp"), accessExpSec)
                .apply();
    }

    static void clearAuth(Context c) {
        SharedPreferences.Editor e = sp(c).edit();
        for (String k : new String[]{"access", "refresh", "access_exp", "refresh_exp",
                "tgc_enc", "tgc_touch", "last_renew", "last_renew_ok", "exchange_fail",
                "exchange_fail_since", "exchange_fail_notified",
                "tgc_dead", "refresh_warned_exp",
                "tgc_saved_at", "tgc_ok_at", "tgc_fail_at", "tgc_7d_logged"}) {
            e.remove(key(c, k));
        }
        e.apply();
    }

    // ---------- 全局开关/记录/日志 ----------
    static boolean auto(Context c) {
        return sp(c).getBoolean("auto", true);
    }

    static void setAuto(Context c, boolean b) {
        sp(c).edit().putBoolean("auto", b).apply();
    }

    static boolean recheck(Context c) {
        return sp(c).getBoolean("recheck", true);
    }

    static void setRecheck(Context c, boolean b) {
        sp(c).edit().putBoolean("recheck", b).apply();
    }

    static void setLast(Context c, boolean ok, String msg) {
        try {
            JSONObject o = new JSONObject();
            o.put("ok", ok);
            o.put("msg", msg);
            o.put("ts", System.currentTimeMillis());
            sp(c).edit().putString("last", o.toString()).apply();
        } catch (Exception ignored) {
        }
    }

    static void addRecord(Context c, boolean ok, String msg) {
        try {
            JSONArray arr = new JSONArray(sp(c).getString("records", "[]"));
            JSONObject o = new JSONObject();
            o.put("ok", ok);
            o.put("msg", msg);
            o.put("ts", System.currentTimeMillis());
            JSONArray out = new JSONArray();
            out.put(o);
            for (int i = 0; i < arr.length() && i < 13; i++) {
                out.put(arr.get(i));
            }
            sp(c).edit().putString("records", out.toString()).apply();
        } catch (Exception ignored) {
        }
    }

    static JSONArray records(Context c) {
        try {
            return new JSONArray(sp(c).getString("records", "[]"));
        } catch (Exception e) {
            return new JSONArray();
        }
    }

    static void addLog(Context c, String text) {
        try {
            JSONArray arr = new JSONArray(sp(c).getString("runlog", "[]"));
            JSONObject o = new JSONObject();
            o.put("ts", System.currentTimeMillis());
            o.put("t", text);
            JSONArray out = new JSONArray();
            out.put(o);
            for (int i = 0; i < arr.length() && i < 999; i++) {
                out.put(arr.get(i));
            }
            sp(c).edit().putString("runlog", out.toString()).apply();
        } catch (Exception ignored) {
        }
    }

    static JSONArray logs(Context c) {
        try {
            return new JSONArray(sp(c).getString("runlog", "[]"));
        } catch (Exception e) {
            return new JSONArray();
        }
    }

    static long lastAttempt(Context c) {
        return sp(c).getLong("last_attempt", 0);
    }

    static void setLastAttempt(Context c, long ms) {
        sp(c).edit().putLong("last_attempt", ms).apply();
    }

    static long nextSlot(Context c) {
        return sp(c).getLong("next_slot", 0);
    }

    static void setNextSlot(Context c, long ms) {
        sp(c).edit().putLong("next_slot", ms).apply();
    }

    static String fmt(long ts, String pattern) {
        return new SimpleDateFormat(pattern, Locale.US).format(new Date(ts));
    }

    static int incRetry(Context c) {
        String day = new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(new Date());
        String d = sp(c).getString("retry_day", "");
        int n = sp(c).getInt("retry_n", 0);
        if (!day.equals(d)) {
            n = 0;
            d = day;
        }
        n++;
        sp(c).edit().putString("retry_day", d).putInt("retry_n", n).apply();
        return n;
    }
}

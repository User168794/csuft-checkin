package com.csuft.checkin;

import android.content.Context;
import android.util.Base64;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 登录与自动续期（v2.8）：
 * - 续期：refresh_token → 换新令牌（滑动换发；每次打卡前自动执行，用户无感）
 * - 登录：学校统一认证（CAS）手机号 + 短信验证码 → 平台换票 → access + refresh
 * 全流程 1:1 复刻浏览器，参数取自 2026-10-09 抓包。
 * v2.8：平台换票跳转链存在服务端随机抖动（实测单发成功率约 1/3~1/2，与请求头/会话无关），
 *       改为带退避的自动重试：CAS 会话（TGC）在手，失败即重新出票重走链路，直至取得换票码。
 */
final class Auth {

    static final String CAS = "https://cas.csuft.edu.cn";
    static final String SERVICE = CheckinCore.BASE + "/api/flySource-cas/casLogin";

    /** 浏览器端表单附属字段（抓包原值）：fpVisitorId 为设备指纹（服务端仅记录使用） */
    private static final String FP_VISITOR_ID = "b15ed00ae1fe7a9ed6f67e4744ae4fef";

    /** 会话换票/保活串行锁：防止多个班次或心跳同时动登录会话 */
    private static final Object SESSION_LOCK = new Object();

    /** 登录会话保活间隔 60 分钟 */
    private static final long TOUCH_GAP_MS = 60L * 60 * 1000;

    /** 需要（重新）登录时抛出 */
    static final class NeedLogin extends Exception {
        NeedLogin(String msg) {
            super(msg);
        }
    }

    /** 登录两步之间保持的会话状态（同一进程内） */
    static final class Session {
        static String execution = "";
        static String cookies = "";
    }

    private Auth() {
    }

    // ---------- 令牌 ----------
    /** 返回可用的 access_token；必要时先静默换票，再按需刷新；需登录时抛 NeedLogin */
    static String getValidToken(Context c) throws Exception {
        synchronized (SESSION_LOCK) {
            String at = Store.accessToken(c);
            long exp = Store.accessExp(c);
            if (!at.isEmpty() && exp - System.currentTimeMillis() / 1000 > 300) {
                touchSession(c);
                return at;
            }
            String rt = Store.refreshToken(c);
            if (rt.isEmpty()) {
                throw new NeedLogin("尚未登录，请先手机号登录");
            }
            try {
                return refresh(c, rt);
            } catch (NeedLogin e) {
                // 刷新令牌已到期：再用登录会话换一次票
                try {
                    silentRenew(c, 5);
                    String fresh = Store.accessToken(c);
                    if (!fresh.isEmpty()) {
                        return fresh;
                    }
                } catch (Exception ignored) {
                }
                throw e;
            }
        }
    }

    /** 用 CAS 登录会话重新走一次 SSO，换一张全新的平台令牌（不消耗短信） */
    static void silentRenew(Context c, int maxTries) throws Exception {
        silentRenew(c, maxTries, true, 0);
    }

    /** 自动换票专用：不等待、不限全局轮次，单轮在 deadline 前尽量多试；失败由闹钟立即接力 */
    static void silentRenewFast(Context c, long deadline) throws Exception {
        silentRenew(c, 8, false, deadline);
    }

    private static void silentRenew(Context c, int maxTries, boolean backoff,
                                    long deadline) throws Exception {
        synchronized (SESSION_LOCK) {
            String who = Store.phone(c);
            String tgc = Store.tgc(c);
            if (tgc.isEmpty()) {
                throw new NeedLogin("没有保存登录会话，请重新登录一次");
            }
            StringBuilder updated = new StringBuilder(tgc);
            String platformTgc = fetchTgc("", tgc, maxTries, updated, backoff, deadline);
            ensureAccount(c, who);
            exchangeAndSave(c, platformTgc, deadline, who);
            ensureAccount(c, who);
            if (!Store.saveTgc(c, updated.toString())) {
                Store.addLog(c, "登录会话：更新失败（下次换票可能失败）");
            }
            long now = System.currentTimeMillis();
            Store.setLastTouch(c, now);
            Store.setLastRenew(c, now);
            Store.setLastRenewOk(c, now);
            Store.setTgcOkAt(c, now);
            Store.setTgcFailAt(c, 0);
            Store.setExchangeFail(c, who, false);
            Store.setTgcDead(c, who, false);
        }
    }

    /** 网络返回后、写盘前确认目标账号没被删/切走，防止令牌写到别的账号 */
    private static void ensureAccount(Context c, String expectedPhone) throws Exception {
        if (expectedPhone == null) {
            return;
        }
        if (expectedPhone.isEmpty()
                || !expectedPhone.equals(Store.activePhone(c))
                || !Store.hasAccount(c, expectedPhone)) {
            throw new Exception("账号已变更，放弃写入");
        }
    }

    /** 轻触 CAS 会话，避免闲置被回收；60 分钟内不重复 */
    static void touchSession(Context c) {
        long now = System.currentTimeMillis();
        long prev = Store.lastTouch(c);
        if (now - prev < TOUCH_GAP_MS) {
            return;
        }
        synchronized (SESSION_LOCK) {
            now = System.currentTimeMillis();
            prev = Store.lastTouch(c);
            if (now - prev < TOUCH_GAP_MS) {
                return;
            }
            String tgc = Store.tgc(c);
            if (tgc.isEmpty()) {
                return;
            }
            try {
                HttpReply mr = getRef(loginPageUrl(), "TGC=" + tgc, CAS + "/");
                String next = cookieValue(mr.cookies, "TGC");
                if (!next.isEmpty()) {
                    Store.saveTgc(c, next);
                }
                Store.setLastTouch(c, now);
                if (mr.status == 302 && mr.location.contains("ticket=ST-")) {
                    Store.setTgcOkAt(c, now);
                    Store.setTgcFailAt(c, 0);
                    if (now - prev > 6L * 3600 * 1000) {
                        Store.addLog(c, "会话保活：正常");
                    }
                    long saved = Store.tgcSavedAt(c);
                    if (saved > 0 && now - saved >= 7L * 24 * 3600 * 1000
                            && !Store.tgc7dLogged(c)) {
                        Store.addLog(c, "会话保活：登录会话已存活超过 7 天");
                        Store.setTgc7dLogged(c, true);
                    }
                } else {
                    Store.setTgcFailAt(c, now);
                    Store.addLog(c, "会话保活：会话可能已失效（HTTP " + mr.status + "）");
                }
            } catch (Exception e) {
                Store.setLastTouch(c, now);
                Store.setTgcFailAt(c, now);
                Store.addLog(c, "会话保活：网络异常（" + e.getMessage() + "）");
            }
        }
    }

    /** 从 JWT 里取到期时间（秒）；失败返回 0 */
    static long jwtExp(String token) {
        try {
            String[] parts = token.split("\\.");
            if (parts.length < 2) {
                return 0;
            }
            byte[] raw = Base64.decode(parts[1],
                    Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
            JSONObject o = new JSONObject(new String(raw, "UTF-8"));
            return o.optLong("exp", 0);
        } catch (Exception e) {
            return 0;
        }
    }

    /** refresh_token → 新令牌（保存换发的新 refresh_token） */
    static String refresh(Context c, String rt) throws Exception {
        String q = "tenantId=000000&refresh_token=" + URLEncoder.encode(rt, "UTF-8")
                + "&grant_type=refresh_token&scope=all";
        JSONObject j = postJson(CheckinCore.BASE + "/api/flySource-auth/oauth/token?" + q);
        String at = j.optString("access_token", "");
        if (at.isEmpty()) {
            throw new NeedLogin("登录已失效，请重新登录");
        }
        String rt2 = j.optString("refresh_token", rt);
        Store.saveTokens(c, at, rt2, j.optLong("expires_in", 3599));
        Store.setRefreshExp(c, jwtExp(rt2));
        return at;
    }

    private static void exchangeAndSave(Context c, String tgc) throws Exception {
        exchangeAndSave(c, tgc, 0, null);
    }

    /** 用平台换票码换取令牌并保存；expectedPhone 非空时写盘前复核账号未变 */
    private static void exchangeAndSave(Context c, String tgc, long deadline,
                                        String expectedPhone) throws Exception {
        String q = "tenantId=000000&tgc=" + URLEncoder.encode(tgc, "UTF-8")
                + "&grant_type=cas&scope=all";
        String ref = CheckinCore.BASE + "/login?tgc=" + URLEncoder.encode(tgc, "UTF-8");
        JSONObject j = postJson(CheckinCore.BASE + "/api/flySource-auth/oauth/token?" + q,
                null, ref, deadline);
        String at = j.optString("access_token", "");
        String rt = j.optString("refresh_token", "");
        if (at.isEmpty() || rt.isEmpty()) {
            StringBuilder msg = new StringBuilder("换票响应缺少必要令牌");
            String err = j.optString("error", "");
            String desc = j.optString("error_description", "");
            String hint = j.optString("msg", "");
            if (!err.isEmpty()) {
                msg.append("：").append(err);
            }
            if (!desc.isEmpty()) {
                msg.append("（").append(desc).append("）");
            } else if (!hint.isEmpty()) {
                msg.append("（").append(hint).append("）");
            }
            throw new Exception(msg.toString());
        }
        ensureAccount(c, expectedPhone);
        Store.saveTokens(c, at, rt, j.optLong("expires_in", 3599));
        Store.setRefreshExp(c, jwtExp(rt));
    }

    // ---------- 手机号登录 ----------
    private static String loginPageUrl() throws Exception {
        return CAS + "/cas/login?service=" + URLEncoder.encode(SERVICE, "UTF-8");
    }

    /** 第一步：拉登录页（execution + 页面 cookie）→ 拉二维码组件（浏览器 JS 同款，会下发 SESSION）→ 发送短信 */
    static void loginSendSms(String phone) throws Exception {
        HttpReply page = get(loginPageUrl(), null);
        Matcher m = Pattern.compile("name=\"execution\" value=\"([^\"]+)\"").matcher(page.body);
        if (!m.find()) {
            throw new Exception("登录页解析失败（未找到 execution）");
        }
        Session.execution = m.group(1);
        String cookies = page.cookies;
        // 浏览器打开登录页后 JS 会请求二维码组件（此请求会建立 SESSION）——保持 1:1
        HttpReply qr = get(CAS + "/cas/qr/qrcode?r=" + System.currentTimeMillis(), cookies);
        cookies = mergeCookies(cookies, qr.cookies);

        HttpReply pr = postForm(CAS + "/cas/passwordlessTokenSend",
                "username=" + URLEncoder.encode(phone, "UTF-8") + "&captcha=",
                cookies, true);
        Session.cookies = mergeCookies(cookies, pr.cookies);
        String hint = hintText(pr.body);
        if (hint.contains("频繁") || hint.contains("失败") || hint.contains("错误")
                || hint.contains("上限") || hint.contains("稍后再试")) {
            throw new Exception("发送未成功：" + hint);
        }
    }

    /** 第二步：验证码登录 → 随跳转链取 tgc（失败自动重试）→ 换票并保存令牌 */
    static void loginWithSms(Context c, String phone, String code) throws Exception {
        if (Session.execution.isEmpty()) {
            throw new Exception("请先点击「发送验证码」");
        }
        String body = "username=" + URLEncoder.encode(phone, "UTF-8")
                + "&password=" + URLEncoder.encode(code, "UTF-8")
                + "&captcha=&currentMenu=2&failN=-1"
                + "&execution=" + URLEncoder.encode(Session.execution, "UTF-8")
                + "&_eventId=submitPasswordlessToken"
                + "&geolocation="
                + "&fpVisitorId=" + FP_VISITOR_ID
                + "&trustAgent="
                + "&rememberMe=true"
                + "&submit2=Login2";
        String url = loginPageUrl();
        HttpReply r = postForm(url, body, Session.cookies, true);
        Session.execution = "";     // 登录门票一次性：提交后立即作废（防止复用出现 401）
        Session.cookies = "";
        if (r.status != 301 && r.status != 302 && r.status != 303) {
            String snip = strip(r.body);
            if (snip.length() > 70) {
                snip = snip.substring(0, 70);
            }
            throw new Exception("登录未通过（HTTP " + r.status + "）" + snip);
        }
        // CAS 会话票据（TGC）：换票跳转链抖动时用它重新出票重试
        String tgcSess = cookieValue(r.cookies, "TGC");
        if (tgcSess.isEmpty()) {
            throw new Exception("登录未通过（未取得 CAS 会话票据）");
        }
        synchronized (Store.ACCOUNT_LOCK) {
        synchronized (SESSION_LOCK) {
            if (!Store.hasAccount(c, phone) && Store.accountCount(c) >= 20) {
                throw new Exception("账号数量已达上限 20 个，请先删除不用的账号");
            }
            Store.setPhone(c, phone);
            if (!phone.equals(Store.activePhone(c))) {
                throw new Exception("账号切换失败，请重试");
            }
            StringBuilder sessionOut = new StringBuilder(tgcSess);
            String tgc = fetchTgc(r.location, tgcSess, 19, sessionOut);
            ensureAccount(c, phone);
            exchangeAndSave(c, tgc, 0, phone);
            ensureAccount(c, phone);
            boolean tgcSaved = Store.saveTgc(c, sessionOut.toString());
            Store.addLog(c, tgcSaved
                    ? (r.tgcPersistent ? "登录会话：已保存（7天持久会话，自动换票可用）"
                                       : "登录会话：已保存（自动换票可用）")
                    : "登录会话：保存失败（自动换票不可用）");
            long now = System.currentTimeMillis();
            Store.setLastTouch(c, now);
            Store.setLastRenew(c, now);
            Store.setLastRenewOk(c, now);
            Store.setTgcSavedAt(c, now);
            Store.setTgcOkAt(c, now);
            Store.setTgcFailAt(c, 0);
            Store.setTgc7dLogged(c, false);
            Store.setExchangeFail(c, phone, false);
            Store.setTgcDead(c, phone, false);
            Store.setRefreshWarnedExp(c, phone, 0);
            try {
                silentRenew(c, 8);
                Store.addLog(c, "首次换票：成功");
            } catch (Exception e) {
                Store.addLog(c, "首次换票：失败（" + e.getMessage() + "）");
            }
        }
        }
    }

    private static String fetchTgc(String firstTicket, String tgcSess) throws Exception {
        return fetchTgc(firstTicket, tgcSess, 19, null, true, 0);
    }

    private static String fetchTgc(String firstTicket, String tgcSess, int maxTries,
                                   StringBuilder tgcOut) throws Exception {
        return fetchTgc(firstTicket, tgcSess, maxTries, tgcOut, true, 0);
    }

    /**
     * 走换票跳转链取 tgc。服务端偶发随机拒绝（实测与请求头/会话/连接完全无关——2026-10-10 凌晨
     * 浏览器抓包实锤：会话接力完美仍 7/7 全败；坏窗口可持续数十秒），失败即用 TGC 重新出票重试。
     * backoff=true 用于登录（0.7s 渐增至 8s）；backoff=false 用于自动换票（不 sleep，闹钟立即接力）。
     * deadline>0 时单轮到点即退出；tgcOut 带回 CAS 可能轮换的新会话值。
     */
    private static String fetchTgc(String firstTicket, String tgcSess, int maxTries,
                                   StringBuilder tgcOut, boolean backoff,
                                   long deadline) throws Exception {
        int[] sleeps = {700, 700, 1000, 1000, 1500, 1500, 2000, 2000, 3000, 3000,
                4000, 4000, 5000, 5000, 5000, 6000, 6000, 8000};
        String ticket = firstTicket == null ? "" : firstTicket;
        String tgc = "";
        String last = "";
        boolean reissueDead = false;
        int reissueStatus = 0;
        boolean timedOut = false;
        int tries = Math.max(1, Math.min(maxTries, sleeps.length + 1));
        for (int i = 0; i < tries && tgc.isEmpty(); i++) {
            if (deadline > 0 && System.currentTimeMillis() >= deadline) {
                last = "（本轮时间用尽）";
                timedOut = true;
                break;
            }
            if (ticket.isEmpty()) {
                if (tgcSess.isEmpty()) {
                    last = "（没有可用的登录会话）";
                    break;
                }
                // CAS 会话在手：走统一认证 SSO 静默出新票
                HttpReply mr = getRef(loginPageUrl(), "TGC=" + tgcSess, CAS + "/", deadline);
                String next = cookieValue(mr.cookies, "TGC");
                if (!next.isEmpty()) {
                    tgcSess = next;
                    if (tgcOut != null) {
                        tgcOut.setLength(0);
                        tgcOut.append(next);
                    }
                }
                if (mr.status == 302 && mr.location.contains("ticket=ST-")) {
                    ticket = mr.location;
                    reissueDead = false;
                } else {
                    last = "（重出票 HTTP " + mr.status + "）";
                    // 200=登录页、302 无 ticket=会话不被接受；5xx/网络错误才是临时故障
                    reissueDead = mr.status == 200 || mr.status == 302;
                    reissueStatus = mr.status;
                    if (i + 1 < tries && backoff) {
                        sleepQuiet(sleeps[Math.min(i, sleeps.length - 1)]);
                    }
                    continue;
                }
            }
            HttpReply h1 = getRef(ticket, null, CAS + "/", deadline);
            String next1 = cookieValue(h1.cookies, "TGC");
            if (!next1.isEmpty()) {
                tgcSess = next1;
                if (tgcOut != null) {
                    tgcOut.setLength(0);
                    tgcOut.append(next1);
                }
            }
            Matcher m1 = Pattern.compile("tgc=([A-Za-z0-9\\-_]+)").matcher(h1.location);
            if (m1.find()) {
                tgc = m1.group(1);
                break;
            }
            String s1 = cookieValue(h1.cookies, "JSESSIONID");
            HttpReply h2 = getRef(CheckinCore.BASE + "/api/flySource-cas/casLogin",
                    s1.isEmpty() ? null : "JSESSIONID=" + s1, CAS + "/", deadline);
            String next2 = cookieValue(h2.cookies, "TGC");
            if (!next2.isEmpty()) {
                tgcSess = next2;
                if (tgcOut != null) {
                    tgcOut.setLength(0);
                    tgcOut.append(next2);
                }
            }
            Matcher m2 = Pattern.compile("tgc=([A-Za-z0-9\\-_]+)").matcher(h2.location);
            if (m2.find()) {
                tgc = m2.group(1);
                break;
            }
            last = "（第 " + (i + 1) + " 次跳转 HTTP " + h2.status + "）";
            ticket = "";            // 票据一次性：失败即作废，下一轮重新出票
            if (i + 1 < tries && backoff) {
                sleepQuiet(sleeps[Math.min(i, sleeps.length - 1)]);
            }
        }
        if (tgc.isEmpty()) {
            if (timedOut) {
                throw new Exception("本轮时间用尽，立即继续");
            }
            if (reissueDead) {
                throw new NeedLogin("登录会话已失效（重出票 HTTP " + reissueStatus
                        + "），请重新登录");
            }
            throw new Exception("登录换票未完成" + last + "（学校服务器繁忙，已尝试 "
                    + tries + " 次）");
        }
        return tgc;
    }

    private static void sleepQuiet(long ms) throws Exception {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new Exception("登录已取消");
        }
    }

    // ---------- HTTP 小件 ----------
    static final class HttpReply {
        int status;
        String body = "";
        String location = "";
        String cookies = "";
        boolean tgcPersistent = false;
    }

    /** 合并 cookie（后者同名覆盖），全程累积，模拟浏览器的 CookieJar */
    static String mergeCookies(String old, String add) {
        LinkedHashMap<String, String> map = new LinkedHashMap<>();
        for (String part : (old == null ? "" : old).split(";")) {
            int eq = part.indexOf('=');
            if (eq > 0) {
                map.put(part.substring(0, eq).trim(), part.substring(eq + 1).trim());
            }
        }
        for (String part : (add == null ? "" : add).split(";")) {
            int eq = part.indexOf('=');
            if (eq > 0) {
                map.put(part.substring(0, eq).trim(), part.substring(eq + 1).trim());
            }
        }
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, String> e : map.entrySet()) {
            if (sb.length() > 0) {
                sb.append("; ");
            }
            sb.append(e.getKey()).append("=").append(e.getValue());
        }
        return sb.toString();
    }

    /** 取指定 cookie 的值（不存在返回空串） */
    static String cookieValue(String cookies, String name) {
        if (cookies == null) {
            return "";
        }
        for (String part : cookies.split(";")) {
            int eq = part.indexOf('=');
            if (eq > 0 && part.substring(0, eq).trim().equalsIgnoreCase(name)) {
                return part.substring(eq + 1).trim();
            }
        }
        return "";
    }

    /** 去标签取文本（用于把服务器返回的提示原样带给用户） */
    static String strip(String html) {
        if (html == null) {
            return "";
        }
        return html.replaceAll("<[^>]+>", " ").replaceAll("\\s+", " ").trim();
    }

    /** 从 JSON 响应里取提示文本（如 passwordlessTokenSend 的 data.success） */
    static String hintText(String body) {
        try {
            JSONObject j = new JSONObject(body == null ? "{}" : body);
            JSONObject d = j.optJSONObject("data");
            if (d != null) {
                String s = d.optString("success", "");
                if (!s.isEmpty()) {
                    return s;
                }
                s = d.optString("msg", "");
                if (!s.isEmpty()) {
                    return s;
                }
            }
            String s = j.optString("msg", "");
            return s.isEmpty() ? "" : s;
        } catch (Exception e) {
            return "";
        }
    }

    private static HttpReply send(String method, String url, String formBody,
                                  String cookies, boolean noRedirect) throws Exception {
        return send(method, url, formBody, cookies, noRedirect, null, false);
    }

    /** referer 非空时：补 Origin/Referer 与 JSON Accept（如平台换票请求，1:1 浏览器） */
    private static HttpReply send(String method, String url, String formBody,
                                  String cookies, boolean noRedirect,
                                  String referer) throws Exception {
        return send(method, url, formBody, cookies, noRedirect, referer, false);
    }

    /** 浏览器导航式 GET（换票跳转链 1:1：完整浏览器 Accept，按需带 Referer，不带 Origin） */
    private static HttpReply getRef(String url, String cookies, String referer) throws Exception {
        return getRef(url, cookies, referer, 0);
    }

    private static HttpReply getRef(String url, String cookies, String referer,
                                    long deadline) throws Exception {
        return send("GET", url, null, cookies, true, referer, true, deadline);
    }

    private static HttpReply send(String method, String url, String formBody,
                                  String cookies, boolean noRedirect,
                                  String referer, boolean nav) throws Exception {
        return send(method, url, formBody, cookies, noRedirect, referer, nav, 0);
    }

    private static HttpReply send(String method, String url, String formBody,
                                  String cookies, boolean noRedirect,
                                  String referer, boolean nav, long deadline) throws Exception {
        if (deadline > 0) {
            long remain = deadline - System.currentTimeMillis();
            if (remain <= 0) {
                throw new Exception("本轮时间用尽，立即继续");
            }
            int cap = (int) Math.max(2000L, remain / 2);
            HttpURLConnection probe = (HttpURLConnection) new URL(url).openConnection();
            probe.setConnectTimeout(Math.min(15000, cap));
            probe.setReadTimeout(Math.min(30000, cap));
            return sendWith(probe, method, url, formBody, cookies, noRedirect, referer, nav);
        }
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(30000);
        return sendWith(conn, method, url, formBody, cookies, noRedirect, referer, nav);
    }

    private static HttpReply sendWith(HttpURLConnection conn, String method, String url,
                                      String formBody, String cookies, boolean noRedirect,
                                      String referer, boolean nav) throws Exception {
        conn.setRequestMethod(method);
        conn.setInstanceFollowRedirects(!noRedirect);
        conn.setRequestProperty("User-Agent", Secrets.UA);
        if (nav) {
            conn.setRequestProperty("Accept",
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                            + "image/avif,image/webp,image/apng,*/*;q=0.8,"
                            + "application/signed-exchange;v=b3;q=0.7");
            conn.setRequestProperty("Upgrade-Insecure-Requests", "1");
            if (referer != null && !referer.isEmpty()) {
                conn.setRequestProperty("Referer", referer);
            }
        } else {
            conn.setRequestProperty("Accept", "text/html,application/json,*/*");
            if (url.startsWith(CheckinCore.BASE + "/api/flySource-auth/")) {
                // oauth 系列接口需要 OAuth2 客户端认证（Basic）与租户头（缺一报“系统未知异常[HttpStatus]:401”）
                conn.setRequestProperty("Authorization", Secrets.BASIC);
                conn.setRequestProperty("Tenant-Id", "000000");
            }
            if ("POST".equals(method) && url.startsWith(CAS)) {
                conn.setRequestProperty("Origin", CAS);
                conn.setRequestProperty("Referer", loginPageUrl());
            } else if (referer != null && !referer.isEmpty()) {
                String origin = referer;
                int cut = referer.indexOf("/", referer.indexOf("://") + 3);
                if (cut > 0) {
                    origin = referer.substring(0, cut);
                }
                conn.setRequestProperty("Origin", origin);
                conn.setRequestProperty("Referer", referer);
                conn.setRequestProperty("Accept", "application/json, text/plain, */*");
            }
        }
        if (cookies != null && !cookies.isEmpty()) {
            conn.setRequestProperty("Cookie", cookies);
        }
        if (formBody != null) {
            conn.setDoOutput(true);
            if (!formBody.isEmpty()) {
                conn.setRequestProperty("Content-Type",
                        "application/x-www-form-urlencoded; charset=UTF-8");
            }
            byte[] out = formBody.getBytes("UTF-8");
            conn.setFixedLengthStreamingMode(out.length);
            OutputStream os = conn.getOutputStream();
            os.write(out);
            os.close();
        } else if ("POST".equals(method)) {
            conn.setDoOutput(true);
            conn.setFixedLengthStreamingMode(0);
            conn.getOutputStream().close();
        }
        HttpReply rep = new HttpReply();
        rep.status = conn.getResponseCode();
        String loc = conn.getHeaderField("Location");
        rep.location = loc == null ? "" : loc;
        StringBuilder ck = new StringBuilder();
        for (Map.Entry<String, java.util.List<String>> e : conn.getHeaderFields().entrySet()) {
            if (e.getKey() != null && e.getKey().equalsIgnoreCase("Set-Cookie")) {
                for (String sc : e.getValue()) {
                    if (sc == null) {
                        continue;
                    }
                    if (sc.contains("TGC=")) {
                        String low = sc.toLowerCase(java.util.Locale.US);
                        if (low.contains("max-age=") || low.contains("expires=")) {
                            rep.tgcPersistent = true;
                        }
                    }
                    String pair = sc.split(";", 2)[0];
                    if (pair.contains("=")) {
                        if (ck.length() > 0) {
                            ck.append("; ");
                        }
                        ck.append(pair);
                    }
                }
            }
        }
        rep.cookies = ck.toString();
        InputStream is = (rep.status >= 400) ? conn.getErrorStream() : conn.getInputStream();
        rep.body = readAll(is);
        conn.disconnect();
        return rep;
    }

    private static HttpReply get(String url, String cookies) throws Exception {
        return send("GET", url, null, cookies, true);
    }

    private static HttpReply postForm(String url, String formBody, String cookies,
                                      boolean noRedirect) throws Exception {
        return send("POST", url, formBody, cookies, noRedirect);
    }

    /** POST 空体并解析 JSON（oauth/token 系列） */
    private static JSONObject postJson(String url) throws Exception {
        return postJson(url, null, null);
    }

    /** POST 空体并解析 JSON；可带 cookie 与 Referer（换票请求 1:1 浏览器） */
    private static JSONObject postJson(String url, String cookies, String referer) throws Exception {
        return postJson(url, cookies, referer, 0);
    }

    private static JSONObject postJson(String url, String cookies, String referer,
                                       long deadline) throws Exception {
        HttpReply r = send("POST", url, "", cookies, false, referer, false, deadline);
        String body = r.body == null ? "" : r.body.trim();
        if (body.startsWith("<")) {
            throw new Exception("接口返回网页而非数据（HTTP " + r.status + "）");
        }
        return new JSONObject(body);
    }

    private static String readAll(InputStream is) throws Exception {
        if (is == null) {
            return "";
        }
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = is.read(buf)) > 0) {
            bos.write(buf, 0, n);
        }
        is.close();
        return new String(bos.toByteArray(), "UTF-8");
    }
}

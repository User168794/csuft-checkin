package com.csuft.checkin;

import android.content.Context;
import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONObject;

import java.security.SecureRandom;
import java.security.spec.KeySpec;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/** 账号备份：JSON → 密码加密（PBKDF2 + AES-GCM）→ 文件；导入时反向。 */
final class Backup {

    static final String FORMAT = "csuft-checkin-backup";
    private static final int VERSION = 1;
    private static final int ITER = 120_000;
    private static final int MAX_ACCOUNTS = 20;

    private Backup() {
    }

    static String exportJson(Context c) throws Exception {
        JSONArray arr = new JSONArray();
        synchronized (Store.ACCOUNT_LOCK) {
            String prev = Store.activePhone(c);
            JSONArray phones = Store.accounts(c);
            for (int i = 0; i < phones.length(); i++) {
                String phone = phones.optString(i);
                Store.setActive(c, phone);
                if (!phone.equals(Store.activePhone(c))) {
                    continue;
                }
                JSONObject o = new JSONObject();
                o.put("phone", phone);
                o.put("note", Store.note(c, phone));
                o.put("enabled", Store.enabled(c, phone));
                o.put("access", Store.accessToken(c));
                o.put("refresh", Store.refreshToken(c));
                o.put("access_exp", Store.accessExp(c));
                o.put("refresh_exp", Store.refreshExp(c));
                o.put("tgc", Store.tgc(c));
                o.put("last_renew", Store.lastRenew(c));
                o.put("last_renew_ok", Store.lastRenewOk(c));
                o.put("tgc_saved_at", Store.tgcSavedAt(c));
                o.put("tgc_ok_at", Store.tgcOkAt(c));
                o.put("tgc_fail_at", Store.tgcFailAt(c));
                o.put("tgc_7d_logged", Store.tgc7dLogged(c));
                arr.put(o);
            }
            if (!prev.isEmpty() && Store.hasAccount(c, prev)) {
                Store.setActive(c, prev);
            }
        }
        JSONObject root = new JSONObject();
        root.put("format", FORMAT);
        root.put("version", VERSION);
        root.put("exported_at", System.currentTimeMillis());
        root.put("accounts", arr);
        return root.toString();
    }

    /** 同号覆盖、新号追加；返回实际导入数量。 */
    static int importJson(Context c, String text) throws Exception {
        JSONObject root = new JSONObject(text);
        if (!FORMAT.equals(root.optString("format"))) {
            throw new Exception("不是平安打卡备份文件");
        }
        JSONArray arr = root.optJSONArray("accounts");
        if (arr == null) {
            throw new Exception("备份文件里没有账号数据");
        }
        int imported = 0;
        synchronized (Store.ACCOUNT_LOCK) {
            String prev = Store.activePhone(c);
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.optJSONObject(i);
                if (o == null) {
                    continue;
                }
                String phone = o.optString("phone", "").trim();
                if (phone.isEmpty()) {
                    continue;
                }
                if (!Store.hasAccount(c, phone) && Store.accountCount(c) >= MAX_ACCOUNTS) {
                    continue;
                }
                if (!Store.hasAccount(c, phone) && !Store.addAccount(c, phone)) {
                    continue;
                }
                Store.setActive(c, phone);
                if (!phone.equals(Store.activePhone(c))) {
                    continue;
                }
                if (o.has("access") && o.has("refresh")) {
                    Store.restoreTokens(c, o.optString("access"),
                            o.optString("refresh"), o.optLong("access_exp", 0));
                }
                long rexp = o.optLong("refresh_exp", 0);
                if (rexp > 0) {
                    Store.setRefreshExp(c, rexp);
                }
                String tgc = o.optString("tgc", "");
                if (!tgc.isEmpty()) {
                    Store.saveTgc(c, tgc);
                }
                Store.setLastRenew(c, o.optLong("last_renew", 0));
                Store.setLastRenewOk(c, o.optLong("last_renew_ok", 0));
                Store.setTgcSavedAt(c, o.optLong("tgc_saved_at", 0));
                Store.setTgcOkAt(c, o.optLong("tgc_ok_at", 0));
                Store.setTgcFailAt(c, o.optLong("tgc_fail_at", 0));
                Store.setTgc7dLogged(c, o.optBoolean("tgc_7d_logged", false));
                Store.setNote(c, phone, o.optString("note", ""));
                Store.setEnabled(c, phone, o.optBoolean("enabled", true));
                Store.setExchangeFail(c, phone, false);
                Store.setTgcDead(c, phone, false);
                Store.setRefreshWarnedExp(c, phone, 0);
                imported++;
            }
            if (!prev.isEmpty() && Store.hasAccount(c, prev)) {
                Store.setActive(c, prev);
            } else if (Store.hasAccounts(c)) {
                Store.setActive(c, Store.accounts(c).optString(0));
            }
        }
        Store.setNextExchange(c, 0);
        return imported;
    }

    static String seal(String plain, String password) throws Exception {
        if (password == null || password.length() < 4) {
            throw new Exception("备份密码至少 4 位");
        }
        SecureRandom rnd = new SecureRandom();
        byte[] salt = new byte[16];
        byte[] iv = new byte[12];
        rnd.nextBytes(salt);
        rnd.nextBytes(iv);
        SecretKey key = derive(password, salt);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key, new GCMParameterSpec(128, iv));
        byte[] data = cipher.doFinal(plain.getBytes("UTF-8"));
        JSONObject env = new JSONObject();
        env.put("format", FORMAT);
        env.put("version", VERSION);
        env.put("kdf", "PBKDF2WithHmacSHA1");
        env.put("iterations", ITER);
        env.put("salt", Base64.encodeToString(salt, Base64.NO_WRAP));
        env.put("iv", Base64.encodeToString(iv, Base64.NO_WRAP));
        env.put("data", Base64.encodeToString(data, Base64.NO_WRAP));
        return env.toString();
    }

    static String open(String envelope, String password) throws Exception {
        if (password == null || password.isEmpty()) {
            throw new Exception("请输入备份密码");
        }
        JSONObject env = new JSONObject(envelope);
        if (!FORMAT.equals(env.optString("format"))) {
            throw new Exception("不是平安打卡备份文件");
        }
        byte[] salt = Base64.decode(env.optString("salt"), Base64.NO_WRAP);
        byte[] iv = Base64.decode(env.optString("iv"), Base64.NO_WRAP);
        byte[] data = Base64.decode(env.optString("data"), Base64.NO_WRAP);
        SecretKey key = derive(password, salt);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, iv));
        return new String(cipher.doFinal(data), "UTF-8");
    }

    private static SecretKey derive(String password, byte[] salt) throws Exception {
        SecretKeyFactory f = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA1");
        KeySpec spec = new PBEKeySpec(password.toCharArray(), salt, ITER, 256);
        SecretKey tmp = f.generateSecret(spec);
        return new SecretKeySpec(tmp.getEncoded(), "AES");
    }
}

# -*- coding: utf-8 -*-
"""三合一认证与续期引擎：
1. 微信小程序 wxapp + 静态 openid（实测单次签发 18.56 天 access_token，可随时重签）；
2. CAS 手机号短信免密 + rememberMe=true（7 天持久 TGC + 2 小时统一换票顺延至 ~14 天）；
3. CAS 学号密码直登 + rememberMe=on（RSA 公钥加密，常用 IP 下免短信）。
"""
import base64
import json
import re
import threading
import time
import urllib.parse

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding
from curl_cffi import requests as creq

from core import constants as C
from utils.logger import get_logger

log = get_logger("core.auth")
_SESSION_LOCK = threading.RLock()


class NeedLogin(Exception):
    pass


def _session():
    s = creq.Session(impersonate="chrome")
    s.trust_env = False
    return s


def _login_page_url() -> str:
    return C.CAS + "/cas/login?service=" + urllib.parse.quote(C.SERVICE, safe="")


def _raw_set_cookies(resp) -> list[str]:
    try:
        return [s for s in resp.headers.get_list("set-cookie") if s]
    except Exception:
        v = resp.headers.get("Set-Cookie")
        return [v] if v else []


def _cookie_pairs(resp) -> list[str]:
    out = []
    for sc in _raw_set_cookies(resp):
        pair = sc.split(";", 1)[0]
        if "=" in pair:
            out.append(pair)
    return out


def _merge_cookies(old: str, pairs: list[str]) -> str:
    jar = {}
    for part in (old or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            jar[k] = v
    for p in pairs:
        k, v = p.split("=", 1)
        jar[k] = v
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def _cookie_val(cookie_str: str, name: str) -> str:
    for part in (cookie_str or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            if k.lower() == name.lower():
                return v
    return ""


def _tgc_from_resp(resp) -> tuple[str, bool]:
    for sc in _raw_set_cookies(resp):
        if "TGC=" not in sc:
            continue
        m = re.search(r"(?:^|,\s*)TGC=([^;\s]+)", sc)
        if m:
            low = sc.lower()
            persistent = ("max-age=" in low) or ("expires=" in low)
            return m.group(1), persistent
    return "", False


def jwt_exp(token: str) -> int:
    try:
        seg = token.split(".")[1]
        seg += "=" * (-len(seg) % 4)
        return int(json.loads(base64.urlsafe_b64decode(seg)).get("exp") or 0)
    except Exception:
        return 0


def _cas_get(url: str, cookies: str = "", referer: str = "") -> object:
    headers = {
        "User-Agent": C.WEB_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        headers["Referer"] = referer
    if cookies:
        headers["Cookie"] = cookies
    return _session().get(url, headers=headers, allow_redirects=False, timeout=25)


def _cas_post_form(url: str, body: str, cookies: str = "") -> object:
    headers = {
        "User-Agent": C.WEB_UA,
        "Accept": "text/html,application/json,*/*",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": C.CAS,
        "Referer": _login_page_url(),
    }
    if cookies:
        headers["Cookie"] = cookies
    return _session().post(url, data=body.encode("utf-8"), headers=headers,
                           allow_redirects=False, timeout=30)


def _oauth_post(url: str, basic: str, form: dict | None = None,
                referer: str = "", web_type: str = "") -> dict:
    headers = {
        "User-Agent": C.WXAPP_UA if web_type == "wxapp" else C.WEB_UA,
        "Accept": "application/json, text/plain, */*",
        "Authorization": basic,
        "Tenant-Id": "000000",
        "Origin": C.BASE,
    }
    if web_type:
        headers["Web-Type"] = web_type
    if referer:
        headers["Referer"] = referer
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        resp = _session().post(url, data=form, headers=headers, allow_redirects=True, timeout=30)
    else:
        resp = _session().post(url, data=b"", headers=headers, allow_redirects=True, timeout=30)
    text = (resp.text or "").strip()
    if text.startswith("<"):
        raise RuntimeError(f"认证接口返回网页（HTTP {resp.status_code}）")
    return json.loads(text)


# ---------- 1. 小程序 wxapp openid 直登（18.56 天 / 无限续签） ----------
def login_wxapp(openid: str, note: str = "") -> dict:
    oid = (openid or "").strip()
    if len(oid) < 16:
        raise ValueError("openid 格式无效")
    j = _oauth_post(
        C.BASE + C.OAUTH_PATH,
        basic=C.WXAPP_BASIC,
        form={
            "tenantId": "000000",
            "username": "",
            "password": "",
            "grant_type": "wxapp",
            "openid": oid,
            "bindState": "0",
            "scope": "all",
        },
        web_type="wxapp",
    )
    at = j.get("access_token") or ""
    rt = j.get("refresh_token") or ""
    if not at:
        msg = j.get("error_description") or j.get("msg") or "wxapp 登录失败"
        raise NeedLogin(msg)
    now_s = int(time.time())
    at_exp = jwt_exp(at) or (now_s + max(60, int(j.get("expires_in") or 3599)))
    rt_exp = jwt_exp(rt) or 0
    return {
        "auth_mode": "wxapp",
        "label": oid[:6] + "..." + oid[-4:],
        "openid": oid,
        "account_no": str(j.get("accountNo") or ""),
        "access_token": at,
        "refresh_token": rt,
        "access_exp": at_exp,
        "refresh_exp": rt_exp,
        "tgc": "",
        "tgc_dead": False,
        "exchange_fail": False,
        "last_renew_ok": int(now_s * 1000),
        **({"note": note} if note else {}),
    }


# ---------- 2. CAS 公共跳转链 + 换票 ----------
def _fetch_platform_tgc(first_ticket: str, tgc_sess: str, max_tries: int = 15,
                        backoff: bool = True) -> tuple[str, str]:
    sleeps = [0.7, 0.7, 1.0, 1.0, 1.5, 1.5, 2.0, 2.0, 3.0, 3.0, 4.0, 5.0]
    ticket = first_ticket or ""
    cur_tgc = tgc_sess
    reissue_dead = False
    reissue_status = 0

    for i in range(max(1, max_tries)):
        if not ticket:
            if not cur_tgc:
                break
            mr = _cas_get(_login_page_url(), cookies="TGC=" + cur_tgc, referer=C.CAS + "/")
            nt, _ = _tgc_from_resp(mr)
            if nt:
                cur_tgc = nt
            loc = mr.headers.get("Location", "")
            if mr.status_code == 302 and "ticket=ST-" in loc:
                ticket = loc
                reissue_dead = False
            else:
                reissue_dead = mr.status_code in (200, 302)
                reissue_status = mr.status_code
                if i + 1 < max_tries and backoff:
                    time.sleep(sleeps[min(i, len(sleeps) - 1)])
                continue

        r1 = _cas_get(ticket, referer=C.CAS + "/")
        nt1, _ = _tgc_from_resp(r1)
        if nt1:
            cur_tgc = nt1
        loc1 = r1.headers.get("Location", "")
        m1 = re.search(r"tgc=([A-Za-z0-9_-]+)", loc1)
        if m1:
            return m1.group(1), cur_tgc

        jsid = _cookie_val("; ".join(_cookie_pairs(r1)), "JSESSIONID")
        r2 = _cas_get(C.SERVICE, cookies=("JSESSIONID=" + jsid) if jsid else "", referer=C.CAS + "/")
        nt2, _ = _tgc_from_resp(r2)
        if nt2:
            cur_tgc = nt2
        loc2 = r2.headers.get("Location", "")
        m2 = re.search(r"tgc=([A-Za-z0-9_-]+)", loc2)
        if m2:
            return m2.group(1), cur_tgc

        ticket = ""
        if i + 1 < max_tries and backoff:
            time.sleep(sleeps[min(i, len(sleeps) - 1)])

    if reissue_dead:
        raise NeedLogin(f"CAS 登录会话已失效（重出票 HTTP {reissue_status}），请重新登录")
    raise RuntimeError("学校 CAS 换票跳转失败（服务器抖动，稍后将重试）")


def _exchange_cas_tgc(platform_tgc: str) -> tuple[str, str, int, int]:
    q = f"tenantId=000000&tgc={urllib.parse.quote(platform_tgc, safe='')}&grant_type=cas&scope=all"
    ref = C.BASE + "/login?tgc=" + urllib.parse.quote(platform_tgc, safe="")
    j = _oauth_post(C.BASE + C.OAUTH_PATH + "?" + q, basic=C.WEB_BASIC, referer=ref)
    at = j.get("access_token") or ""
    rt = j.get("refresh_token") or ""
    if not at or not rt:
        desc = j.get("error_description") or j.get("msg") or j.get("error") or "未知原因"
        raise RuntimeError(f"换票失败：{desc}")
    now_s = int(time.time())
    at_exp = jwt_exp(at) or (now_s + max(60, int(j.get("expires_in") or 3599)))
    rt_exp = jwt_exp(rt) or 0
    return at, rt, at_exp, rt_exp


# ---------- 3. CAS 短信登录（rememberMe=true） ----------
def cas_send_sms(phone: str) -> dict:
    p = (phone or "").strip()
    if len(p) < 11:
        raise ValueError("请输入 11 位手机号")
    page = _cas_get(_login_page_url())
    m = re.search(r'name="execution" value="([^"]+)"', page.text or "")
    if not m:
        raise RuntimeError("登录页解析失败（未找到 execution）")
    execution = m.group(1)
    cookies = _merge_cookies("", _cookie_pairs(page))
    qr = _cas_get(f"{C.CAS}/cas/qr/qrcode?r={int(time.time() * 1000)}", cookies=cookies)
    cookies = _merge_cookies(cookies, _cookie_pairs(qr))
    pr = _cas_post_form(
        C.CAS + "/cas/passwordlessTokenSend",
        f"username={urllib.parse.quote(p, safe='')}&captcha=",
        cookies=cookies,
    )
    cookies = _merge_cookies(cookies, _cookie_pairs(pr))
    hint = ""
    try:
        j = pr.json()
        d = j.get("data") or {}
        hint = d.get("success") or d.get("msg") or j.get("msg") or ""
    except Exception:
        hint = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", pr.text or "")).strip()[:120]
    if any(w in hint for w in ("频繁", "失败", "错误", "上限", "稍后再试")):
        raise RuntimeError(f"短信发送未成功：{hint}")
    return {"phone": p, "execution": execution, "cookies": cookies, "hint": hint}


def cas_login_sms(pending: dict, code: str) -> dict:
    if not pending or not pending.get("execution"):
        raise ValueError("请先发送验证码")
    body = (
        f"username={urllib.parse.quote(pending['phone'], safe='')}"
        f"&password={urllib.parse.quote((code or '').strip(), safe='')}"
        f"&captcha=&currentMenu=2&failN=-1"
        f"&execution={urllib.parse.quote(pending['execution'], safe='')}"
        f"&_eventId=submitPasswordlessToken"
        f"&geolocation=&fpVisitorId={C.FP_VISITOR_ID}"
        f"&trustAgent=&rememberMe=true&submit2=Login2"
    )
    r = _cas_post_form(_login_page_url(), body, cookies=pending.get("cookies", ""))
    if r.status_code not in (301, 302, 303):
        snip = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text or "")).strip()[:80]
        raise RuntimeError(f"短信登录未通过（HTTP {r.status_code}）{snip}")
    tgc_sess, persistent = _tgc_from_resp(r)
    if not tgc_sess:
        raise RuntimeError("登录未通过（未取得 CAS 会话票据）")
    ptgc, cur_tgc = _fetch_platform_tgc(r.headers.get("Location", ""), tgc_sess, max_tries=19, backoff=True)
    at, rt, at_exp, rt_exp = _exchange_cas_tgc(ptgc)
    return {
        "auth_mode": "cas_sms",
        "label": pending["phone"],
        "access_token": at,
        "refresh_token": rt,
        "access_exp": at_exp,
        "refresh_exp": rt_exp,
        "tgc": cur_tgc,
        "tgc_persistent": persistent,
        "tgc_dead": False,
        "exchange_fail": False,
        "last_renew_ok": int(time.time() * 1000),
    }


# ---------- 4. CAS 账号密码登录（常用 IP 免短信 + rememberMe=on） ----------
def _rsa_encrypt_password(raw_password: str, pem_key: str) -> str:
    pub = serialization.load_pem_public_key(pem_key.encode("utf-8"))
    ct = pub.encrypt(raw_password.encode("utf-8"), padding.PKCS1v15())
    return "__RSA__" + base64.b64encode(ct).decode("ascii")


def cas_login_password(username: str, password: str, save_password: bool = False) -> dict:
    u = (username or "").strip()
    if not u or not password:
        raise ValueError("请填写学工号与密码")
    page = _cas_get(_login_page_url())
    m = re.search(r'name="execution" value="([^"]+)"', page.text or "")
    if not m:
        raise RuntimeError("登录页解析失败（未找到 execution）")
    execution = m.group(1)
    cookies = _merge_cookies("", _cookie_pairs(page))
    pk = _cas_get(C.CAS + "/cas/jwt/publicKey", cookies=cookies, referer=_login_page_url())
    enc_pwd = _rsa_encrypt_password(password, pk.text or "")

    body = (
        f"username={urllib.parse.quote(u, safe='')}"
        f"&password={urllib.parse.quote(enc_pwd, safe='')}"
        f"&captcha=&rememberMe=on&currentMenu=1&failN=-1&mfaState="
        f"&execution={urllib.parse.quote(execution, safe='')}"
        f"&_eventId=submit&geolocation=&fpVisitorId={C.FP_VISITOR_ID}"
        f"&trustAgent=&submit1=Login1"
    )
    r = _cas_post_form(_login_page_url(), body, cookies=cookies)
    if r.status_code not in (301, 302, 303):
        text = r.text or ""
        if "验证码" in text or "mfa" in text.lower() or "安全手机" in text:
            raise NeedLogin("当前环境触发了二次验证或图形验证码，请改用「CAS 短信登录」或「抓包取 openid」")
        snip = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()[:90]
        raise RuntimeError(f"账号密码登录未通过（HTTP {r.status_code}）{snip}")
    tgc_sess, persistent = _tgc_from_resp(r)
    if not tgc_sess:
        raise RuntimeError("登录未通过（未取得 CAS 会话票据）")
    ptgc, cur_tgc = _fetch_platform_tgc(r.headers.get("Location", ""), tgc_sess, max_tries=19, backoff=True)
    at, rt, at_exp, rt_exp = _exchange_cas_tgc(ptgc)
    out = {
        "auth_mode": "cas_pwd",
        "label": u,
        "access_token": at,
        "refresh_token": rt,
        "access_exp": at_exp,
        "refresh_exp": rt_exp,
        "tgc": cur_tgc,
        "tgc_persistent": persistent,
        "tgc_dead": False,
        "exchange_fail": False,
        "last_renew_ok": int(time.time() * 1000),
    }
    if save_password:
        out["saved_pwd"] = password
    return out


# ---------- 5. 统一获取有效令牌与主动换票 ----------
def refresh_via_refresh_token(rt: str) -> tuple[str, str, int, int]:
    q = f"tenantId=000000&refresh_token={urllib.parse.quote(rt, safe='')}&grant_type=refresh_token&scope=all"
    j = _oauth_post(C.BASE + C.OAUTH_PATH + "?" + q, basic=C.WEB_BASIC)
    at = j.get("access_token") or ""
    if not at:
        raise NeedLogin("refresh_token 已失效，请重新登录")
    rt2 = j.get("refresh_token") or rt
    now_s = int(time.time())
    at_exp = jwt_exp(at) or (now_s + max(60, int(j.get("expires_in") or 3599)))
    rt_exp = jwt_exp(rt2) or 0
    return at, rt2, at_exp, rt_exp


def renew_account(store, acct: dict, fast: bool = False) -> dict:
    """主动换取新令牌（wxapp 走 openid 重签；CAS 走 TGC 换票或已保存密码重登）。"""
    with _SESSION_LOCK:
        mode = acct.get("auth_mode", "cas_sms")
        aid = acct["id"]
        if mode == "wxapp":
            fresh = login_wxapp(acct.get("openid", ""))
            return store.update_account(
                aid,
                access_token=fresh["access_token"],
                refresh_token=fresh["refresh_token"],
                access_exp=fresh["access_exp"],
                refresh_exp=fresh["refresh_exp"],
                account_no=fresh.get("account_no", acct.get("account_no", "")),
                tgc_dead=False,
                exchange_fail=False,
                last_renew_ok=fresh["last_renew_ok"],
            ) or fresh

        tgc = acct.get("tgc", "")
        if tgc and not acct.get("tgc_dead"):
            try:
                ptgc, cur_tgc = _fetch_platform_tgc(
                    "", tgc, max_tries=(8 if fast else 15), backoff=(not fast)
                )
                at, rt, at_exp, rt_exp = _exchange_cas_tgc(ptgc)
                return store.update_account(
                    aid,
                    access_token=at,
                    refresh_token=rt,
                    access_exp=at_exp,
                    refresh_exp=rt_exp,
                    tgc=cur_tgc,
                    tgc_dead=False,
                    exchange_fail=False,
                    last_renew_ok=int(time.time() * 1000),
                ) or acct
            except NeedLogin:
                if mode == "cas_pwd" and acct.get("saved_pwd"):
                    fresh = cas_login_password(acct["label"], acct["saved_pwd"], save_password=True)
                    return store.update_account(aid, **fresh) or fresh
                store.update_account(aid, tgc_dead=True, exchange_fail=False)
                raise

        if mode == "cas_pwd" and acct.get("saved_pwd"):
            fresh = cas_login_password(acct["label"], acct["saved_pwd"], save_password=True)
            return store.update_account(aid, **fresh) or fresh

        store.update_account(aid, tgc_dead=True, exchange_fail=False)
        raise NeedLogin("没有可用的登录会话，请重新登录")


def get_valid_token(store, acct: dict) -> str:
    """获取用于打卡接口的有效 access_token；必要时自动刷新或换票。"""
    with _SESSION_LOCK:
        now_s = int(time.time())
        at = acct.get("access_token", "")
        exp = int(acct.get("access_exp") or 0)
        if at and exp - now_s > 300:
            return at

        if acct.get("auth_mode") == "wxapp" and acct.get("openid"):
            updated = renew_account(store, acct)
            return updated["access_token"]

        rt = acct.get("refresh_token", "")
        if rt:
            try:
                at2, rt2, at_exp, rt_exp = refresh_via_refresh_token(rt)
                store.update_account(
                    acct["id"],
                    access_token=at2,
                    refresh_token=rt2,
                    access_exp=at_exp,
                    refresh_exp=rt_exp,
                )
                return at2
            except NeedLogin:
                pass

        updated = renew_account(store, acct)
        return updated["access_token"]

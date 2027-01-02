# -*- coding: utf-8 -*-
"""打卡核心：1:1 对齐 CheckinCore.java（FlySource-sign、两级随机坐标、stuTaskId）。"""
import base64
import hashlib
import json
import math
import random
import threading
import time
from dataclasses import dataclass

from curl_cffi import requests as creq

from core import constants as C
from core import timesync


class TokenExpired(Exception):
    pass


class CheckinError(Exception):
    pass


@dataclass
class CheckinResult:
    ok: bool
    msg: str
    sign_time: str = ""
    dist: float = -1.0
    attempts: int = 0


def md5_hex(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def flysource_sign(path: str, token: str, t_ms: int | None = None) -> str:
    n = int(t_ms if t_ms is not None else time.time() * 1000)
    inner = md5_hex(str(n) + token)
    outer = md5_hex(path + "?sign=" + inner)
    return outer + "1." + base64.b64encode(str(n).encode("utf-8")).decode("ascii")


def java_round6(value: float) -> float:
    return math.floor(value * 1e6 + 0.5) / 1e6


def java_double_str(value: float) -> str:
    v = float(value)
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "Infinity" if v > 0 else "-Infinity"
    if v == 0.0:
        return "-0.0" if math.copysign(1.0, v) < 0 else "0.0"
    text = f"{v:.6f}".rstrip("0").rstrip(".")
    if text in ("", "-"):
        text = "0"
    if "." not in text:
        text += ".0"
    if float(text) == v:
        return text
    return repr(v)


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    a = lat1 * math.pi / 180
    i = lat2 * math.pi / 180
    g = a - i
    o = lng1 * math.pi / 180 - lng2 * math.pi / 180
    length = 2 * math.asin(
        math.sqrt(
            math.pow(math.sin(g / 2), 2)
            + math.cos(a) * math.cos(i) * math.pow(math.sin(o / 2), 2)
        )
    )
    length *= 6378.137
    return math.floor(length * 1e4 + 0.5) / 10.0


def trim_num(value: float) -> str:
    v = float(value)
    if math.isfinite(v) and v == float(int(v)):
        return str(int(v))
    return java_double_str(v)


def rand_in_disk(lat: float, lng: float, radius_m: float) -> tuple[float, float]:
    r = radius_m * math.sqrt(random.random())
    theta = 2 * math.pi * random.random()
    meters_lng = C.M_PER_DEG_LAT * math.cos(math.radians(lat))
    return (
        java_round6(lat + r * math.cos(theta) / C.M_PER_DEG_LAT),
        java_round6(lng + r * math.sin(theta) / meters_lng),
    )


def rand_coord() -> tuple[float, float]:
    p1 = rand_in_disk(C.ORIGIN_LAT, C.ORIGIN_LNG, C.R1_M)
    return rand_in_disk(p1[0], p1[1], C.R2_M)


def _http(method: str, path: str, query: str | None, body: bytes | None, token: str) -> dict:
    url = C.BASE + path + (("?" + query) if query else "")
    headers = {
        "User-Agent": C.WEB_UA,
        "FlySource-Auth": token,
        "Authorization": C.WEB_BASIC,
        "FlySource-sign": flysource_sign(path, token),
        "Accept": "text/html, image/gif, image/jpeg, *; q=.2, */*; q=.2",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    sess = creq.Session(impersonate="chrome")
    sess.trust_env = False
    resp = sess.request(method, url, headers=headers, data=body, allow_redirects=True, timeout=30)
    if resp.status_code in (401, 403):
        raise TokenExpired(f"令牌失效（HTTP {resp.status_code}）")
    text = (resp.text or "").strip()
    if text.startswith("<"):
        raise TokenExpired("登录已失效：接口返回网页")
    if not text:
        raise CheckinError(f"接口返回空响应（HTTP {resp.status_code}）")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise CheckinError("接口返回格式异常")
    return data


def already_signed(token: str, day: str) -> str | None:
    data = _http("GET", C.REC_PATH, "taskId=" + C.TASK_ID, None, token)
    record = data.get("data")
    if not isinstance(record, dict):
        record = {}
    sign_date = str(record.get("signDate") or "")
    sign_time = str(record.get("signTime") or "")
    if day == sign_date and sign_time:
        return sign_time
    return None


def query_status(token: str) -> CheckinResult:
    try:
        day = timesync.now().strftime("%Y-%m-%d")
        sign_time = already_signed(token, day)
        if sign_time:
            return CheckinResult(True, "今日已打卡：" + sign_time, sign_time=sign_time)
        return CheckinResult(False, "今日未打卡")
    except TokenExpired:
        raise
    except Exception as exc:
        return CheckinResult(False, "查询失败：" + str(exc))


def run_once(token: str, full_retry: bool, log_cb=None,
             cancel_event: threading.Event | None = None) -> CheckinResult:
    day = timesync.now().strftime("%Y-%m-%d")
    sign_time = already_signed(token, day)
    if sign_time:
        if log_cb:
            log_cb("打卡检查", f"今日已打卡（{sign_time}），跳过")
        return CheckinResult(True, "今日已打卡：" + sign_time, sign_time=sign_time)

    detail = _http("GET", C.TASK_PATH, "taskId=" + C.TASK_ID, None, token)
    data = detail.get("data") or {}
    dorm = data.get("dormitoryRegisterVO") or {}
    room_id = str(dorm.get("roomId") or "")
    allow = float(data.get("locationAccuracy") or 2000.0)
    if not room_id:
        return CheckinResult(False, "任务详情缺少宿舍信息（roomId）")

    dorm_lat = float(dorm.get("locationLat") or 0.0)
    dorm_lng = float(dorm.get("locationLng") or 0.0)
    lat, lng = rand_coord()
    lat_str = java_double_str(lat)
    lng_str = java_double_str(lng)
    dist = distance_m(lat, lng, dorm_lat, dorm_lng)
    if dist >= allow:
        return CheckinResult(False, f"超出打卡范围：{dist:.1f} 米 > {trim_num(allow)} 米")

    accuracy_str = java_double_str(dist)
    canonical = (
        '{"latitude":"' + lat_str
        + '","longitude":"' + lng_str
        + '","locationAccuracy":"' + accuracy_str
        + '","signDate":"' + day
        + '","taskId":"' + C.TASK_ID
        + '","fileId":""}'
    )
    stu_md5 = md5_hex(canonical)
    scan_type = str(data.get("scanType") or "1")
    is_late = int(float(data.get("isLateStuTakePhoto") or 0))
    body = (
        '{"taskId":' + json.dumps(C.TASK_ID)
        + ',"scanType":' + json.dumps(scan_type)
        + ',"roomId":' + json.dumps(room_id)
        + ',"isLateStuTakePhoto":' + str(is_late)
        + ',"signType":0,"scanCode":"","fileId":"",'
        + '"signLat":' + lat_str
        + ',"signLng":' + lng_str
        + ',"locationAccuracy":' + accuracy_str
        + ',"stuTaskId":' + json.dumps(stu_md5)
        + "}"
    ).encode("utf-8")

    max_try = 4 if full_retry else 1
    last_err = ""
    for attempt in range(max_try):
        resp = _http("POST", C.SIGN_PATH, None, body, token)
        if int(resp.get("code") or -1) != 200 or not bool(resp.get("success", False)):
            last_err = "接口返回：" + str(resp.get("msg") or "未知原因")
        else:
            if log_cb:
                log_cb("提交打卡", f"第 {attempt + 1} 次已受理（距宿舍 {dist:.1f} 米）")
            if cancel_event:
                cancel_event.wait(3.0)
            else:
                time.sleep(3.0)
            sign_time = already_signed(token, day)
            if sign_time:
                return CheckinResult(
                    True, f"平安打卡完成（{day} {sign_time}）",
                    sign_time=sign_time, dist=dist, attempts=attempt + 1,
                )
            last_err = "提交后复查未生效"
        if attempt < max_try - 1:
            if cancel_event:
                if cancel_event.wait(15.0):
                    break
            else:
                time.sleep(15.0)
    return CheckinResult(False, f"连续 {max_try} 次打卡未成功：{last_err}")

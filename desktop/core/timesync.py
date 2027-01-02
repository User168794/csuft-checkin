# -*- coding: utf-8 -*-
"""时间源：联网校准北京时间，断网自动回退本机时间。"""
import threading
import time
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import requests

from config.settings import Settings
from utils.logger import get_logger

log = get_logger("core.time")
BJ = ZoneInfo("Asia/Shanghai")

_lock = threading.Lock()
_offset_sec = 0.0
_online = False
_source = "本机时间"
_checked_at = 0.0
_REFRESH_SEC = 600


def refresh(force: bool = False) -> None:
    global _offset_sec, _online, _source, _checked_at
    with _lock:
        if not force and time.time() - _checked_at < _REFRESH_SEC:
            return
        _checked_at = time.time()
        s = Settings.instance()
        if not s.get("scheduler.use_network_time", True):
            _online = False
            _offset_sec = 0.0
            _source = "本机时间（已关闭网络校准）"
            return
        timeout = float(s.get("scheduler.network_timeout_sec", 5) or 5)
        sess = requests.Session()
        sess.trust_env = False
        for url in s.get("scheduler.time_urls", []):
            try:
                resp = sess.head(url, timeout=timeout, allow_redirects=True)
                date = resp.headers.get("Date")
                if date:
                    net = parsedate_to_datetime(date).astimezone(BJ).replace(tzinfo=None)
                    local = datetime.now()
                    _offset_sec = (net - local).total_seconds()
                    _online = True
                    _source = "北京时间（网络校准 %+.1fs）" % _offset_sec
                    log.info("网络北京时间校准：偏差 %.1f 秒（%s）", _offset_sec, url)
                    return
            except Exception:
                continue
        _online = False
        _source = "本机时间（网络校准不可达，回退本地）"
        log.warning("网络北京时间获取失败，使用本机时间")


def now() -> datetime:
    refresh()
    return datetime.now() + timedelta(seconds=_offset_sec)


def status_text() -> str:
    refresh()
    return _source


def is_online() -> bool:
    refresh()
    return _online

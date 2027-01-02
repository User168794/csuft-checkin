# -*- coding: utf-8 -*-
"""应用配置管理（保存在 %APPDATA%\\TheSpiderCheckin\\settings.json）。"""
import copy
import json
import threading

from utils.paths import CONFIG_FILE, ensure_runtime_dirs

DEFAULTS = {
    "scheduler": {
        "auto_checkin": True,
        "recheck_enabled": True,
        "use_network_time": True,
        "network_timeout_sec": 5,
        "time_urls": [
            "https://www.baidu.com",
            "https://cas.csuft.edu.cn/cas/login",
        ],
    },
    "renew": {
        "auto_enabled": True,
        "check_interval_min": 30,
        "wxapp_advance_days": 5,
        "cas_exchange_hours": 2,
    },
    "netcap": {
        "proxy_port": 8080,
        "auto_cleanup_capture": True,
    },
    "ui": {
        "minimize_to_tray": True,
        "autostart": False,
    },
    "logging": {
        "level": "INFO",
        "backup_days": 30,
    },
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings:
    _inst = None
    _lock = threading.Lock()

    def __init__(self):
        ensure_runtime_dirs()
        self._data = copy.deepcopy(DEFAULTS)
        self.load()

    @classmethod
    def instance(cls) -> "Settings":
        with cls._lock:
            if cls._inst is None:
                cls._inst = cls()
            return cls._inst

    def load(self) -> None:
        if CONFIG_FILE.exists():
            try:
                raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                self._data = _deep_merge(DEFAULTS, raw)
            except Exception:
                self._data = copy.deepcopy(DEFAULTS)

    def save(self) -> None:
        ensure_runtime_dirs()
        CONFIG_FILE.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get(self, dotted: str, default=None):
        cur = self._data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, dotted: str, value) -> None:
        parts = dotted.split(".")
        cur = self._data
        for part in parts[:-1]:
            if part not in cur or not isinstance(cur[part], dict):
                cur[part] = {}
            cur = cur[part]
        cur[parts[-1]] = value
        self.save()

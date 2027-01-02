# -*- coding: utf-8 -*-
"""日志初始化（控制台 + 按天轮转文件，自动脱敏）。"""
import logging
from logging.handlers import TimedRotatingFileHandler

from utils.paths import LOG_DIR, ensure_runtime_dirs
from utils.redact import redact_text


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            record.msg = redact_text(msg)
            record.args = ()
        except Exception:
            pass
        return True


def setup_logger(level: str = "INFO", backup_days: int = 30) -> logging.Logger:
    ensure_runtime_dirs()
    root = logging.getLogger("spider_checkin")
    if root.handlers:
        return root
    root.setLevel(getattr(logging, (level or "INFO").upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    rf = _RedactFilter()

    fh = TimedRotatingFileHandler(
        str(LOG_DIR / "spider_checkin.log"),
        when="midnight", interval=1, backupCount=max(1, int(backup_days)),
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    fh.addFilter(rf)
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.addFilter(rf)
    root.addHandler(sh)
    return root


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger("spider_checkin." + name)

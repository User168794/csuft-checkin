# -*- coding: utf-8 -*-
"""路径解析：源码路径（兼容 PyInstaller _MEIPASS）与本机运行数据目录（%APPDATA%）。"""
import os
import sys
from pathlib import Path


def _bundle_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


BUNDLE_ROOT = _bundle_root()
ASSETS_DIR = BUNDLE_ROOT / "assets"
NETCAP_ADDON = BUNDLE_ROOT / "netcap" / "addon_save.py"

_appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
DATA_DIR = Path(_appdata) / "TheSpiderCheckin"
CONFIG_FILE = DATA_DIR / "settings.json"
STATE_FILE = DATA_DIR / "state.dat"
STATE_BAK = DATA_DIR / "state.dat.bak"
LOG_DIR = DATA_DIR / "logs"
CAPTURE_DIR = DATA_DIR / "mitm_capture"


def ensure_runtime_dirs() -> None:
    for d in (DATA_DIR, LOG_DIR, CAPTURE_DIR):
        d.mkdir(parents=True, exist_ok=True)

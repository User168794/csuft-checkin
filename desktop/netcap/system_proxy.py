# -*- coding: utf-8 -*-
"""Windows IE/WinINet 系统代理切换与崩溃安全恢复。"""
import ctypes
import json
import winreg
from pathlib import Path
from typing import Optional

from utils.logger import get_logger

log = get_logger("netcap.sysproxy")

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
_BACKUP_PATH = Path.home() / ".mitmproxy" / "spider_checkin_sysproxy_backup.json"

_INTERNET_OPTION_SETTINGS_CHANGED = 39
_INTERNET_OPTION_REFRESH = 37


def _notify_wininet() -> None:
    try:
        wininet = ctypes.windll.wininet
        wininet.InternetSetOptionW(0, _INTERNET_OPTION_SETTINGS_CHANGED, 0, 0)
        wininet.InternetSetOptionW(0, _INTERNET_OPTION_REFRESH, 0, 0)
    except Exception:
        pass


def _read_reg() -> dict:
    out = {"ProxyEnable": 0, "ProxyServer": None, "ProxyOverride": None}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_READ) as key:
        for name in list(out.keys()):
            try:
                val, _ = winreg.QueryValueEx(key, name)
                out[name] = val
            except FileNotFoundError:
                out[name] = None
    if out["ProxyEnable"] is None:
        out["ProxyEnable"] = 0
    return out


def _write_reg(proxy_enable: int, proxy_server: Optional[str], proxy_override: Optional[str]) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, int(proxy_enable))
        if proxy_server is None:
            try:
                winreg.DeleteValue(key, "ProxyServer")
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, str(proxy_server))
        if proxy_override is None:
            try:
                winreg.DeleteValue(key, "ProxyOverride")
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, "ProxyOverride", 0, winreg.REG_SZ, str(proxy_override))
    _notify_wininet()


class SystemProxy:
    """接管当前用户系统代理并在结束或异常重启时精确恢复原有代理配置。"""

    def __init__(self, port: int = 8080):
        self.port = int(port)
        self._active = False

    @staticmethod
    def backup_path() -> Path:
        return _BACKUP_PATH

    def enable(self) -> None:
        _BACKUP_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not _BACKUP_PATH.exists():
            prev = _read_reg()
            _BACKUP_PATH.write_text(json.dumps(prev, ensure_ascii=False, indent=2), encoding="utf-8")
            log.info("已备份系统代理状态: enable=%s server=%s", prev.get("ProxyEnable"), prev.get("ProxyServer"))

        override = "<local>;localhost;127.*;10.*;192.168.*"
        _write_reg(1, f"127.0.0.1:{self.port}", override)
        self._active = True
        log.info("已开启抓包系统代理: 127.0.0.1:%d", self.port)

    def disable(self) -> None:
        if _BACKUP_PATH.exists():
            try:
                prev = json.loads(_BACKUP_PATH.read_text(encoding="utf-8"))
                _write_reg(
                    int(prev.get("ProxyEnable") or 0),
                    prev.get("ProxyServer"),
                    prev.get("ProxyOverride"),
                )
                log.info("已恢复抓包前系统代理状态")
            finally:
                try:
                    _BACKUP_PATH.unlink()
                except OSError:
                    pass
        elif self._active:
            _write_reg(0, None, None)
            log.info("已关闭抓包系统代理")
        self._active = False

    @classmethod
    def restore_stale(cls) -> bool:
        """程序启动时若发现上次异常退出遗留的备份，自动恢复原始系统代理。"""
        if not _BACKUP_PATH.exists():
            return False
        try:
            prev = json.loads(_BACKUP_PATH.read_text(encoding="utf-8"))
            _write_reg(
                int(prev.get("ProxyEnable") or 0),
                prev.get("ProxyServer"),
                prev.get("ProxyOverride"),
            )
            log.warning("检测到上次未正常退出的抓包代理备份，已自动恢复原代理")
        except Exception as exc:
            log.warning("恢复遗留系统代理失败: %s", exc)
        finally:
            try:
                _BACKUP_PATH.unlink()
            except OSError:
                pass
        return True

# -*- coding: utf-8 -*-
"""mitmproxy 根证书生成与 Windows 当前用户受信任根证书安装。"""
import subprocess
from pathlib import Path

from utils.logger import get_logger

log = get_logger("netcap.certs")

_CREATIONFLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def ca_dir() -> Path:
    return Path.home() / ".mitmproxy"


def ca_cer_path() -> Path:
    return ca_dir() / "mitmproxy-ca-cert.cer"


def ensure_ca() -> Path:
    """确保 ~/.mitmproxy/mitmproxy-ca-cert.cer 存在，缺失时直接生成。"""
    cer = ca_cer_path()
    if cer.exists() and cer.stat().st_size > 0:
        return cer

    d = ca_dir()
    d.mkdir(parents=True, exist_ok=True)
    from mitmproxy.certs import CertStore

    CertStore.from_store(str(d), "mitmproxy", 2048)
    if not cer.exists():
        raise RuntimeError(f"无法生成 mitmproxy 根证书: {cer}")
    log.info("已生成 mitmproxy CA 证书: %s", cer)
    return cer


def is_trusted() -> bool:
    """检查当前 Windows 用户 Root 存储是否已信任 mitmproxy 证书。"""
    try:
        res = subprocess.run(
            ["certutil", "-user", "-verifystore", "Root", "mitmproxy"],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=_CREATIONFLAGS,
        )
        return res.returncode == 0
    except Exception as exc:
        log.warning("检查证书状态失败: %s", exc)
        return False


def install_trust() -> tuple[bool, str]:
    """生成并在当前用户 Root 存储中安装 mitmproxy CA 证书（无需管理员权限，会弹出系统确认框）。"""
    try:
        cer = ensure_ca()
    except Exception as exc:
        return False, f"生成证书失败: {exc}"

    if is_trusted():
        return True, "mitmproxy 根证书已信任"

    try:
        res = subprocess.run(
            ["certutil", "-user", "-addstore", "-f", "Root", str(cer)],
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=_CREATIONFLAGS,
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        if res.returncode == 0:
            log.info("mitmproxy 根证书安装成功")
            return True, "mitmproxy 根证书安装成功"
        log.warning("certutil 安装证书返回 %s: %s", res.returncode, out.strip())
        return False, f"证书安装未完成（可能取消了系统弹窗，退出码 {res.returncode}）"
    except Exception as exc:
        return False, f"安装证书异常: {exc}"

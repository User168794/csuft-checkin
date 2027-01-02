# -*- coding: utf-8 -*-
"""内嵌 mitmproxy 抓包模块（仅提取微信 openid，自动清理临时抓包文件）。"""
from netcap.certs import ca_cer_path, ensure_ca, install_trust, is_trusted
from netcap.recorder import CaptureSession
from netcap.system_proxy import SystemProxy

__all__ = [
    "CaptureSession",
    "SystemProxy",
    "ca_cer_path",
    "ensure_ca",
    "install_trust",
    "is_trusted",
]

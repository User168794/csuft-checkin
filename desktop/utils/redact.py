# -*- coding: utf-8 -*-
"""敏感文本脱敏：手机号、JWT、TGC、openid、密码摘要等绝不入日志或导出文件。"""
import re

_RE_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?")
_RE_TGC = re.compile(r"(?:TGT|TGC)-[A-Za-z0-9_-]{12,}")
_RE_PHONE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_RE_KV_SECRET = re.compile(
    r"((?:openid|password|tgc|access_token|refresh_token|authorization)\s*[=:]\s*)([^\s&;\"',}]+)",
    re.I,
)


def mask_phone(phone: str) -> str:
    p = (phone or "").strip()
    if len(p) >= 7:
        return p[:3] + "****" + p[-4:]
    return p or "未知"


def mask_openid(openid: str) -> str:
    o = (openid or "").strip()
    if len(o) >= 10:
        return o[:4] + "****" + o[-4:]
    return "***" if o else ""


def redact_text(text: str) -> str:
    if not text:
        return ""
    out = _RE_JWT.sub("<JWT>", text)
    out = _RE_TGC.sub("<TGC>", out)
    out = _RE_KV_SECRET.sub(r"\1<REDACTED>", out)
    out = _RE_PHONE.sub(r"\1****\2", out)
    return out

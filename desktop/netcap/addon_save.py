# -*- coding: utf-8 -*-
"""mitmproxy 轻量抓包插件：仅监听学校域名并安全提取 28 位微信 openid，不落盘原始凭据。"""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs

from mitmproxy import http

from utils.redact import mask_openid

_CAPTURE_DIR = Path(os.environ.get("MITM_CAPTURE_DIR") or ".")
_FLOWS_FILE = _CAPTURE_DIR / "flows.jsonl"
_OPENID_FILE = _CAPTURE_DIR / "detected_openid.json"
_OPENID_RE = re.compile(r"^o[0-9A-Za-z_-]{20,40}$")
_TARGET_SUFFIXES = ("simp.csuft.edu.cn", "cas.csuft.edu.cn")


def _extract_openid_from_obj(obj) -> str:
    if isinstance(obj, dict):
        for k in ("openid", "openId", "username"):
            val = obj.get(k)
            if isinstance(val, str) and _OPENID_RE.match(val.strip()):
                return val.strip()
        for v in obj.values():
            found = _extract_openid_from_obj(v)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _extract_openid_from_obj(item)
            if found:
                return found
    return ""


class CheckinSaver:
    def __init__(self):
        _CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
        self._seen_openids = set()

    def _emit_flow(self, payload: dict) -> None:
        try:
            with _FLOWS_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _record_openid(self, openid: str, source: str) -> None:
        if not openid or not _OPENID_RE.match(openid):
            return
        data = {
            "openid": openid,
            "masked": mask_openid(openid),
            "source": source,
            "ts": round(time.time(), 3),
        }
        tmp = _OPENID_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _OPENID_FILE)
        if openid not in self._seen_openids:
            self._seen_openids.add(openid)
            self._emit_flow(
                {
                    "ts": data["ts"],
                    "kind": "hit",
                    "host": "simp.csuft.edu.cn",
                    "path": source,
                    "status": 200,
                    "summary": f"已捕获 openid: {mask_openid(openid)}",
                }
            )

    def response(self, flow: http.HTTPFlow) -> None:
        host = (flow.request.pretty_host or "").lower()
        if not any(host == d or host.endswith("." + d) for d in _TARGET_SUFFIXES):
            return

        path = flow.request.path.split("?", 1)[0]
        status = flow.response.status_code if flow.response else 0

        summary = ""
        if "oauth/token" in path:
            body_text = flow.request.get_text(strict=False) or ""
            params = parse_qs(body_text)
            grant = (params.get("grant_type") or [""])[0]
            user = (params.get("username") or [""])[0].strip()
            summary = f"grant_type={grant or '?'}"
            if grant == "wxapp" and _OPENID_RE.match(user):
                self._record_openid(user, "/oauth/token (grant_type=wxapp)")
                summary = f"grant_type=wxapp -> {mask_openid(user)}"
        elif "getOpenidByJsCode" in path or "wxapp" in path.lower():
            resp_text = (flow.response.get_text(strict=False) if flow.response else "") or ""
            try:
                obj = json.loads(resp_text)
                oid = _extract_openid_from_obj(obj)
                if oid:
                    self._record_openid(oid, path)
                    summary = f"响应含 openid: {mask_openid(oid)}"
            except Exception:
                pass

        self._emit_flow(
            {
                "ts": round(time.time(), 3),
                "kind": "http",
                "method": flow.request.method,
                "host": host,
                "path": path,
                "status": status,
                "summary": summary,
            }
        )


addons = [CheckinSaver()]

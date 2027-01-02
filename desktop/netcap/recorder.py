# -*- coding: utf-8 -*-
"""抓包会话管理：安装证书 -> 启动代理 -> 修改系统代理 -> 轮询识别 openid -> 安全恢复与清理。"""
import json
import shutil
from pathlib import Path
from typing import Optional

from config.settings import Settings
from netcap.certs import install_trust, is_trusted
from netcap.proxy import MitmProxy
from netcap.system_proxy import SystemProxy
from utils.logger import get_logger
from utils.paths import CAPTURE_DIR

log = get_logger("netcap.recorder")


class CaptureSession:
    def __init__(self, port: Optional[int] = None, capture_dir: Optional[Path] = None):
        cfg = Settings.instance()
        self.port = int(port or cfg.get("netcap.proxy_port", 8080))
        self.capture_dir = Path(capture_dir or CAPTURE_DIR)
        self._proxy = MitmProxy(port=self.port, capture_dir=self.capture_dir)
        self._sysproxy = SystemProxy(port=self.port)
        self._flow_offset = 0
        self.running = False

    def _clear_files(self) -> None:
        self.capture_dir.mkdir(parents=True, exist_ok=True)
        for name in ("flows.jsonl", "detected_openid.json", "detected_openid.tmp", "mitm.log"):
            p = self.capture_dir / name
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        self._flow_offset = 0

    def ensure_cert(self) -> tuple[bool, str]:
        if is_trusted():
            return True, "根证书已信任"
        return install_trust()

    def start(self) -> tuple[bool, str]:
        if self.running:
            return True, f"抓包已在运行中（127.0.0.1:{self.port}）"

        ok, msg = self.ensure_cert()
        if not ok:
            return False, msg

        self._clear_files()
        try:
            self._proxy.start()
            self._sysproxy.enable()
            self.running = True
            return True, f"抓包已启动（127.0.0.1:{self.port}），请在微信电脑端打开“中南林学工”小程序并进入平安打卡"
        except Exception as exc:
            self.stop(cleanup=False)
            return False, str(exc)

    def poll_events(self) -> list[dict]:
        flows = self.capture_dir / "flows.jsonl"
        if not flows.exists():
            return []
        events = []
        try:
            with flows.open("r", encoding="utf-8", errors="replace") as f:
                f.seek(self._flow_offset)
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        events.append(json.loads(line))
                    except Exception:
                        pass
                self._flow_offset = f.tell()
        except OSError:
            pass
        return events

    def poll_openid(self) -> Optional[dict]:
        target = self.capture_dir / "detected_openid.json"
        if not target.exists():
            return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if data.get("openid"):
                return data
        except Exception:
            pass
        return None

    def stop(self, cleanup: Optional[bool] = None) -> None:
        self.running = False
        try:
            self._sysproxy.disable()
        except Exception as exc:
            log.warning("关闭系统代理失败: %s", exc)
        try:
            self._proxy.stop()
        except Exception as exc:
            log.warning("停止 mitmproxy 失败: %s", exc)

        if cleanup is None:
            cleanup = bool(Settings.instance().get("netcap.auto_cleanup_capture", True))
        if cleanup and self.capture_dir.exists():
            try:
                for p in self.capture_dir.iterdir():
                    if p.is_dir():
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        p.unlink(missing_ok=True)
                log.info("已自动清理临时抓包目录")
            except Exception as exc:
                log.warning("清理临时抓包文件失败: %s", exc)

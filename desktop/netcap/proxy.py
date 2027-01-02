# -*- coding: utf-8 -*-
"""mitmproxy 子进程启停管理（源码运行与 PyInstaller 单文件打包通用）。"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from utils.logger import get_logger
from utils.paths import BUNDLE_ROOT, CAPTURE_DIR, NETCAP_ADDON

log = get_logger("netcap.proxy")

_CREATIONFLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.35)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


class MitmProxy:
    def __init__(self, port: int = 8080, capture_dir: Optional[Path] = None):
        self.port = int(port)
        self.capture_dir = Path(capture_dir or CAPTURE_DIR)
        self._proc: Optional[subprocess.Popen] = None
        self._log_fp = None

    def _build_cmd(self) -> list[str]:
        if getattr(sys, "frozen", False):
            base = [sys.executable]
        else:
            entry = BUNDLE_ROOT / "app.py"
            base = [sys.executable, str(entry)]
        return base + [
            "--mitm-worker",
            "--port",
            str(self.port),
            "--capture-dir",
            str(self.capture_dir),
            "--addon",
            str(NETCAP_ADDON),
        ]

    def start(self, timeout: float = 25.0) -> None:
        if self._proc and self._proc.poll() is None:
            return
        if _port_open(self.port):
            raise RuntimeError(f"本地端口 {self.port} 已被其他程序占用，请在“设置”中更换抓包端口")

        self.capture_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["MITM_CAPTURE_DIR"] = str(self.capture_dir)

        log_path = self.capture_dir / "mitm.log"
        self._log_fp = log_path.open("w", encoding="utf-8", errors="replace")

        cmd = self._build_cmd()
        log.info("启动内置抓包引擎: port=%d", self.port)
        self._proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=self._log_fp,
            stderr=subprocess.STDOUT,
            creationflags=_CREATIONFLAGS,
        )

        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._proc.poll() is not None:
                detail = ""
                try:
                    detail = log_path.read_text(encoding="utf-8", errors="replace")[-600:]
                except Exception:
                    pass
                raise RuntimeError(f"抓包引擎提前退出（code={self._proc.returncode}）: {detail.strip()}")
            if _port_open(self.port):
                return
            time.sleep(0.15)

        self.stop()
        raise RuntimeError(f"抓包引擎启动超时（{timeout:.0f}s 未监听 127.0.0.1:{self.port}）")

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    if os.name == "nt":
                        # PyInstaller --onefile 会创建 bootloader + 子进程树，需按进程树结束避免残留占用端口
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            capture_output=True,
                            timeout=5.0,
                            creationflags=_CREATIONFLAGS,
                        )
                    else:
                        proc.terminate()
                        proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._log_fp is not None:
            try:
                self._log_fp.close()
            except Exception:
                pass
            self._log_fp = None

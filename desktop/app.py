# -*- coding: utf-8 -*-
"""The Spider · 平安中南林打卡桌面版入口（含内置 --mitm-worker 抓包分支与单实例保护）。"""
import argparse
import ctypes
import multiprocessing
import os
import sys
from pathlib import Path

# 确保从任意工作目录启动脚本时都能正确解析 desktop 内部包
_HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))


def _run_mitm_worker(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--mitm-worker", action="store_true")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--capture-dir", default="")
    parser.add_argument("--addon", default="")
    args, _ = parser.parse_known_args(argv)

    if args.capture_dir:
        os.environ["MITM_CAPTURE_DIR"] = args.capture_dir
        Path(args.capture_dir).mkdir(parents=True, exist_ok=True)

    addon_path = args.addon or str(_HERE / "netcap" / "addon_save.py")
    confdir = str(Path.home() / ".mitmproxy")
    from mitmproxy.tools.main import mitmdump

    mitmdump(
        [
            "-s",
            addon_path,
            "--listen-host",
            "127.0.0.1",
            "--listen-port",
            str(args.port),
            "--set",
            f"confdir={confdir}",
            "--set",
            "http2=false",
            "--set",
            "block_global=false",
            "--quiet",
        ]
    )
    return 0


def _try_activate_existing(server_name: str) -> bool:
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(400):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--mitm-worker" in argv:
        return _run_mitm_worker(argv)

    parser = argparse.ArgumentParser(description="The Spider · 平安中南林打卡桌面版")
    parser.add_argument("--minimized", action="store_true", help="启动后最小化到系统托盘")
    args, _ = parser.parse_known_args(argv)

    from utils.paths import ensure_runtime_dirs

    ensure_runtime_dirs()

    # 若上次抓包意外崩溃导致系统代理未恢复，优先恢复用户原本代理设置
    from netcap.system_proxy import SystemProxy

    SystemProxy.restore_stale()

    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # Windows 单实例互斥 + 本地 IPC 唤醒已有窗口
    server_name = "TheSpiderCheckin_SingleInstance_V1"
    mutex = None
    already_running = False
    if os.name == "nt":
        mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\TheSpiderCheckinMutexV1")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            already_running = True

    if already_running and _try_activate_existing(server_name):
        return 0

    from config.settings import Settings
    from ui.main_window import MainWindow
    from ui.style import APP_QSS
    from utils.logger import setup_logger

    cfg = Settings.instance()
    setup_logger(
        level=str(cfg.get("logging.level", "INFO")),
        backup_days=int(cfg.get("logging.backup_days", 30) or 30),
    )

    app.setStyleSheet(APP_QSS)
    win = MainWindow(start_minimized=args.minimized)

    QLocalServer.removeServer(server_name)
    ipc = QLocalServer(app)
    ipc.listen(server_name)

    def _on_ipc():
        sock = ipc.nextPendingConnection()
        if sock:
            sock.waitForReadyRead(200)
            sock.close()
        win.show_and_raise()

    ipc.newConnection.connect(_on_ipc)

    code = app.exec()
    if mutex:
        try:
            ctypes.windll.kernel32.CloseHandle(mutex)
        except Exception:
            pass
    return code


if __name__ == "__main__":
    raise SystemExit(main())

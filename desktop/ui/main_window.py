# -*- coding: utf-8 -*-
"""精简版主窗口：仅保留平安打卡四大核心页面（概览 / 抓包与账号 / 日志与记录 / 设置）。"""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.settings import Settings
from core import timesync
from core.scheduler import Scheduler
from ui.pages.accounts_page import AccountsPage
from ui.pages.logs_page import LogsPage
from ui.pages.overview_page import OverviewPage
from ui.pages.settings_page import SettingsPage
from ui.tray import AppTray, load_app_icon
from ui.widgets import NavButton, WorkerThread
from utils.paths import ASSETS_DIR


class MainWindow(QMainWindow):
    data_changed = Signal()
    notify_signal = Signal(str, str)

    def __init__(self, start_minimized: bool = False):
        super().__init__()
        self._force_quit = False
        self._workers: list[WorkerThread] = []

        self.setWindowTitle("The Spider · 平安中南林打卡桌面版")
        self.setWindowIcon(load_app_icon())
        self.resize(1040, 700)
        self.setMinimumSize(900, 600)

        self.scheduler = Scheduler(
            on_notify=lambda t, m: self.notify_signal.emit(t, m),
            on_changed=lambda: self.data_changed.emit(),
        )
        self.notify_signal.connect(self._show_tray_msg)
        self.data_changed.connect(self._refresh_all_pages)

        self._build_ui()
        self._build_tray()

        self.scheduler.start()
        self._sync_time_async()

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(30_000)
        self._ui_timer.timeout.connect(self._refresh_all_pages)
        self._ui_timer.start()

        if start_minimized:
            self.hide()
        else:
            self.show()

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        hbox = QHBoxLayout(root)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(0)

        # 左侧导航栏
        nav = QWidget()
        nav.setObjectName("NavBar")
        nav.setFixedWidth(196)
        nv = QVBoxLayout(nav)
        nv.setContentsMargins(14, 18, 14, 16)
        nv.setSpacing(8)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(36, 36)
        icon_p = ASSETS_DIR / "app_icon.jpg"
        if icon_p.exists():
            pix = QPixmap(str(icon_p)).scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            logo.setPixmap(pix)
        brand_txt = QVBoxLayout()
        brand_txt.setSpacing(1)
        t1 = QLabel("The Spider")
        t1.setObjectName("AppTitle")
        t2 = QLabel("平安中南林专版")
        t2.setObjectName("AppSub")
        brand_txt.addWidget(t1)
        brand_txt.addWidget(t2)
        brand.addWidget(logo)
        brand.addLayout(brand_txt)
        nv.addLayout(brand)
        nv.addSpacing(14)

        self.stack = QStackedWidget()
        self.overview_page = OverviewPage(self)
        self.accounts_page = AccountsPage(self)
        self.logs_page = LogsPage(self)
        self.settings_page = SettingsPage(self)

        pages = [
            ("打卡概览", self.overview_page),
            ("抓包与账号", self.accounts_page),
            ("日志与记录", self.logs_page),
            ("设置", self.settings_page),
        ]

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for idx, (label, page) in enumerate(pages):
            self.stack.addWidget(page)
            btn = NavButton(label)
            if idx == 0:
                btn.setChecked(True)
            btn.clicked.connect(lambda _c=False, i=idx: self.switch_page(i))
            self._nav_group.addButton(btn, idx)
            nv.addWidget(btn)

        nv.addStretch(1)
        self._time_lbl = QLabel(timesync.status_text())
        self._time_lbl.setWordWrap(True)
        self._time_lbl.setStyleSheet("font-size: 12px; color: #8B857A;")
        nv.addWidget(self._time_lbl)

        hbox.addWidget(nav)
        hbox.addWidget(self.stack, 1)

    def _build_tray(self) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon

        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = AppTray(
            self,
            on_show=self.show_and_raise,
            on_checkin=self.overview_page.trigger_checkin_all,
            on_recheck=self.overview_page.trigger_recheck_all,
            on_quit=self.quit_app,
        )
        self.tray.show()

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        btn = self._nav_group.button(index)
        if btn:
            btn.setChecked(True)
        self._refresh_all_pages()

    def run_worker(self, fn, on_ok=None, on_err=None) -> WorkerThread:
        w = WorkerThread(fn, self)
        self._workers.append(w)

        def _cleanup():
            if w in self._workers:
                self._workers.remove(w)

        if on_ok:
            w.succeeded.connect(on_ok)
        if on_err:
            w.failed.connect(on_err)
        w.finished.connect(_cleanup)
        w.start()
        return w

    def _sync_time_async(self) -> None:
        self.run_worker(lambda: timesync.refresh(force=True), on_ok=lambda _r: self._refresh_all_pages())

    def _refresh_all_pages(self) -> None:
        self._time_lbl.setText(f"{timesync.status_text()}\n{self.scheduler.next_slot_text()}")
        self.overview_page.refresh()
        self.accounts_page.refresh()
        self.logs_page.refresh()
        self.settings_page.refresh()

    def _show_tray_msg(self, title: str, msg: str) -> None:
        if hasattr(self, "tray") and self.tray.isVisible():
            self.tray.showMessage(title, msg[:180], self.tray.Information, 4500)

    def show_and_raise(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def closeEvent(self, event) -> None:
        try:
            self.accounts_page.stop_capture_if_running()
        except Exception:
            pass
        if not self._force_quit and Settings.instance().get("ui.minimize_to_tray", True) and hasattr(self, "tray"):
            event.ignore()
            self.hide()
            self._show_tray_msg("The Spider", "程序已最小化到系统托盘，将继续按时自动打卡与续期")
            return
        self.quit_app()
        event.accept()

    def quit_app(self) -> None:
        self._force_quit = True
        try:
            self.accounts_page.stop_capture_if_running()
        except Exception:
            pass
        self.scheduler.stop()
        for w in list(self._workers):
            try:
                if w.isRunning():
                    w.quit()
                    w.wait(2000)
            except Exception:
                pass
        if hasattr(self, "tray"):
            self.tray.hide()
        QApplication.quit()

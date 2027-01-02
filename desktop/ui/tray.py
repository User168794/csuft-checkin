# -*- coding: utf-8 -*-
"""系统托盘图标与快捷菜单。"""
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from utils.paths import ASSETS_DIR


def load_app_icon() -> QIcon:
    p = ASSETS_DIR / "app_icon.jpg"
    if p.exists():
        pix = QPixmap(str(p))
        if not pix.isNull():
            return QIcon(pix)
    return QIcon()


class AppTray(QSystemTrayIcon):
    def __init__(self, parent, on_show, on_checkin, on_recheck, on_quit):
        super().__init__(load_app_icon(), parent)
        self.setToolTip("The Spider · 平安中南林打卡")

        menu = QMenu()
        act_show = QAction("显示主界面", menu)
        act_checkin = QAction("立即全员打卡", menu)
        act_recheck = QAction("查询全员状态", menu)
        act_quit = QAction("退出程序", menu)

        act_show.triggered.connect(on_show)
        act_checkin.triggered.connect(on_checkin)
        act_recheck.triggered.connect(on_recheck)
        act_quit.triggered.connect(on_quit)

        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_checkin)
        menu.addAction(act_recheck)
        menu.addSeparator()
        menu.addAction(act_quit)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)
        self._on_show = on_show

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._on_show()

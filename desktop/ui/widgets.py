# -*- coding: utf-8 -*-
"""公共 UI 控件与后台工作线程。"""
from typing import Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class ElidedLabel(QLabel):
    """单行省略标签，完整文本可通过悬停提示查看。"""

    def __init__(self, text: str = "", color: str | None = None, parent=None):
        super().__init__(text, parent)
        self._color = QColor(color) if color else None
        self.setToolTip(text)
        self.setMinimumWidth(50)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        fm = p.fontMetrics()
        p.setPen(self._color or self.palette().color(self.foregroundRole()))
        elided = fm.elidedText(self.text(), Qt.ElideRight, self.width())
        p.drawText(self.rect(), int(Qt.AlignVCenter | Qt.AlignLeft), elided)


class CardFrame(QFrame):
    """简笔画白卡片容器。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")


class NavButton(QPushButton):
    """左侧栏导航按钮。"""

    def __init__(self, title: str, parent=None):
        super().__init__(title, parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(42)
        self._sync_style(False)
        self.toggled.connect(self._sync_style)

    def _sync_style(self, checked: bool) -> None:
        if checked:
            self.setStyleSheet(
                "QPushButton#NavButton { text-align:left; padding: 8px 14px; "
                "background:#FFFDF7; border:2px solid #3A362F; border-radius:9px; "
                "font-weight:700; color:#E4642F; }"
            )
        else:
            self.setStyleSheet(
                "QPushButton#NavButton { text-align:left; padding: 8px 14px; "
                "background:transparent; border:2px solid transparent; border-radius:9px; "
                "color:#3A362F; } "
                "QPushButton#NavButton:hover { background:#EFE7D8; }"
            )


def make_page_header(title: str, subtitle: str) -> tuple[QWidget, QLabel]:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(2)

    top = QHBoxLayout()
    t = QLabel(title)
    t.setObjectName("PageTitle")
    right = QLabel("")
    right.setObjectName("PageSub")
    top.addWidget(t)
    top.addStretch(1)
    top.addWidget(right)

    sub = QLabel(subtitle)
    sub.setObjectName("PageSub")
    sub.setWordWrap(True)

    lay.addLayout(top)
    lay.addWidget(sub)
    return box, right


class WorkerThread(QThread):
    """通用单次异步任务线程，避免网络请求阻塞界面。"""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], object], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            res = self._fn()
            self.succeeded.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))

# -*- coding: utf-8 -*-
"""日志与打卡记录页：展示最近打卡记录与脱敏运行日志，支持复制脱敏诊断报告。"""
import json
from datetime import datetime

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.store import Store
from ui.widgets import CardFrame, make_page_header
from utils.paths import LOG_DIR


class LogsPage(QWidget):
    def __init__(self, main_win):
        super().__init__()
        self.setObjectName("Page")
        self.main_win = main_win
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        hdr, _ = make_page_header(
            "日志与记录",
            f"所有凭据均已自动脱敏 · 本地日志文件目录：{LOG_DIR}",
        )
        lay.addWidget(hdr)

        bar = QHBoxLayout()
        b_ref = QPushButton("刷新")
        b_copy = QPushButton("复制脱敏诊断 JSON")
        b_copy.setObjectName("Primary")
        b_ref.clicked.connect(self.refresh)
        b_copy.clicked.connect(self._copy_diag)
        bar.addWidget(b_ref)
        bar.addWidget(b_copy)
        bar.addStretch(1)
        lay.addLayout(bar)

        card = CardFrame()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 12, 14, 14)

        tabs = QTabWidget()
        self.rec_view = QPlainTextEdit()
        self.rec_view.setReadOnly(True)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)

        tabs.addTab(self.rec_view, "打卡记录（近 30 条）")
        tabs.addTab(self.log_view, "运行日志（近 500 条·已脱敏）")
        cv.addWidget(tabs)
        lay.addWidget(card, 1)

    def _copy_diag(self) -> None:
        diag = Store.instance().export_redacted_diagnostics()
        QApplication.clipboard().setText(json.dumps(diag, ensure_ascii=False, indent=2))
        QMessageBox.information(self, "已复制", "已将脱敏后的诊断 JSON 复制到剪贴板（不含密码、TGC、完整 openid 或 JWT）。")

    def refresh(self) -> None:
        st = Store.instance()
        recs = st.records()
        rec_lines = []
        for r in recs:
            ts = datetime.fromtimestamp(r["ts"] / 1000).strftime("%Y-%m-%d %H:%M:%S")
            tag = "成功" if r.get("ok") else "需注意"
            rec_lines.append(f"[{ts}] [{tag}] {r.get('msg', '')}")
        self.rec_view.setPlainText("\n".join(rec_lines) if rec_lines else "暂无打卡记录")

        logs = st.logs()
        log_lines = []
        for item in logs:
            ts = datetime.fromtimestamp(item["ts"] / 1000).strftime("%Y-%m-%d %H:%M:%S")
            log_lines.append(f"[{ts}] {item.get('t', '')}")
        self.log_view.setPlainText("\n".join(log_lines) if log_lines else "暂无运行日志")

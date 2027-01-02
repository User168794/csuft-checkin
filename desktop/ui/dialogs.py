# -*- coding: utf-8 -*-
"""轻量化弹窗：修改备注、导出/导入加密备份。"""
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)


class TextInputDialog(QDialog):
    def __init__(self, title: str, prompt: str, initial: str = "", password: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lbl = QLabel(prompt)
        lbl.setWordWrap(True)
        self.edit = QLineEdit(initial)
        if password:
            self.edit.setEchoMode(QLineEdit.Password)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Ok).setObjectName("Primary")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)

        lay.addWidget(lbl)
        lay.addWidget(self.edit)
        lay.addWidget(btns)

    def value(self) -> str:
        return self.edit.text()


class SetPasswordDialog(QDialog):
    def __init__(self, title: str, prompt: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lbl = QLabel(prompt)
        lbl.setWordWrap(True)

        self.pwd1 = QLineEdit()
        self.pwd1.setEchoMode(QLineEdit.Password)
        self.pwd1.setPlaceholderText("输入至少 6 位保护密码")

        self.pwd2 = QLineEdit()
        self.pwd2.setEchoMode(QLineEdit.Password)
        self.pwd2.setPlaceholderText("再次确认保护密码")

        self.err = QLabel("")
        self.err.setStyleSheet("color: #C0502F; font-size: 12px;")

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("确定")
        btns.button(QDialogButtonBox.Ok).setObjectName("Primary")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._on_ok)
        btns.rejected.connect(self.reject)

        lay.addWidget(lbl)
        lay.addWidget(self.pwd1)
        lay.addWidget(self.pwd2)
        lay.addWidget(self.err)
        lay.addWidget(btns)

    def _on_ok(self) -> None:
        p1 = self.pwd1.text()
        p2 = self.pwd2.text()
        if len(p1) < 6:
            self.err.setText("密码至少需要 6 位")
            return
        if p1 != p2:
            self.err.setText("两次输入的密码不一致")
            return
        self.accept()

    def password(self) -> str:
        return self.pwd1.text()

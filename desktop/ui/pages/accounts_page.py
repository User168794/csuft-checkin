# -*- coding: utf-8 -*-
"""抓包与账号管理页：微信内置 mitmproxy 一键抓包取 openid + CAS 短信 + CAS 密码 + 加密备份。"""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import auth
from core.store import Store
from netcap.recorder import CaptureSession
from ui.dialogs import SetPasswordDialog, TextInputDialog
from ui.pages.overview_page import _fmt_remaining, _mode_label, _session_status
from ui.widgets import CardFrame, make_page_header
from utils.redact import mask_openid


class AccountsPage(QWidget):
    def __init__(self, main_win):
        super().__init__()
        self.setObjectName("Page")
        self.main_win = main_win
        self._capture: CaptureSession | None = None
        self._sms_pending: dict | None = None
        self._sms_cd = 0

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(450)
        self._poll_timer.timeout.connect(self._on_capture_tick)

        self._sms_timer = QTimer(self)
        self._sms_timer.setInterval(1000)
        self._sms_timer.timeout.connect(self._on_sms_tick)

        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        hdr, _ = make_page_header(
            "抓包与账号管理",
            "本地 DPAPI 加密保存凭据 · 支持微信抓包取 openid、CAS 短信与 CAS 账号密码三合一登录",
        )
        lay.addWidget(hdr)

        # 三合一登录卡
        add_card = CardFrame()
        av = QVBoxLayout(add_card)
        av.setContentsMargins(16, 12, 16, 14)
        self.tabs = QTabWidget()

        self.tabs.addTab(self._build_wxapp_tab(), "1. 微信抓包取 openid（推荐）")
        self.tabs.addTab(self._build_sms_tab(), "2. CAS 短信登录（7天TGC）")
        self.tabs.addTab(self._build_pwd_tab(), "3. CAS 学号密码直登")
        av.addWidget(self.tabs)
        lay.addWidget(add_card)

        # 账号列表工具栏
        bar = QHBoxLayout()
        bar_title = QLabel("已绑定账号（最多 20 个，按顺序打卡）")
        bar_title.setStyleSheet("font-size: 15px; font-weight: 700;")
        b_exp = QPushButton("导出加密备份")
        b_imp = QPushButton("导入加密备份")
        b_exp.clicked.connect(self._export_backup)
        b_imp.clicked.connect(self._import_backup)
        bar.addWidget(bar_title)
        bar.addStretch(1)
        bar.addWidget(b_exp)
        bar.addWidget(b_imp)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["排序", "账号（脱敏）", "方式", "Token 剩余", "会话状态", "操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

    # ---------- Tab 1: 微信抓包 / openid ----------
    def _build_wxapp_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(8)

        tip = QLabel(
            "原理：开启内置抓包后，请在微信电脑端打开「中南林学工」小程序并进入一次平安打卡页面。\n"
            "工具仅监听学校域名并自动提取你的 28 位微信 openid；捕获成功后立即停止抓包、恢复系统代理并清理临时文件。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #6E675B; font-size: 13px;")
        v.addWidget(tip)

        row_cap = QHBoxLayout()
        self.btn_cap_start = QPushButton("一键抓包获取 openid")
        self.btn_cap_start.setObjectName("Primary")
        self.btn_cap_stop = QPushButton("停止抓包")
        self.btn_cap_stop.setEnabled(False)
        self.chk_auto_bind = QCheckBox("抓到 openid 后自动绑定")
        self.chk_auto_bind.setChecked(True)
        self.cap_status = QLabel("未启动")
        self.cap_status.setStyleSheet("color: #8B857A; font-size: 13px;")

        self.btn_cap_start.clicked.connect(self._start_capture)
        self.btn_cap_stop.clicked.connect(self.stop_capture_if_running)

        row_cap.addWidget(self.btn_cap_start)
        row_cap.addWidget(self.btn_cap_stop)
        row_cap.addWidget(self.chk_auto_bind)
        row_cap.addSpacing(8)
        row_cap.addWidget(self.cap_status, 1)
        v.addLayout(row_cap)

        self.cap_log = QPlainTextEdit()
        self.cap_log.setReadOnly(True)
        self.cap_log.setMaximumHeight(86)
        self.cap_log.setPlaceholderText("抓包启动后，此处仅显示 simp.csuft.edu.cn / cas.csuft.edu.cn 的脱敏请求摘要...")
        v.addWidget(self.cap_log)

        row_bind = QHBoxLayout()
        self.wx_openid_edit = QLineEdit()
        self.wx_openid_edit.setPlaceholderText("抓包自动填入，或手动粘贴 28 位微信 openid（以 o 开头）")
        self.wx_note_edit = QLineEdit()
        self.wx_note_edit.setMaximumWidth(160)
        self.wx_note_edit.setPlaceholderText("备注（可选）")
        self.btn_wx_bind = QPushButton("用 openid 绑定账号")
        self.btn_wx_bind.clicked.connect(self._bind_wxapp_clicked)

        row_bind.addWidget(self.wx_openid_edit, 1)
        row_bind.addWidget(self.wx_note_edit)
        row_bind.addWidget(self.btn_wx_bind)
        v.addLayout(row_bind)
        return w

    def _start_capture(self) -> None:
        if self._capture and self._capture.running:
            return
        self.cap_log.clear()
        self.cap_status.setText("正在安装/校验根证书并启动抓包代理...")
        self.btn_cap_start.setEnabled(False)

        sess = CaptureSession()

        def _work():
            return sess.start()

        def _ok(res):
            ok, msg = res
            if ok:
                self._capture = sess
                self.btn_cap_stop.setEnabled(True)
                self.cap_status.setText(msg)
                self._poll_timer.start()
            else:
                self.btn_cap_start.setEnabled(True)
                self.cap_status.setText("启动失败：" + msg)
                QMessageBox.warning(self, "抓包启动失败", msg)

        def _err(err: str):
            self.btn_cap_start.setEnabled(True)
            self.cap_status.setText("启动异常：" + err)
            QMessageBox.warning(self, "抓包异常", err)

        self.main_win.run_worker(_work, on_ok=_ok, on_err=_err)

    def stop_capture_if_running(self) -> None:
        self._poll_timer.stop()
        if self._capture:
            try:
                self._capture.stop()
            except Exception:
                pass
            self._capture = None
        self.btn_cap_start.setEnabled(True)
        self.btn_cap_stop.setEnabled(False)
        if "已捕获" not in self.cap_status.text():
            self.cap_status.setText("已停止抓包，系统代理已恢复")

    def _on_capture_tick(self) -> None:
        if not self._capture or not self._capture.running:
            self.stop_capture_if_running()
            return
        for ev in self._capture.poll_events():
            t = datetime.fromtimestamp(ev.get("ts", 0)).strftime("%H:%M:%S")
            line = f"[{t}] {ev.get('method', '')} {ev.get('host', '')}{ev.get('path', '')} ({ev.get('status', '')}) {ev.get('summary', '')}".strip()
            self.cap_log.appendPlainText(line)

        hit = self._capture.poll_openid()
        if hit and hit.get("openid"):
            oid = hit["openid"]
            self.wx_openid_edit.setText(oid)
            self.cap_status.setText(f"已捕获 openid：{mask_openid(oid)}，抓包已自动停止并恢复代理")
            self.stop_capture_if_running()
            if self.chk_auto_bind.isChecked():
                self._bind_wxapp(oid, self.wx_note_edit.text().strip())

    def _bind_wxapp_clicked(self) -> None:
        self._bind_wxapp(self.wx_openid_edit.text().strip(), self.wx_note_edit.text().strip())

    def _bind_wxapp(self, oid: str, note: str) -> None:
        if not oid:
            QMessageBox.information(self, "提示", "请先抓包或输入 28 位微信 openid。")
            return
        self.btn_wx_bind.setEnabled(False)
        self.cap_status.setText("正在用 openid 换取小程序 18.56 天认证令牌...")

        def _work():
            acct = auth.login_wxapp(oid, note=note)
            saved = Store.instance().upsert_account(acct)
            Store.instance().add_log(f"绑定 wxapp 账号成功：{Store.instance().display_name(saved)}")
            return saved

        def _ok(saved):
            self.btn_wx_bind.setEnabled(True)
            self.wx_openid_edit.clear()
            self.wx_note_edit.clear()
            self.cap_status.setText(f"绑定成功：{Store.instance().display_name(saved)}")
            self.main_win.data_changed.emit()
            QMessageBox.information(self, "绑定成功", f"已绑定：{Store.instance().display_name(saved)}")

        def _err(err: str):
            self.btn_wx_bind.setEnabled(True)
            self.cap_status.setText("绑定失败：" + err)
            QMessageBox.warning(self, "绑定失败", err)

        self.main_win.run_worker(_work, on_ok=_ok, on_err=_err)

    # ---------- Tab 2: CAS 短信登录 ----------
    def _build_sms_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setContentsMargins(6, 6, 6, 6)
        form.setSpacing(8)

        p_row = QHBoxLayout()
        self.sms_phone = QLineEdit()
        self.sms_phone.setPlaceholderText("输入 11 位绑定手机号")
        self.btn_sms_send = QPushButton("发送短信验证码")
        self.btn_sms_send.clicked.connect(self._send_sms)
        p_row.addWidget(self.sms_phone, 1)
        p_row.addWidget(self.btn_sms_send)
        form.addRow("手机号：", p_row)

        c_row = QHBoxLayout()
        self.sms_code = QLineEdit()
        self.sms_code.setPlaceholderText("输入 6 位短信验证码")
        self.sms_note = QLineEdit()
        self.sms_note.setMaximumWidth(150)
        self.sms_note.setPlaceholderText("备注（可选）")
        self.btn_sms_login = QPushButton("短信登录并添加")
        self.btn_sms_login.setObjectName("Primary")
        self.btn_sms_login.clicked.connect(self._login_sms)
        c_row.addWidget(self.sms_code, 1)
        c_row.addWidget(self.sms_note)
        c_row.addWidget(self.btn_sms_login)
        form.addRow("验证码：", c_row)

        self.sms_hint = QLabel("勾选 rememberMe=true 签发 7 天持久 TGC，后台每 2 小时自动顺延换票。")
        self.sms_hint.setStyleSheet("color: #6E675B; font-size: 12px;")
        form.addRow("", self.sms_hint)
        return w

    def _on_sms_tick(self) -> None:
        self._sms_cd -= 1
        if self._sms_cd <= 0:
            self._sms_timer.stop()
            self.btn_sms_send.setEnabled(True)
            self.btn_sms_send.setText("发送短信验证码")
        else:
            self.btn_sms_send.setText(f"重发 ({self._sms_cd}s)")

    def _send_sms(self) -> None:
        phone = self.sms_phone.text().strip()
        self.btn_sms_send.setEnabled(False)
        self.sms_hint.setText("正在请求 CAS 发送短信...")

        def _ok(pending):
            self._sms_pending = pending
            self._sms_cd = 60
            self._sms_timer.start()
            self.sms_hint.setText(pending.get("hint") or "短信验证码已发送，请查收")

        def _err(err: str):
            self.btn_sms_send.setEnabled(True)
            self.sms_hint.setText("发送失败：" + err)
            QMessageBox.warning(self, "短信发送失败", err)

        self.main_win.run_worker(lambda: auth.cas_send_sms(phone), on_ok=_ok, on_err=_err)

    def _login_sms(self) -> None:
        code = self.sms_code.text().strip()
        note = self.sms_note.text().strip()
        if not self._sms_pending:
            QMessageBox.information(self, "提示", "请先发送短信验证码。")
            return
        if not code:
            QMessageBox.information(self, "提示", "请输入短信验证码。")
            return
        self.btn_sms_login.setEnabled(False)
        self.sms_hint.setText("正在登录 CAS 并完成统一认证换票...")

        def _work():
            acct = auth.cas_login_sms(self._sms_pending, code)
            if note:
                acct["note"] = note
            saved = Store.instance().upsert_account(acct)
            Store.instance().add_log(f"CAS 短信登录成功：{Store.instance().display_name(saved)}")
            return saved

        def _ok(saved):
            self.btn_sms_login.setEnabled(True)
            self.sms_code.clear()
            self.sms_note.clear()
            self._sms_pending = None
            self.sms_hint.setText(f"登录成功：{Store.instance().display_name(saved)}")
            self.main_win.data_changed.emit()
            QMessageBox.information(self, "添加成功", f"已添加：{Store.instance().display_name(saved)}")

        def _err(err: str):
            self.btn_sms_login.setEnabled(True)
            self.sms_hint.setText("登录失败：" + err)
            QMessageBox.warning(self, "短信登录失败", err)

        self.main_win.run_worker(_work, on_ok=_ok, on_err=_err)

    # ---------- Tab 3: CAS 学号密码直登 ----------
    def _build_pwd_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setContentsMargins(6, 6, 6, 6)
        form.setSpacing(8)

        self.pwd_user = QLineEdit()
        self.pwd_user.setPlaceholderText("输入学工号")
        form.addRow("学工号：", self.pwd_user)

        r2 = QHBoxLayout()
        self.pwd_pass = QLineEdit()
        self.pwd_pass.setEchoMode(QLineEdit.Password)
        self.pwd_pass.setPlaceholderText("输入 CAS 融合门户密码（RSA 公钥加密发送）")
        self.pwd_note = QLineEdit()
        self.pwd_note.setMaximumWidth(150)
        self.pwd_note.setPlaceholderText("备注（可选）")
        r2.addWidget(self.pwd_pass, 1)
        r2.addWidget(self.pwd_note)
        form.addRow("密码：", r2)

        r3 = QHBoxLayout()
        self.chk_save_pwd = QCheckBox("DPAPI 加密记住密码（会话过期时自动重登）")
        self.chk_save_pwd.setChecked(True)
        self.btn_pwd_login = QPushButton("密码登录并添加")
        self.btn_pwd_login.setObjectName("Primary")
        self.btn_pwd_login.clicked.connect(self._login_pwd)
        r3.addWidget(self.chk_save_pwd, 1)
        r3.addWidget(self.btn_pwd_login)
        form.addRow("", r3)

        self.pwd_hint = QLabel("若当前 IP 触发风控或图形验证码，请改用「抓包取 openid」或「CAS 短信登录」。")
        self.pwd_hint.setStyleSheet("color: #6E675B; font-size: 12px;")
        form.addRow("", self.pwd_hint)
        return w

    def _login_pwd(self) -> None:
        user = self.pwd_user.text().strip()
        pwd = self.pwd_pass.text()
        note = self.pwd_note.text().strip()
        save_pwd = self.chk_save_pwd.isChecked()
        if not user or not pwd:
            QMessageBox.information(self, "提示", "请填写学工号与密码。")
            return
        self.btn_pwd_login.setEnabled(False)
        self.pwd_hint.setText("正在获取 CAS 公钥并登录...")

        def _work():
            acct = auth.cas_login_password(user, pwd, save_password=save_pwd)
            if note:
                acct["note"] = note
            saved = Store.instance().upsert_account(acct)
            Store.instance().add_log(f"CAS 密码登录成功：{Store.instance().display_name(saved)}")
            return saved

        def _ok(saved):
            self.btn_pwd_login.setEnabled(True)
            self.pwd_pass.clear()
            self.pwd_note.clear()
            self.pwd_hint.setText(f"登录成功：{Store.instance().display_name(saved)}")
            self.main_win.data_changed.emit()
            QMessageBox.information(self, "添加成功", f"已添加：{Store.instance().display_name(saved)}")

        def _err(err: str):
            self.btn_pwd_login.setEnabled(True)
            self.pwd_hint.setText("登录失败：" + err)
            QMessageBox.warning(self, "密码登录失败", err)

        self.main_win.run_worker(_work, on_ok=_ok, on_err=_err)

    # ---------- 账号表操作与加密备份 ----------
    def _export_backup(self) -> None:
        if not Store.instance().accounts():
            QMessageBox.information(self, "提示", "当前没有可导出的账号。")
            return
        dlg = SetPasswordDialog("导出加密备份", "设置导出备份文件的保护密码（AES-GCM 加密，忘密无法找回）：", self)
        if dlg.exec() != dlg.Accepted:
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存加密备份", "spider_checkin_backup.spiderbak", "Spider 备份 (*.spiderbak);;All Files (*)")
        if not path:
            return
        try:
            text = Store.instance().export_sealed_backup(dlg.password())
            Path(path).write_text(text, encoding="utf-8")
            QMessageBox.information(self, "导出成功", f"已加密保存至：\n{path}")
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def _import_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择加密备份", "", "Spider 备份 (*.spiderbak);;All Files (*)")
        if not path:
            return
        dlg = TextInputDialog("输入备份密码", "请输入导出该备份时设置的保护密码：", password=True, parent=self)
        if dlg.exec() != dlg.Accepted:
            return
        try:
            raw = Path(path).read_text(encoding="utf-8")
            cnt = Store.instance().import_sealed_backup(raw, dlg.value())
            self.main_win.data_changed.emit()
            QMessageBox.information(self, "导入成功", f"已导入/更新 {cnt} 个账号。")
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", f"解密或导入失败：{exc}")

    def _toggle_enable(self, aid: str, cur: bool) -> None:
        Store.instance().update_account(aid, enabled=not cur)
        self.main_win.data_changed.emit()

    def _move(self, aid: str, delta: int) -> None:
        Store.instance().move_account(aid, delta)
        self.main_win.data_changed.emit()

    def _edit_note(self, aid: str, old_note: str) -> None:
        dlg = TextInputDialog("修改备注", "输入账号备注名称（留空清除）：", initial=old_note, parent=self)
        if dlg.exec() == dlg.Accepted:
            Store.instance().update_account(aid, note=dlg.value().strip())
            self.main_win.data_changed.emit()

    def _renew_one(self, aid: str) -> None:
        def _work():
            st = Store.instance()
            a = st.get_account(aid)
            if not a:
                raise RuntimeError("账号不存在")
            auth.renew_account(st, a, fast=False)
            st.add_log(f"换票成功：{st.display_name(a)}")
            return st.display_name(a)

        self.main_win.run_worker(
            _work,
            on_ok=lambda name: (self.main_win.data_changed.emit(), QMessageBox.information(self, "换票成功", f"{name} 令牌已刷新")),
            on_err=lambda err: (self.main_win.data_changed.emit(), QMessageBox.warning(self, "换票失败", err)),
        )

    def _delete_one(self, aid: str, label: str) -> None:
        if QMessageBox.question(self, "确认删除", f"确定删除账号 {label} 吗？") == QMessageBox.Yes:
            Store.instance().remove_account(aid)
            self.main_win.data_changed.emit()

    def refresh(self) -> None:
        st = Store.instance()
        accts = st.accounts()
        self.table.setRowCount(len(accts))
        for r, a in enumerate(accts):
            self.table.setRowHeight(r, 42)
            aid = a["id"]
            name = st.display_name(a)
            self.table.setItem(r, 0, QTableWidgetItem(str(r + 1)))
            self.table.setItem(r, 1, QTableWidgetItem(name))
            self.table.setItem(r, 2, QTableWidgetItem(_mode_label(a)))
            self.table.setItem(r, 3, QTableWidgetItem(_fmt_remaining(int(a.get("access_exp") or 0))))

            st_txt, color = _session_status(a)
            it = QTableWidgetItem(st_txt)
            from PySide6.QtGui import QColor

            it.setForeground(QColor(color))
            self.table.setItem(r, 4, it)

            ops = QWidget()
            ol = QHBoxLayout(ops)
            ol.setContentsMargins(4, 2, 4, 2)
            ol.setSpacing(4)
            enabled = bool(a.get("enabled", True))
            b_en = QPushButton("停用" if enabled else "启用")
            b_up = QPushButton("↑")
            b_dn = QPushButton("↓")
            b_ren = QPushButton("换票")
            b_note = QPushButton("备注")
            b_del = QPushButton("删")
            b_del.setObjectName("Danger")
            for b in (b_up, b_dn):
                b.setFixedWidth(34)

            b_en.clicked.connect(lambda _c=False, x=aid, cur=enabled: self._toggle_enable(x, cur))
            b_up.clicked.connect(lambda _c=False, x=aid: self._move(x, -1))
            b_dn.clicked.connect(lambda _c=False, x=aid: self._move(x, 1))
            b_ren.clicked.connect(lambda _c=False, x=aid: self._renew_one(x))
            b_note.clicked.connect(lambda _c=False, x=aid, n=a.get("note", ""): self._edit_note(x, n))
            b_del.clicked.connect(lambda _c=False, x=aid, lbl=name: self._delete_one(x, lbl))

            for b in (b_en, b_up, b_dn, b_ren, b_note, b_del):
                ol.addWidget(b)
            self.table.setCellWidget(r, 5, ops)

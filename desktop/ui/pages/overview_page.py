# -*- coding: utf-8 -*-
"""打卡概览页：账号健康状态、一键全员打卡/查询/续期、近期打卡记录。"""
import time
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core import auth, checkin, timesync
from core.store import Store
from ui.widgets import CardFrame, ElidedLabel, make_page_header


def _fmt_remaining(exp_s: int) -> str:
    if not exp_s:
        return "未知"
    diff = int(exp_s) - int(time.time())
    if diff <= 0:
        return "已过期"
    days = diff // 86400
    hours = (diff % 86400) // 3600
    if days >= 1:
        return f"约 {days} 天 {hours} 小时"
    mins = (diff % 3600) // 60
    return f"约 {hours} 小时 {mins} 分钟"


def _mode_label(acct: dict) -> str:
    m = acct.get("auth_mode", "")
    if m == "wxapp":
        return "wxapp openid"
    if m == "cas_pwd":
        return "CAS 密码"
    return "CAS 短信"


def _session_status(acct: dict) -> tuple[str, str]:
    if not acct.get("enabled", True):
        return "已停用", "#8B857A"
    if acct.get("tgc_dead"):
        return "会话已失效（需重登）", "#C0502F"
    if acct.get("exchange_fail"):
        return "换票抖动（将重试）", "#C0502F"
    mode = acct.get("auth_mode", "")
    if mode == "wxapp" and acct.get("openid"):
        return "openid 长期有效", "#4C7A52"
    if acct.get("tgc"):
        return "TGC 持久换票正常" if acct.get("tgc_persistent") else "CAS 会话有效", "#4C7A52"
    if mode == "cas_pwd" and acct.get("saved_pwd"):
        return "支持自动重登", "#4C7A52"
    return "就绪", "#4C7A52"


class OverviewPage(QWidget):
    def __init__(self, main_win):
        super().__init__()
        self.setObjectName("Page")
        self.main_win = main_win
        self._busy = False
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)

        hdr, self._hdr_right = make_page_header(
            "打卡概览",
            "自动打卡窗口 21:00 / 21:10 / 21:25 · 22:35 自动复核 · 2 小时智能换票",
        )
        lay.addWidget(hdr)

        # 顶部总览与操作卡
        top_card = CardFrame()
        tv = QVBoxLayout(top_card)
        tv.setContentsMargins(18, 16, 18, 16)
        tv.setSpacing(12)

        row1 = QHBoxLayout()
        self._summary_lbl = ElidedLabel("正在加载账号状态...")
        self._summary_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")
        self._slot_lbl = QLabel("")
        self._slot_lbl.setObjectName("PageSub")
        row1.addWidget(self._summary_lbl, 1)
        row1.addWidget(self._slot_lbl)
        tv.addLayout(row1)

        self._last_lbl = ElidedLabel("最近打卡：暂无记录", color="#8B857A")
        tv.addWidget(self._last_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_checkin = QPushButton("立即全员打卡")
        self.btn_checkin.setObjectName("Primary")
        self.btn_recheck = QPushButton("查询全员状态")
        self.btn_renew = QPushButton("立即全员续期")
        self.btn_goto_acct = QPushButton("抓包 / 添加账号")

        self.btn_checkin.clicked.connect(self.trigger_checkin_all)
        self.btn_recheck.clicked.connect(self.trigger_recheck_all)
        self.btn_renew.clicked.connect(self.trigger_renew_all)
        self.btn_goto_acct.clicked.connect(lambda: self.main_win.switch_page(1))

        btn_row.addWidget(self.btn_checkin)
        btn_row.addWidget(self.btn_recheck)
        btn_row.addWidget(self.btn_renew)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_goto_acct)
        tv.addLayout(btn_row)
        lay.addWidget(top_card)

        # 账号快速状态表
        tbl_lbl = QLabel("已绑定账号与凭证状态")
        tbl_lbl.setStyleSheet("font-size: 15px; font-weight: 700;")
        lay.addWidget(tbl_lbl)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["序号", "账号（已脱敏）", "认证方式", "access_token 剩余", "持久会话", "快捷操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

        # 最近 5 条记录预览
        rec_card = CardFrame()
        rv = QVBoxLayout(rec_card)
        rv.setContentsMargins(16, 12, 16, 12)
        rv.setSpacing(6)
        rh = QHBoxLayout()
        rt = QLabel("最近打卡记录")
        rt.setStyleSheet("font-weight: 700;")
        more = QPushButton("查看全部日志 →")
        more.clicked.connect(lambda: self.main_win.switch_page(2))
        rh.addWidget(rt)
        rh.addStretch(1)
        rh.addWidget(more)
        rv.addLayout(rh)

        self._recent_lbl = QLabel("暂无记录")
        self._recent_lbl.setWordWrap(True)
        self._recent_lbl.setStyleSheet("color: #6E675B; font-size: 13px;")
        rv.addWidget(self._recent_lbl)
        lay.addWidget(rec_card)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for b in (self.btn_checkin, self.btn_recheck, self.btn_renew):
            b.setEnabled(not busy)

    def trigger_checkin_all(self) -> None:
        if self._busy:
            return
        accts = Store.instance().accounts()
        if not accts:
            QMessageBox.information(self, "提示", "还没有配置账号，请先前往“抓包与账号”添加。")
            self.main_win.switch_page(1)
            return
        self._set_busy(True)
        self._summary_lbl.setText("正在执行全员打卡（含坐标计算与接口签名）...")
        self.main_win.run_worker(
            lambda: self.main_win.scheduler.run_checkin_all(trigger="手动打卡", full_retry=True),
            on_ok=self._on_batch_done,
            on_err=self._on_batch_err,
        )

    def trigger_recheck_all(self) -> None:
        if self._busy:
            return
        if not Store.instance().accounts():
            QMessageBox.information(self, "提示", "还没有配置账号。")
            return
        self._set_busy(True)
        self._summary_lbl.setText("正在查询今日打卡状态...")
        self.main_win.run_worker(
            lambda: self.main_win.scheduler.run_recheck_all(),
            on_ok=self._on_batch_done,
            on_err=self._on_batch_err,
        )

    def trigger_renew_all(self) -> None:
        if self._busy:
            return
        accts = Store.instance().accounts()
        if not accts:
            QMessageBox.information(self, "提示", "还没有配置账号。")
            return
        self._set_busy(True)
        self._summary_lbl.setText("正在刷新全部启用账号的认证令牌...")

        def _work():
            st = Store.instance()
            parts = []
            all_ok = True
            for idx, a in enumerate(st.accounts(), 1):
                if not a.get("enabled", True):
                    continue
                try:
                    auth.renew_account(st, a, fast=False)
                    parts.append(f"{idx}号 续期成功")
                except Exception as exc:
                    all_ok = False
                    parts.append(f"{idx}号 失败({exc})")
            msg = "；".join(parts) if parts else "没有启用的账号"
            st.add_log("手动全员续期：" + msg)
            return all_ok, msg

        self.main_win.run_worker(_work, on_ok=self._on_batch_done, on_err=self._on_batch_err)

    def _on_batch_done(self, res) -> None:
        self._set_busy(False)
        ok, msg = res if isinstance(res, tuple) else (True, str(res))
        self.refresh()
        QMessageBox.information(self, "执行完成" if ok else "执行提醒", msg)

    def _on_batch_err(self, err: str) -> None:
        self._set_busy(False)
        self.refresh()
        QMessageBox.warning(self, "执行失败", err)

    def _single_checkin(self, acct_id: str) -> None:
        if self._busy:
            return
        self._set_busy(True)

        def _work():
            st = Store.instance()
            a = st.get_account(acct_id)
            if not a:
                raise RuntimeError("账号不存在")
            tok = auth.get_valid_token(st, a)
            res = checkin.run_once(tok, full_retry=True)
            st.add_record(res.ok, f"[单号打卡 {st.display_name(a)}] {res.msg}")
            st.add_log(f"单号打卡 {st.display_name(a)}：{res.msg}")
            return res.ok, res.msg

        self.main_win.run_worker(_work, on_ok=self._on_batch_done, on_err=self._on_batch_err)

    def _single_renew(self, acct_id: str) -> None:
        if self._busy:
            return
        self._set_busy(True)

        def _work():
            st = Store.instance()
            a = st.get_account(acct_id)
            if not a:
                raise RuntimeError("账号不存在")
            auth.renew_account(st, a, fast=False)
            st.add_log(f"手动续期成功：{st.display_name(a)}")
            return True, f"{st.display_name(a)} 续期成功"

        self.main_win.run_worker(_work, on_ok=self._on_batch_done, on_err=self._on_batch_err)

    def refresh(self) -> None:
        st = Store.instance()
        accts = st.accounts()
        self._hdr_right.setText(timesync.status_text())
        self._slot_lbl.setText(self.main_win.scheduler.next_slot_text())

        enabled = [a for a in accts if a.get("enabled", True)]
        dead = [a for a in enabled if a.get("tgc_dead")]
        if not self._busy:
            if not accts:
                self._summary_lbl.setText("尚未添加账号（支持 微信抓包 openid / CAS 短信 / CAS 密码）")
            elif dead:
                self._summary_lbl.setText(f"共 {len(accts)} 个账号（启用 {len(enabled)}），{len(dead)} 个会话需重新登录")
            else:
                self._summary_lbl.setText(f"共 {len(accts)} 个账号（启用 {len(enabled)}），全部凭证就绪")

        last = st.get_meta("last")
        if last:
            ts = datetime.fromtimestamp(last["ts"] / 1000).strftime("%m-%d %H:%M")
            tag = "成功" if last.get("ok") else "需关注"
            self._last_lbl.setText(f"最近记录 [{ts} {tag}]：{last.get('msg', '')}")
        else:
            self._last_lbl.setText("最近打卡：暂无记录")

        self.table.setRowCount(len(accts))
        for r, a in enumerate(accts):
            self.table.setRowHeight(r, 42)
            self.table.setItem(r, 0, QTableWidgetItem(f"{r + 1}号"))
            self.table.setItem(r, 1, QTableWidgetItem(st.display_name(a)))
            self.table.setItem(r, 2, QTableWidgetItem(_mode_label(a)))
            self.table.setItem(r, 3, QTableWidgetItem(_fmt_remaining(int(a.get("access_exp") or 0))))

            status_txt, color = _session_status(a)
            st_item = QTableWidgetItem(status_txt)
            from PySide6.QtGui import QColor

            st_item.setForeground(QColor(color))
            self.table.setItem(r, 4, st_item)

            op_box = QWidget()
            ol = QHBoxLayout(op_box)
            ol.setContentsMargins(4, 2, 4, 2)
            ol.setSpacing(6)
            b_chk = QPushButton("打卡")
            b_ren = QPushButton("续期")
            aid = a["id"]
            b_chk.setEnabled(bool(a.get("enabled", True)) and not self._busy)
            b_ren.setEnabled(not self._busy)
            b_chk.clicked.connect(lambda _c=False, x=aid: self._single_checkin(x))
            b_ren.clicked.connect(lambda _c=False, x=aid: self._single_renew(x))
            ol.addWidget(b_chk)
            ol.addWidget(b_ren)
            self.table.setCellWidget(r, 5, op_box)

        recs = st.records()[:5]
        if recs:
            lines = []
            for rec in recs:
                ts = datetime.fromtimestamp(rec["ts"] / 1000).strftime("%m-%d %H:%M")
                icon = "✓" if rec.get("ok") else "!"
                lines.append(f"[{ts}] ({icon}) {rec.get('msg', '')}")
            self._recent_lbl.setText("\n".join(lines))
        else:
            self._recent_lbl.setText("暂无记录")

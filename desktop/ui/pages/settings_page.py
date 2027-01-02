# -*- coding: utf-8 -*-
"""设置页：自动打卡与时间校准、自动续期频率、抓包端口/证书管理、开机自启与托盘。"""
import os
import sys
import winreg
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.settings import Settings
from core import timesync
from netcap.certs import install_trust, is_trusted
from netcap.system_proxy import SystemProxy
from ui.widgets import CardFrame, make_page_header
from utils.paths import BUNDLE_ROOT, DATA_DIR

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "TheSpiderCheckin"


def _autostart_cmd() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    entry = BUNDLE_ROOT / "app.py"
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    exe = pyw if pyw.exists() else py
    return f'"{exe}" "{entry}" --minimized'


def _apply_autostart(enabled: bool) -> None:
    if os.name != "nt":
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, _autostart_cmd())
        else:
            try:
                winreg.DeleteValue(key, _RUN_NAME)
            except FileNotFoundError:
                pass


class SettingsPage(QWidget):
    def __init__(self, main_win):
        super().__init__()
        self.setObjectName("Page")
        self.main_win = main_win
        self._loading = False
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        hdr, _ = make_page_header("设置", "调整自动打卡班次、续期频率、内置抓包端口与桌面托盘行为")
        lay.addWidget(hdr)

        # 1. 自动打卡与校时
        c1 = CardFrame()
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(18, 14, 18, 14)
        v1.setSpacing(8)
        t1 = QLabel("自动打卡与时间校准")
        t1.setStyleSheet("font-weight: 700;")
        v1.addWidget(t1)

        self.chk_auto_checkin = QCheckBox("启用每日定时打卡（21:00 / 21:10 / 21:25 及窗口补跑）")
        self.chk_recheck = QCheckBox("启用 22:35 自动查询复核与提醒")
        self.chk_net_time = QCheckBox("启用网络北京时间校准（忽略本机错误时钟）")
        r_sync = QHBoxLayout()
        b_sync = QPushButton("立即校准北京时间")
        self.lbl_time = QLabel(timesync.status_text())
        self.lbl_time.setStyleSheet("color: #6E675B; font-size: 13px;")
        b_sync.clicked.connect(self._sync_now)
        r_sync.addWidget(b_sync)
        r_sync.addWidget(self.lbl_time, 1)

        v1.addWidget(self.chk_auto_checkin)
        v1.addWidget(self.chk_recheck)
        v1.addWidget(self.chk_net_time)
        v1.addLayout(r_sync)
        lay.addWidget(c1)

        # 2. 续期与抓包设置
        c2 = CardFrame()
        f2 = QFormLayout(c2)
        f2.setContentsMargins(18, 14, 18, 14)
        f2.setSpacing(8)

        self.chk_auto_renew = QCheckBox("启用后台自动续期巡检（wxapp openid 重签 + CAS TGC 统一换票）")
        f2.addRow(self.chk_auto_renew)

        self.sp_wx_adv = QSpinBox()
        self.sp_wx_adv.setRange(1, 14)
        self.sp_wx_adv.setSuffix(" 天前")
        f2.addRow("wxapp 提前续期：", self.sp_wx_adv)

        self.sp_cas_hrs = QSpinBox()
        self.sp_cas_hrs.setRange(1, 12)
        self.sp_cas_hrs.setSuffix(" 小时")
        f2.addRow("CAS 换票间隔：", self.sp_cas_hrs)

        self.sp_port = QSpinBox()
        self.sp_port.setRange(1024, 65535)
        f2.addRow("抓包监听端口：", self.sp_port)

        self.chk_cleanup = QCheckBox("抓包提取 openid 后自动清空临时抓包目录（隐私保护）")
        f2.addRow(self.chk_cleanup)

        cap_btns = QHBoxLayout()
        b_cert = QPushButton("检查 / 安装抓包根证书")
        b_proxy = QPushButton("恢复原始系统代理")
        b_cert.clicked.connect(self._install_cert)
        b_proxy.clicked.connect(self._restore_proxy)
        cap_btns.addWidget(b_cert)
        cap_btns.addWidget(b_proxy)
        cap_btns.addStretch(1)
        f2.addRow("抓包维护：", cap_btns)
        lay.addWidget(c2)

        # 3. 桌面行为
        c3 = CardFrame()
        v3 = QVBoxLayout(c3)
        v3.setContentsMargins(18, 14, 18, 14)
        v3.setSpacing(8)
        t3 = QLabel("桌面行为与存储")
        t3.setStyleSheet("font-weight: 700;")
        v3.addWidget(t3)

        self.chk_tray = QCheckBox("点击窗口右上角关闭时最小化到系统托盘")
        self.chk_autostart = QCheckBox("Windows 开机自动静默启动（--minimized）")
        r_dir = QHBoxLayout()
        b_dir = QPushButton("打开本地数据目录")
        b_dir.clicked.connect(lambda: os.startfile(str(DATA_DIR)))
        lbl_dir = QLabel(f"加密数据目录：{DATA_DIR}")
        lbl_dir.setStyleSheet("color: #6E675B; font-size: 12px;")
        r_dir.addWidget(b_dir)
        r_dir.addWidget(lbl_dir, 1)

        v3.addWidget(self.chk_tray)
        v3.addWidget(self.chk_autostart)
        v3.addLayout(r_dir)
        lay.addWidget(c3)
        lay.addStretch(1)

        # 绑定变更保存
        for chk in (
            self.chk_auto_checkin,
            self.chk_recheck,
            self.chk_net_time,
            self.chk_auto_renew,
            self.chk_cleanup,
            self.chk_tray,
            self.chk_autostart,
        ):
            chk.toggled.connect(self._save)
        for sp in (self.sp_wx_adv, self.sp_cas_hrs, self.sp_port):
            sp.valueChanged.connect(self._save)

        self.refresh()

    def _sync_now(self) -> None:
        self.lbl_time.setText("正在校时...")
        self.main_win.run_worker(
            lambda: timesync.refresh(force=True),
            on_ok=lambda _r: (self.lbl_time.setText(timesync.status_text()), self.main_win.data_changed.emit()),
        )

    def _install_cert(self) -> None:
        if is_trusted():
            QMessageBox.information(self, "证书状态", "当前用户存储已信任 mitmproxy 根证书。")
            return
        ok, msg = install_trust()
        if ok:
            QMessageBox.information(self, "证书安装", msg)
        else:
            QMessageBox.warning(self, "证书安装", msg)

    def _restore_proxy(self) -> None:
        try:
            restored = SystemProxy.restore_stale()
            if not restored:
                SystemProxy(self.sp_port.value()).disable()
            QMessageBox.information(self, "系统代理", "已检查并恢复系统代理配置。")
        except Exception as exc:
            QMessageBox.warning(self, "恢复失败", str(exc))

    def _save(self) -> None:
        if self._loading:
            return
        s = Settings.instance()
        s.set("scheduler.auto_checkin", self.chk_auto_checkin.isChecked())
        s.set("scheduler.recheck_enabled", self.chk_recheck.isChecked())
        s.set("scheduler.use_network_time", self.chk_net_time.isChecked())
        s.set("renew.auto_enabled", self.chk_auto_renew.isChecked())
        s.set("renew.wxapp_advance_days", self.sp_wx_adv.value())
        s.set("renew.cas_exchange_hours", self.sp_cas_hrs.value())
        s.set("netcap.proxy_port", self.sp_port.value())
        s.set("netcap.auto_cleanup_capture", self.chk_cleanup.isChecked())
        s.set("ui.minimize_to_tray", self.chk_tray.isChecked())

        autostart = self.chk_autostart.isChecked()
        s.set("ui.autostart", autostart)
        try:
            _apply_autostart(autostart)
        except Exception as exc:
            QMessageBox.warning(self, "开机自启设置失败", str(exc))
        self.main_win.data_changed.emit()

    def refresh(self) -> None:
        self._loading = True
        try:
            s = Settings.instance()
            self.chk_auto_checkin.setChecked(bool(s.get("scheduler.auto_checkin", True)))
            self.chk_recheck.setChecked(bool(s.get("scheduler.recheck_enabled", True)))
            self.chk_net_time.setChecked(bool(s.get("scheduler.use_network_time", True)))
            self.chk_auto_renew.setChecked(bool(s.get("renew.auto_enabled", True)))
            self.sp_wx_adv.setValue(int(s.get("renew.wxapp_advance_days", 5) or 5))
            self.sp_cas_hrs.setValue(int(s.get("renew.cas_exchange_hours", 2) or 2))
            self.sp_port.setValue(int(s.get("netcap.proxy_port", 8080) or 8080))
            self.chk_cleanup.setChecked(bool(s.get("netcap.auto_cleanup_capture", True)))
            self.chk_tray.setChecked(bool(s.get("ui.minimize_to_tray", True)))
            self.chk_autostart.setChecked(bool(s.get("ui.autostart", False)))
            self.lbl_time.setText(timesync.status_text())
        finally:
            self._loading = False

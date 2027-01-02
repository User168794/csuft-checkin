# -*- coding: utf-8 -*-
"""后台调度器：基于校准北京时间，负责打卡班次、22:35 复核、补跑与自动续期。"""
import threading
import time
from datetime import datetime, timedelta

from config.settings import Settings
from core import auth, checkin, constants as C, timesync
from core.store import Store
from utils.logger import get_logger

log = get_logger("core.scheduler")


class Scheduler:
    def __init__(self, on_notify=None, on_changed=None):
        self.on_notify = on_notify
        self.on_changed = on_changed
        self._stop = threading.Event()
        self._thread = None
        self._run_lock = threading.Lock()
        self._fired_slots: set[tuple[str, int]] = set()
        self._fired_recheck: set[str] = set()
        self._last_renew_check = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="SpiderScheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def next_slot_text(self) -> str:
        s = Settings.instance()
        if not s.get("scheduler.auto_checkin", True):
            return "下次自动班次：已关闭"
        now = timesync.now()
        cur_min = now.hour * 60 + now.minute
        cands = list(C.SLOTS)
        if s.get("scheduler.recheck_enabled", True):
            cands.append(C.RECHECK_MIN)
        for m in sorted(cands):
            if m > cur_min:
                return f"下次自动班次：今天 {m // 60:02d}:{m % 60:02d}"
        first = sorted(cands)[0]
        tom = (now + timedelta(days=1)).strftime("%m-%d")
        return f"下次自动班次：{tom} {first // 60:02d}:{first % 60:02d}"

    def _notify(self, title: str, msg: str) -> None:
        if self.on_notify:
            try:
                self.on_notify(title, msg)
            except Exception:
                pass

    def _changed(self) -> None:
        if self.on_changed:
            try:
                self.on_changed()
            except Exception:
                pass

    def _loop(self) -> None:
        log.info("调度器启动（%s）", timesync.status_text())
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as e:
                log.warning("调度轮询异常：%s", e)
            self._stop.wait(20.0)

    def _tick(self) -> None:
        s = Settings.instance()
        now = timesync.now()
        day = now.strftime("%Y-%m-%d")
        cur_min = now.hour * 60 + now.minute

        # 1. 自动打卡班次
        if s.get("scheduler.auto_checkin", True):
            for slot in C.SLOTS:
                if cur_min >= slot and cur_min <= C.WINDOW_END_MIN and (day, slot) not in self._fired_slots:
                    # 如果同一分钟附近刚跑过且间隔小于 5 分钟，直接标记当前已过班次
                    self._fired_slots.add((day, slot))
                    if abs(cur_min - slot) <= 2 or (C.WINDOW_START_MIN <= cur_min <= C.CATCHUP_END_MIN):
                        self.run_checkin_all(trigger=f"自动班次 {slot // 60:02d}:{slot % 60:02d}", full_retry=False)
                        break

            # 窗口后补跑（22:31~23:59）：若今日尚无成功打卡记录，补跑一次
            if C.WINDOW_END_MIN < cur_min <= C.CATCHUP_END_MIN and (day, 9999) not in self._fired_slots:
                last_day = Store.instance().get_meta("last_slot_day", "")
                if last_day != day:
                    self._fired_slots.add((day, 9999))
                    self.run_checkin_all(trigger="窗口补跑", full_retry=False)

        # 2. 22:35 复核
        if s.get("scheduler.recheck_enabled", True):
            if cur_min >= C.RECHECK_MIN and cur_min <= C.CATCHUP_END_MIN and day not in self._fired_recheck:
                self._fired_recheck.add(day)
                self.run_recheck_all()

        # 3. 令牌自动续期巡检
        if s.get("renew.auto_enabled", True):
            interval = max(60, int(s.get("renew.check_interval_min", 30) or 30) * 60)
            if time.time() - self._last_renew_check >= interval:
                self._last_renew_check = time.time()
                self.run_renew_due()

    def run_checkin_all(self, trigger: str = "手动打卡", full_retry: bool = True) -> tuple[bool, str]:
        with self._run_lock:
            st = Store.instance()
            accts = st.accounts()
            parts = []
            any_fail = False
            enabled_n = 0
            for idx, a in enumerate(accts, 1):
                tag = f"{idx}号({st.display_name(a)})"
                if not a.get("enabled", True):
                    parts.append(f"{idx}号 已停用")
                    continue
                enabled_n += 1
                try:
                    tok = auth.get_valid_token(st, a)
                    res = checkin.run_once(tok, full_retry=full_retry)
                    parts.append(f"{idx}号 {res.msg}")
                    if not res.ok:
                        any_fail = True
                except auth.NeedLogin as e:
                    any_fail = True
                    parts.append(f"{idx}号 需重登({e})")
                except Exception as e:
                    any_fail = True
                    parts.append(f"{idx}号 异常({e})")
            if enabled_n == 0:
                msg = "没有启用的账号"
                ok = False
            else:
                msg = "；".join(parts)
                ok = not any_fail
            if ok:
                st.set_meta("last_slot_day", timesync.now().strftime("%Y-%m-%d"))
            st.add_record(ok, f"[{trigger}] {msg}")
            st.add_log(f"{trigger}：{msg}")
            self._notify("平安打卡" if ok else "打卡提醒", msg)
            self._changed()
            return ok, msg

    def run_recheck_all(self) -> tuple[bool, str]:
        with self._run_lock:
            st = Store.instance()
            accts = st.accounts()
            parts = []
            all_ok = True
            enabled_n = 0
            for idx, a in enumerate(accts, 1):
                if not a.get("enabled", True):
                    parts.append(f"{idx}号 已停用")
                    continue
                enabled_n += 1
                try:
                    tok = auth.get_valid_token(st, a)
                    res = checkin.query_status(tok)
                    parts.append(f"{idx}号 {res.msg}")
                    if not res.ok:
                        all_ok = False
                except Exception as e:
                    all_ok = False
                    parts.append(f"{idx}号 复核失败({e})")
            if enabled_n == 0:
                msg = "没有启用的账号"
                all_ok = False
            else:
                msg = "；".join(parts)
            st.add_record(all_ok, f"[22:35 复核] {msg}")
            st.add_log(f"22:35 复核：{msg}")
            self._notify("22:35 打卡复核", msg)
            self._changed()
            return all_ok, msg

    def run_renew_due(self) -> None:
        with self._run_lock:
            st = Store.instance()
            s = Settings.instance()
            now_s = int(time.time())
            now_ms = now_s * 1000
            wxapp_adv = int(s.get("renew.wxapp_advance_days", 5) or 5) * 86400
            cas_gap_ms = max(1, int(s.get("renew.cas_exchange_hours", 2) or 2)) * 3600 * 1000

            for idx, a in enumerate(st.accounts(), 1):
                if not a.get("enabled", True):
                    continue
                mode = a.get("auth_mode", "cas_sms")
                if mode == "wxapp":
                    exp = int(a.get("access_exp") or 0)
                    if exp - now_s <= wxapp_adv:
                        try:
                            auth.renew_account(st, a, fast=True)
                            st.add_log(f"自动续期：{idx}号（wxapp openid）已刷新 18.56 天令牌")
                        except Exception as e:
                            st.add_log(f"自动续期：{idx}号（wxapp）失败（{e}）")
                else:
                    # CAS 会话按 2 小时换票；死会话不重复打 CAS
                    if a.get("tgc_dead"):
                        exp_sec = int(a.get("refresh_exp") or 0)
                        if exp_sec > now_s and exp_sec - now_s <= 86400 and a.get("refresh_warned_exp") != exp_sec:
                            st.update_account(a["id"], refresh_warned_exp=exp_sec)
                            dt = datetime.fromtimestamp(exp_sec).strftime("%m-%d %H:%M")
                            self._notify("令牌即将到期", f"{idx}号打卡令牌将于 {dt} 到期，请重新登录")
                            st.add_log(f"临期提醒：{idx}号打卡令牌将于 {dt} 到期")
                        continue
                    last_ok = int(a.get("last_renew_ok") or 0)
                    if now_ms - last_ok >= cas_gap_ms:
                        try:
                            updated = auth.renew_account(st, a, fast=True)
                            dt = datetime.fromtimestamp(updated.get("refresh_exp", 0)).strftime("%m-%d %H:%M")
                            st.add_log(f"自动换票：{idx}号成功，令牌有效至 {dt}")
                        except auth.NeedLogin as e:
                            st.add_log(f"自动换票：{idx}号会话已失效（{e}）")
                            self._notify("登录会话失效", f"{idx}号会话已失效，请重新登录（现有令牌到期前打卡不受影响）")
                        except Exception as e:
                            st.add_log(f"自动换票：{idx}号临时失败（{e}）")
            self._changed()

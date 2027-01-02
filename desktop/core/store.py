# -*- coding: utf-8 -*-
"""DPAPI 加密本地存储：多账号（wxapp openid / CAS 短信 / CAS 密码）、日志与记录。"""
import base64
import copy
import ctypes
import ctypes.wintypes as wt
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from utils.paths import STATE_BAK, STATE_FILE, ensure_runtime_dirs
from utils.redact import mask_openid, mask_phone, redact_text

MAX_ACCOUNTS = 20
MAX_LOGS = 500
MAX_RECORDS = 30
BACKUP_FORMAT = "thespider-checkin-backup"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi_protect(raw: bytes) -> bytes:
    blob_in = _DATA_BLOB(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_byte)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blob_in), "TheSpiderCheckin", None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise RuntimeError("DPAPI 加密失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(enc: bytes) -> bytes:
    blob_in = _DATA_BLOB(len(enc), ctypes.cast(ctypes.create_string_buffer(enc, len(enc)), ctypes.POINTER(ctypes.c_byte)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise RuntimeError("DPAPI 解密失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _empty_state() -> dict:
    return {
        "accounts": [],
        "records": [],
        "logs": [],
        "last": None,
        "last_attempt_ts": 0,
        "last_slot_day": "",
        "last_recheck_day": "",
        "next_exchange_ts": 0,
    }


class Store:
    _inst = None
    _lock = threading.RLock()

    def __init__(self, state_file: Path | None = None, use_dpapi: bool = True):
        self._file = state_file or STATE_FILE
        self._bak = Path(str(self._file) + ".bak") if state_file else STATE_BAK
        self._dpapi = use_dpapi and (os.name == "nt")
        self._data = _empty_state()
        self._load()

    @classmethod
    def instance(cls) -> "Store":
        with cls._lock:
            if cls._inst is None:
                cls._inst = cls()
            return cls._inst

    def _decode_bytes(self, raw: bytes) -> dict:
        if self._dpapi:
            raw = _dpapi_unprotect(raw)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("状态格式异常")
        base = _empty_state()
        base.update(data)
        return base

    def _load(self) -> None:
        ensure_runtime_dirs()
        for p in (self._file, self._bak):
            if p.exists():
                try:
                    self._data = self._decode_bytes(p.read_bytes())
                    return
                except Exception:
                    continue
        self._data = _empty_state()

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(self._data, ensure_ascii=False).encode("utf-8")
        payload = _dpapi_protect(raw) if self._dpapi else raw
        tmp = Path(str(self._file) + ".tmp")
        tmp.write_bytes(payload)
        if self._file.exists():
            try:
                self._bak.write_bytes(self._file.read_bytes())
            except Exception:
                pass
        os.replace(tmp, self._file)

    # ---------- 账号管理 ----------
    def accounts(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._data["accounts"])

    def get_account(self, acct_id: str) -> dict | None:
        with self._lock:
            for a in self._data["accounts"]:
                if a.get("id") == acct_id:
                    return copy.deepcopy(a)
        return None

    def upsert_account(self, acct: dict) -> dict:
        with self._lock:
            accts = self._data["accounts"]
            aid = acct.get("id") or secrets.token_hex(6)
            acct = copy.deepcopy(acct)
            acct["id"] = aid
            acct.setdefault("enabled", True)
            acct.setdefault("note", "")
            acct.setdefault("auth_mode", "cas_sms")
            acct.setdefault("tgc_dead", False)
            acct.setdefault("exchange_fail", False)
            acct.setdefault("refresh_warned_exp", 0)
            for i, old in enumerate(accts):
                if old.get("id") == aid or (
                    acct.get("label") and old.get("label") == acct.get("label")
                    and old.get("auth_mode") == acct.get("auth_mode")
                ):
                    merged = copy.deepcopy(old)
                    merged.update(acct)
                    merged["id"] = old["id"]
                    accts[i] = merged
                    self._save()
                    return copy.deepcopy(merged)
            if len(accts) >= MAX_ACCOUNTS:
                raise ValueError(f"账号数量已达上限 {MAX_ACCOUNTS} 个")
            accts.append(acct)
            self._save()
            return copy.deepcopy(acct)

    def update_account(self, acct_id: str, **fields) -> dict | None:
        with self._lock:
            for a in self._data["accounts"]:
                if a.get("id") == acct_id:
                    a.update(fields)
                    self._save()
                    return copy.deepcopy(a)
        return None

    def remove_account(self, acct_id: str) -> bool:
        with self._lock:
            before = len(self._data["accounts"])
            self._data["accounts"] = [a for a in self._data["accounts"] if a.get("id") != acct_id]
            changed = len(self._data["accounts"]) != before
            if changed:
                self._save()
            return changed

    def move_account(self, acct_id: str, delta: int) -> None:
        with self._lock:
            accts = self._data["accounts"]
            idx = next((i for i, a in enumerate(accts) if a.get("id") == acct_id), -1)
            to = idx + delta
            if 0 <= idx < len(accts) and 0 <= to < len(accts):
                accts[idx], accts[to] = accts[to], accts[idx]
                self._save()

    @staticmethod
    def display_name(acct: dict) -> str:
        mode = acct.get("auth_mode", "")
        label = acct.get("label", "")
        if mode == "wxapp":
            name = mask_openid(acct.get("openid", "")) or label or "小程序账号"
            if acct.get("account_no"):
                name = acct["account_no"][:3] + "****" + acct["account_no"][-2:] + f" ({name})"
        else:
            name = mask_phone(label) if label.isdigit() and len(label) == 11 else (label or "CAS账号")
        if acct.get("note"):
            name += f" [{acct['note']}]"
        return name

    # ---------- 调度状态 ----------
    def get_meta(self, key: str, default=None):
        with self._lock:
            return copy.deepcopy(self._data.get(key, default))

    def set_meta(self, key: str, value) -> None:
        with self._lock:
            self._data[key] = copy.deepcopy(value)
            self._save()

    # ---------- 日志与记录（自动脱敏） ----------
    def add_log(self, text: str) -> None:
        with self._lock:
            logs = self._data["logs"]
            logs.insert(0, {"ts": int(time.time() * 1000), "t": redact_text(str(text))})
            del logs[MAX_LOGS:]
            self._save()

    def logs(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._data["logs"])

    def add_record(self, ok: bool, msg: str) -> None:
        with self._lock:
            rec = {"ts": int(time.time() * 1000), "ok": bool(ok), "msg": redact_text(str(msg))}
            self._data["last"] = rec
            recs = self._data["records"]
            recs.insert(0, rec)
            del recs[MAX_RECORDS:]
            self._save()

    def records(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._data["records"])

    def export_redacted_diagnostics(self) -> dict:
        with self._lock:
            return {
                "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "accounts": [
                    {
                        "name": self.display_name(a),
                        "auth_mode": a.get("auth_mode"),
                        "enabled": a.get("enabled", True),
                        "access_exp": a.get("access_exp", 0),
                        "refresh_exp": a.get("refresh_exp", 0),
                        "tgc_dead": a.get("tgc_dead", False),
                        "last_renew_ok": a.get("last_renew_ok", 0),
                    }
                    for a in self._data["accounts"]
                ],
                "records": copy.deepcopy(self._data["records"]),
                "logs": copy.deepcopy(self._data["logs"]),
            }

    # ---------- 密码加密备份（PBKDF2 + AES-GCM） ----------
    def export_sealed_backup(self, password: str) -> str:
        if not password or len(password) < 4:
            raise ValueError("备份密码至少 4 位")
        with self._lock:
            plain = json.dumps({
                "format": BACKUP_FORMAT,
                "version": 1,
                "exported_at": int(time.time() * 1000),
                "accounts": self._data["accounts"],
            }, ensure_ascii=False).encode("utf-8")
        salt = secrets.token_bytes(16)
        iv = secrets.token_bytes(12)
        key = _derive_key(password, salt, 120_000)
        ct = AESGCM(key).encrypt(iv, plain, None)
        return json.dumps({
            "format": BACKUP_FORMAT,
            "version": 1,
            "kdf": "PBKDF2WithHmacSHA256",
            "iterations": 120_000,
            "salt": base64.b64encode(salt).decode("ascii"),
            "iv": base64.b64encode(iv).decode("ascii"),
            "data": base64.b64encode(ct).decode("ascii"),
        }, ensure_ascii=False)

    def import_sealed_backup(self, envelope_text: str, password: str) -> int:
        if not password:
            raise ValueError("请输入备份密码")
        env = json.loads(envelope_text)
        if env.get("format") != BACKUP_FORMAT:
            raise ValueError("不是 The Spider 平安打卡备份文件")
        salt = base64.b64decode(env["salt"])
        iv = base64.b64decode(env["iv"])
        ct = base64.b64decode(env["data"])
        iters = int(env.get("iterations", 120_000))
        key = _derive_key(password, salt, iters)
        plain = AESGCM(key).decrypt(iv, ct, None)
        payload = json.loads(plain.decode("utf-8"))
        arr = payload.get("accounts") or []
        count = 0
        for item in arr:
            if not isinstance(item, dict):
                continue
            item = copy.deepcopy(item)
            item["exchange_fail"] = False
            item["tgc_dead"] = False
            item["refresh_warned_exp"] = 0
            try:
                self.upsert_account(item)
                count += 1
            except ValueError:
                break
        return count


def _derive_key(password: str, salt: bytes, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))

# -*- coding: utf-8 -*-
"""The Spider 打卡桌面版离线单元测试（覆盖脱敏、存储、备份、签名、抓包识别与代理恢复）。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

DESKTOP_ROOT = Path(__file__).resolve().parent.parent
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from core import checkin, constants as C  # noqa: E402
from core.store import Store  # noqa: E402
from netcap import addon_save  # noqa: E402
from netcap.system_proxy import SystemProxy  # noqa: E402
from utils.redact import mask_openid, mask_phone, redact_text  # noqa: E402


class RedactTests(unittest.TestCase):
    def test_masks_sensitive_tokens(self):
        self.assertEqual(mask_phone("13800138000"), "138****8000")
        oid = "o1234567890abcdefghijklmnop"
        self.assertEqual(mask_openid(oid), "o123****mnop")
        self.assertNotIn(oid, redact_text(f"hit openid={oid}"))
        sample_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF123456"
        redacted = redact_text(f"Authorization: Bearer {sample_jwt} phone 13800138000 TGC=TGT-9988776655")
        self.assertNotIn(sample_jwt, redacted)
        self.assertNotIn("13800138000", redacted)
        self.assertNotIn("TGT-9988776655", redacted)


class CheckinCryptoTests(unittest.TestCase):
    def test_flysource_sign_and_coords(self):
        sig1 = checkin.flysource_sign("/api/checkin", "tok123", t_ms=1700000000000)
        sig2 = checkin.flysource_sign("/api/checkin", "tok123", t_ms=1700000000000)
        self.assertEqual(sig1, sig2)
        self.assertIn("1.MTcwMDAwMDAwMDAwMA==", sig1)
        self.assertEqual(len(sig1.split("1.", 1)[0]), 32)

        self.assertEqual(checkin.java_round6(28.1337194), 28.133719)
        self.assertEqual(checkin.java_round6(28.1337195), 28.13372)
        for _ in range(25):
            lat, lng = checkin.rand_coord()
            d = checkin.distance_m(C.ORIGIN_LAT, C.ORIGIN_LNG, lat, lng)
            self.assertLessEqual(d, C.R1_M + C.R2_M + 1.0)
            self.assertGreaterEqual(d, 0.0)


class StoreAndBackupTests(unittest.TestCase):
    def test_dpapi_store_and_sealed_backup_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.dat"
            st = Store(state_file=p, use_dpapi=(os.name == "nt"))
            acct = st.upsert_account(
                {
                    "auth_mode": "wxapp",
                    "label": "o12345...mnop",
                    "openid": "o1234567890abcdefghijklmnop",
                    "access_token": "eyJhbGciOiJIUzI1NiJ9.eyJleHAiOjE5MDAwMDAwMDB9.sig",
                    "access_exp": 1900000000,
                }
            )
            st.add_log("login success for 13800138000 openid=o1234567890abcdefghijklmnop")
            st.add_record(True, "ok")

            # Raw file on Windows must be DPAPI encrypted, not plaintext JSON
            if os.name == "nt":
                raw_bytes = p.read_bytes()
                self.assertNotIn(b"o1234567890abcdefghijklmnop", raw_bytes)

            # Re-open from disk
            st2 = Store(state_file=p, use_dpapi=(os.name == "nt"))
            self.assertEqual(len(st2.accounts()), 1)
            self.assertEqual(st2.accounts()[0]["openid"], acct["openid"])
            self.assertNotIn("13800138000", st2.logs()[0]["t"])

            # Sealed backup roundtrip
            env = st2.export_sealed_backup("Passw0rd!")
            self.assertNotIn("o1234567890abcdefghijklmnop", env)

            p2 = Path(td) / "state2.dat"
            st3 = Store(state_file=p2, use_dpapi=False)
            cnt = st3.import_sealed_backup(env, "Passw0rd!")
            self.assertEqual(cnt, 1)
            self.assertEqual(st3.accounts()[0]["openid"], "o1234567890abcdefghijklmnop")

            with self.assertRaises(Exception):
                st3.import_sealed_backup(env, "WrongPass")


class NetcapAddonTests(unittest.TestCase):
    def test_addon_captures_wxapp_openid_only_for_school_domain(self):
        with tempfile.TemporaryDirectory() as td:
            cap = Path(td)
            flows_file = cap / "flows.jsonl"
            oid_file = cap / "detected_openid.json"
            with (
                mock.patch.object(addon_save, "_CAPTURE_DIR", cap),
                mock.patch.object(addon_save, "_FLOWS_FILE", flows_file),
                mock.patch.object(addon_save, "_OPENID_FILE", oid_file),
            ):
                saver = addon_save.CheckinSaver()

                # Non-school domain must be ignored
                other_flow = mock.MagicMock()
                other_flow.request.pretty_host = "example.com"
                other_flow.request.path = "/oauth/token"
                saver.response(other_flow)
                self.assertFalse(oid_file.exists())

                # School wxapp oauth/token flow
                oid = "oAbCdEfGhIjKlMnOpQrStUvWxYz1"
                school_flow = mock.MagicMock()
                school_flow.request.pretty_host = "simp.csuft.edu.cn"
                school_flow.request.method = "POST"
                school_flow.request.path = "/oauth/token?tenantId=000000"
                school_flow.request.get_text.return_value = f"grant_type=wxapp&username={oid}&scope=all"
                school_flow.response.status_code = 200
                saver.response(school_flow)

                self.assertTrue(oid_file.exists())
                detected = json.loads(oid_file.read_text(encoding="utf-8"))
                self.assertEqual(detected["openid"], oid)
                flows_txt = flows_file.read_text(encoding="utf-8")
                self.assertNotIn(oid, flows_txt)  # flows log stays redacted


class SystemProxyTests(unittest.TestCase):
    def test_enable_disable_and_restore_stale_uses_mock_reg(self):
        with tempfile.TemporaryDirectory() as td:
            bak = Path(td) / "backup.json"
            written = []
            initial = {"ProxyEnable": 1, "ProxyServer": "127.0.0.1:7897", "ProxyOverride": "<local>"}
            with (
                mock.patch("netcap.system_proxy._BACKUP_PATH", bak),
                mock.patch("netcap.system_proxy._read_reg", return_value=initial),
                mock.patch("netcap.system_proxy._write_reg", side_effect=lambda e, s, o: written.append((e, s, o))),
            ):
                sp = SystemProxy(port=8899)
                sp.enable()
                self.assertTrue(bak.exists())
                self.assertEqual(written[-1][0], 1)
                self.assertEqual(written[-1][1], "127.0.0.1:8899")

                # Simulate crash + restore_stale on next launch
                self.assertTrue(SystemProxy.restore_stale())
                self.assertFalse(bak.exists())
                self.assertEqual(written[-1], (1, "127.0.0.1:7897", "<local>"))


if __name__ == "__main__":
    unittest.main()

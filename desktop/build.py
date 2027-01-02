# -*- coding: utf-8 -*-
"""PyInstaller 打包脚本：产出 dist/TheSpiderCheckin.exe（内嵌抓包与全部依赖）。"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
DIST = ROOT / "dist"
BUILD = ROOT / "build"


def ensure_ico() -> Path | None:
    jpg = ASSETS / "app_icon.jpg"
    ico = ASSETS / "app_icon.ico"
    if jpg.exists():
        from PIL import Image

        im = Image.open(jpg).convert("RGBA")
        im.save(ico, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        return ico
    return None


def main() -> int:
    ico = ensure_ico()
    for d in (BUILD, DIST):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "TheSpiderCheckin",
        "--paths",
        str(ROOT),
        "--add-data",
        f"{ASSETS};assets",
        "--add-data",
        f"{ROOT / 'netcap' / 'addon_save.py'};netcap",
        "--collect-all",
        "mitmproxy",
        "--collect-all",
        "curl_cffi",
        "--collect-submodules",
        "cryptography",
        "--hidden-import",
        "utils.redact",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "pandas",
        "--exclude-module",
        "numpy",
    ]
    if ico and ico.exists():
        cmd += ["--icon", str(ico)]
    cmd.append(str(ROOT / "app.py"))

    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        return res.returncode

    exe = DIST / "TheSpiderCheckin.exe"
    if not exe.exists():
        print("Build finished but exe missing:", exe)
        return 1
    size_mb = exe.stat().st_size / (1024 * 1024)
    print(f"Built OK: {exe} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

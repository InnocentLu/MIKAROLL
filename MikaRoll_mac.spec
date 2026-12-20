# -*- mode: python ; coding: utf-8 -*-
import json
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files
import playwright

project = Path(SPECPATH)
test_build = os.environ.get("MIKAROLL_TEST_BUILD") == "1"
bundle_name = "MikaRoll 2.1.1 Test.app" if test_build else "MikaRoll.app"

datas = [(str(project / name), name) for name in ("image", "engines", "utils")]
datas += collect_data_files('latex2mathml')

binaries = []
hiddenimports = ['pyexpat', 'xml.parsers.expat']
tmp_ret = collect_all('customtkinter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('tkinterdnd2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('playwright')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

registry = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
revision = next(
    browser["revision"] for browser in json.loads(registry.read_text())["browsers"]
    if browser["name"] == "chromium-headless-shell"
)
browser_name = f"chromium_headless_shell-{revision}"
browser_root = Path(os.environ.get("MIKAROLL_BROWSER_DIR", project / "ms-playwright"))
browser = browser_root / browser_name
if not list(browser.glob("chrome-headless-shell-mac-*/chrome-headless-shell")):
    raise SystemExit(f"没有匹配的 Chromium 内核 {browser}。请设置 PLAYWRIGHT_BROWSERS_PATH 后执行 playwright install --only-shell chromium。")
for path in browser.rglob("*"):
    if path.is_file():
        destination = str(Path("ms-playwright") / browser_name / path.parent.relative_to(browser))
        entries = binaries if path.name == "chrome-headless-shell" or path.suffix == ".dylib" else datas
        entries.append((str(path), destination))

for tool in ("ffmpeg", "pandoc"):
    path = Path(os.environ.get(f"MIKAROLL_{tool.upper()}", project / "bin" / tool))
    if path.is_file():
        binaries.append((str(path), "bin"))

a = Analysis(
    [str(project / 'main.py')],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'pytest', 'matplotlib', 'scipy', 'pandas'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MikaRoll',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(project / 'image' / 'icon.icns')],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MikaRoll',
)

app = BUNDLE(
    coll,
    name=bundle_name,
    icon=str(project / 'image' / 'icon.icns'),
    bundle_identifier='com.innocentlu.mikaroll.test.211' if test_build else 'com.innocentlu.mikaroll',
    version='2.1.1' if test_build else None,
    info_plist={
        'NSAppleEventsUsageDescription': 'MikaRoll 需要控制 Word、Keynote、Pages 或 Numbers 以在本机转换文档。',
    }
)

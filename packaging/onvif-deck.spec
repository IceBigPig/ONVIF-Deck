# -*- mode: python ; coding: utf-8 -*-
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

project_root = Path(SPECPATH).parent
init_text = (project_root / "src" / "onvif_scanner" / "__init__.py").read_text(
    encoding="utf-8"
)
version_match = re.search(r'__version__\s*=\s*"([^"]+)"', init_text)
app_version = version_match.group(1) if version_match else "0.0.0"

if sys.platform == "darwin":
    hiddenimports = ["keyring.backends.macOS"]
    bundle_name = "ONVIF设备工作台"
elif sys.platform == "win32":
    hiddenimports = ["keyring.backends.Windows"]
    bundle_name = "ONVIF-Deck"
else:
    hiddenimports = ["keyring.backends.SecretService", "keyring.backends.kwallet"]
    bundle_name = "ONVIF-Deck"

icons_dir = project_root / "packaging" / "icons"
exe_icon = str(icons_dir / "onvif-deck.ico") if sys.platform == "win32" else None
datas = [(str(icons_dir / "onvif-deck.png"), "onvif_scanner/assets")]
binaries = []
collected = collect_all("imageio_ffmpeg")
datas += collected[0]
binaries += collected[1]
hiddenimports += collected[2]

analysis = Analysis(
    [str(project_root / "run.py")],
    pathex=[str(project_root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "cv2",
        "numpy",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=bundle_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=exe_icon,
)
collection = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=bundle_name,
)

if sys.platform == "darwin":
    app = BUNDLE(
        collection,
        name=f"{bundle_name}.app",
        icon=str(icons_dir / "onvif-deck.icns"),
        bundle_identifier="io.github.icebigpig.onvif-deck",
        info_plist={
            "CFBundleDisplayName": "ONVIF Deck",
            "CFBundleShortVersionString": app_version,
            "CFBundleVersion": app_version,
            "LSApplicationCategoryType": "public.app-category.utilities",
            "NSHighResolutionCapable": True,
            "NSLocalNetworkUsageDescription": "用于扫描并连接局域网中的 ONVIF 摄像头。",
        },
    )

# -*- mode: python ; coding: utf-8 -*-
# Build with:  pyinstaller --noconfirm --clean figure-preorder-indexer.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "templates"), "templates"),
    (str(ROOT / "static"), "static"),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.txt"), "."),
]
binaries = []
hiddenimports = ["vendors.amiami", "vendors.goodsmile", "bs4", "dateutil.parser", "dateutil.tz"]

# Playwright ships its own driver; the browser itself is NOT bundled (Edge or Chrome is used).
for package in ("playwright",):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden
hiddenimports += collect_submodules("uvicorn")

icon = ROOT / "static" / "img" / "app.ico"

a = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "ruff", "PIL", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FigurePreOrderIndexer",
    debug=False,
    strip=False,
    upx=False,
    console=True,  # keeps a window open so people can see the address and close the app
    icon=str(icon) if sys.platform.startswith("win") and icon.exists() else None,
)

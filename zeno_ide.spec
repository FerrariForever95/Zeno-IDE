# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Zeno OS IDE (Linux binary & Windows .exe)."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = (
    ["PIL._tkinter_imaging", "serial.tools.list_ports"]
    + collect_submodules("zenblocks")
    + collect_submodules("core")
    + collect_submodules("ui")
)

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[
        ("plugins", "plugins"),
        ("resources", "resources"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ZenoOS-IDE",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
)

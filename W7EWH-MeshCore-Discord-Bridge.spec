# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

datas = collect_data_files("certifi")
binaries = collect_dynamic_libs("winrt")
hiddenimports = (
    collect_submodules("meshcore")
    + collect_submodules("discord")
    + collect_submodules("winrt")
    + [
        "bleak.backends.winrt.client",
        "bleak.backends.winrt.scanner",
        "bleak.backends.winrt.util",
        "serial.tools.list_ports_windows",
    ]
)

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "pytest",
        "bleak.backends.bluezdbus",
        "bleak.backends.corebluetooth",
        "bleak.backends.p4android",
        "dbus_fast",
        "objc",
        "jnius",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="W7EWH MeshCore Discord Bridge",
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
    icon="assets/app_icon.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="W7EWH MeshCore Discord Bridge",
)

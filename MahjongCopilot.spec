# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=collect_data_files('mitmproxy') + collect_data_files('publicsuffix2'),
    # Passlib resolves its hash handlers lazily. mitmproxy_rs loads its
    # Windows backend from Rust. The torch and Playwright hooks collect
    # their own libraries and driver files.
    hiddenimports=collect_submodules('passlib.handlers') + [
        'bcrypt', 'mitmproxy_rs', 'mitmproxy_windows',
        'libriichi.libriichi', 'liqi_proto.liqi_pb2',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['riichi'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MahjongCopilot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    contents_directory='_internal',
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['resources\\icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='MahjongCopilot',
)

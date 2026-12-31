# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['src\\INetRadio.py'],
    pathex=['src'],
    binaries=[],
    datas=[('src\\genres.json', '.'), ('src\\radios.json', '.'), ('src\\config.json', '.'), ('src\\config.default.json', '.'), ('src\\style.css', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [('O', None, 'OPTION'), ('O', None, 'OPTION')],
    exclude_binaries=True,
    name='INetRadio',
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
    icon=['src\\rc\\icons\\headphone.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='INetRadio',
)

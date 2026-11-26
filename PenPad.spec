# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['PenPad.pyw'],
    pathex=[],
    binaries=[],
    datas=[
        ('wintab/wintab32.dll', 'wintab'),
        ('wintab/psm.json', 'wintab'),
        # LGPL 版 ffmpeg（BtbN 构建）。9 个文件约 152MB：
        # ffmpeg.exe + 7 个 DLL + LICENSE.txt。
        # 一定要带上 LICENSE.txt——LGPL 要求随分发附带许可证全文。
        ('vendor/ffmpeg-lgpl/*', 'vendor/ffmpeg-lgpl'),
        # 内置电子说明书：程序里「说明书」按钮 / F1 打开 docs/manual.html
        ('docs/manual.html', 'docs'),
    ],
    hiddenimports=[
        'penpad_h264', 'discovery', 'encoder', 'psm_bridge', 'pairing',
        'segno',
        'server', 'numpy', 'mss', 'websockets', 'PIL.Image', 'PIL.ImageDraw',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PenPad',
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
    icon=['icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='PenPad',
)

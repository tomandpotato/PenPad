# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['PenPad.pyw'],
    pathex=[],
    binaries=[],
    datas=[
        ('wintab/wintab32.dll', 'wintab'),
        ('wintab/psm.json', 'wintab'),
        # 自编译的最小 LGPL ffmpeg：单文件静态 exe，只有 ddagrab + h264 硬编，
        # 从 152MB（BtbN 全量共享版）砍到 ~9MB。
        # LICENSE.txt + BUILD.txt 必须带上：LGPL 要求随分发附带许可证全文，
        # 以及"怎么拿到/重建这个库的源码"的说明。
        ('vendor/ffmpeg-slim/*', 'vendor/ffmpeg-slim'),
        # 内置电子说明书：程序里「说明书」按钮 / F1 打开 docs/manual.html
        ('docs/manual.html', 'docs'),
    ],
    hiddenimports=[
        'penpad_h264', 'discovery', 'encoder', 'psm_bridge', 'pen_injector',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 瘦身：这些包一行都用不上，硬排掉，免得哪天有人随手 import 又把 38MB 背回来。
    #   numpy   —— 只有老的 MJPEG 网页版（server.py 的抓屏/图标）用
    #   PIL      —— 同上（JPEG 编码、图标生成）
    #   mss      —— 同上（GDI 抓屏）
    #   websockets —— 同上（webSocket 版），这里走裸 TCP
    #   server   —— 老网页版整块，笔注入已拆到 pen_injector.py
    #   asyncio  —— 跟着 websockets 走的
    #   hashlib / ssl —— 配对码原来是 secrets.choice 生成的，它拖进 _hashlib.pyd
    #                  + libcrypto-3.dll（4.9MB）；改成 os.urandom 之后运行时
    #                  一个都不 import（实测 sys.modules 里没有），直接排掉
    excludes=[
        'numpy', 'PIL', 'mss', 'websockets', 'websockets.legacy',
        'server', 'asyncio', 'imageio_ffmpeg', 'imageio',
        'hashlib', '_hashlib', 'ssl', '_ssl',
    ],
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

# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['PenPad.pyw'],
    # third_party 里放着纯 Python 的 segno（扫码绑定的二维码生成器）。
    # 不把它加进搜索路径，hiddenimports 里的 'segno' 就解析不到——
    # 打出来的 exe 里「扫码绑定」会在运行时报 ModuleNotFoundError。
    pathex=['third_party'],
    binaries=[],
    datas=[
        ('wintab/wintab32.dll', 'wintab'),
        ('wintab/psm.json', 'wintab'),
        # 静态 slim 版 ffmpeg：ffmpeg.exe + LICENSE.txt + BUILD.txt，约 2.4MB。
        # 低延迟参数里的 -rc cbr_ld_hq 只有它认——BtbN 的完整 LGPL 构建
        # 虽然更新，但没编进这个 rc 枚举，用它连启动探测都过不了。
        # 一定要带上 LICENSE.txt——LGPL 要求随分发附带许可证全文。
        ('vendor/ffmpeg-slim/*', 'vendor/ffmpeg-slim'),
        # 第三方许可证汇总目录。分发时**必须**随包附带：
        # ffmpeg 是 LGPL、wintab 是 MIT、cryptography 是 Apache-2.0/BSD、
        # cffi/segno/setuptools 是 MIT 或 BSD、PyInstaller 的 bootloader 是
        # GPL-2.0 + 例外条款。这几个许可证全都要求「随分发附带声明」。
        # 每个文件的内容与出处见 THIRD-PARTY-NOTICES.md。
        ('licenses/*', 'licenses'),
        # MIT 明确要求保留版权声明：wintab 的许可证和来源说明必须进包，
        # 只放 DLL 不放许可证等于没满足 MIT 第 1 条。
        ('wintab/LICENSE-pain-studio-mask.txt', 'wintab'),
        ('wintab/SOURCE.txt', 'wintab'),
        # 内置电子说明书：程序里「说明书」按钮 / F1 打开 docs/manual.html
        ('docs/manual.html', 'docs'),
    ],
    # 只留真正会被启动器 import 到的模块。
    # 'server' / 'numpy' / 'mss' / 'websockets' / 'PIL' 一律不进包——
    # 它们只属于老的 MJPEG 网页版（server.py），而 penpad_h264.py 已经从
    # pen_injector 拿笔注入了，包体因此从 78MB 掉回 27MB。
    hiddenimports=[
        'penpad_h264', 'discovery', 'encoder', 'psm_bridge', 'pairing',
        'pen_injector', 'tls_stream',
        'version', 'update_check',
        'segno',
        # P3 传输加密：证书生成要 cryptography（自签 EC P-256），
        # 它的 Rust 扩展又依赖 cffi 的 _cffi_backend。两个都得显式声明，
        # 否则打出来的 exe 会在「第一次生成证书」时才报 ModuleNotFoundError。
        'cryptography', 'cffi',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 双保险：就算哪天谁又 import 了 server，也别把整棵图像依赖打包进来。
    excludes=['server', 'numpy', 'mss', 'websockets', 'PIL'],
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

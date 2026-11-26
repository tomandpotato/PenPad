#!/usr/bin/env python3
"""PenPad 打包脚本。

干三件事：
  1. 用 .build-venv 里的 PyInstaller 按 PenPad.spec 打目录版 dist\\PenPad
  2. 删掉 _internal 根目录里那套重复的 ffmpeg DLL（白占 150MB）
  3. 检查产物：主程序、LGPL ffmpeg + 许可证、wintab、以及有没有混进 GPL 组件

为什么会有重复的 DLL：PyInstaller 收集依赖时把 ffmpeg.exe 依赖的 7 个 DLL
放到了 _internal 根目录，同时我们又用 datas 把它们复制到了
_internal\\vendor\\ffmpeg-lgpl。两份一模一样。ffmpeg.exe 在 vendor 子目录里，
Windows 加载 DLL 时优先找 exe 同目录，所以根目录那套是多余的。

用法：
    python pack.py
"""
import glob
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(ROOT, ".build-venv", "Scripts", "python.exe")
DIST = os.path.join(ROOT, "dist", "PenPad")
INTERNAL = os.path.join(DIST, "_internal")

# 这些 DLL 在 _internal 根目录的副本可以删（vendor 子目录里还有一份）。
# 换成静态 slim ffmpeg 之后它们本来就不会出现了，这段保留只是为了旧构建
# 目录或者哪天又换回共享版时还能自动清掉。
DUP_DLLS = [
    "avcodec-63.dll", "avfilter-12.dll", "avformat-63.dll",
    "avdevice-63.dll", "avutil-61.dll", "swscale-10.dll", "swresample-7.dll",
]

REQUIRED = [
    ("PenPad.exe", "主程序"),
    (os.path.join("_internal", "vendor", "ffmpeg-slim", "ffmpeg.exe"), "最小 LGPL ffmpeg"),
    (os.path.join("_internal", "vendor", "ffmpeg-slim", "LICENSE.txt"), "LGPL 许可证"),
    (os.path.join("_internal", "vendor", "ffmpeg-slim", "BUILD.txt"), "构建说明/源码出处"),
    (os.path.join("_internal", "wintab", "wintab32.dll"), "虚拟数位板"),
    (os.path.join("_internal", "docs", "manual.html"), "内置说明书"),
]


def step(msg):
    print("\n[%s]" % msg, flush=True)


def main():
    if not os.path.isfile(VENV_PY):
        print("找不到打包环境：%s" % VENV_PY)
        return 1

    step("1/3 PyInstaller 打包")
    r = subprocess.run(
        [VENV_PY, "-m", "PyInstaller", "PenPad.spec", "--noconfirm", "--clean"],
        cwd=ROOT)
    if r.returncode != 0:
        print("PyInstaller 失败（退出码 %d）" % r.returncode)
        return 1

    step("2/3 清理重复的 ffmpeg DLL")
    freed = 0
    for name in DUP_DLLS:
        p = os.path.join(INTERNAL, name)
        if os.path.isfile(p):
            freed += os.path.getsize(p)
            os.remove(p)
    print("    释放 %.1f MB" % (freed / 1024 / 1024))

    step("3/3 检查产物")
    total = 0
    count = 0
    for dirpath, _, files in os.walk(DIST):
        for f in files:
            total += os.path.getsize(os.path.join(dirpath, f))
            count += 1
    print("    总大小 %.1f MB，%d 个文件" % (total / 1024 / 1024, count))

    bad = 0
    for rel, desc in REQUIRED:
        if os.path.exists(os.path.join(DIST, rel)):
            print("    OK   %s" % desc)
        else:
            print("    缺失 %s -> %s" % (desc, rel))
            bad += 1

    # 合规：包里不能有 libx264 / libx265
    gpl = []
    for dirpath, _, files in os.walk(DIST):
        for f in files:
            if "x264" in f.lower() or "x265" in f.lower():
                gpl.append(os.path.join(dirpath, f))
    if gpl:
        print("    警告：包里出现了 x264/x265（GPL 组件）")
        for g in gpl:
            print("      %s" % g)
        bad += 1
    else:
        print("    OK   GPL 组件已排除")

    print()
    if bad:
        print("打包完成，但有 %d 个问题，先别发。" % bad)
        return 1
    print("打包完成，产物可用：dist\\PenPad\\")
    return 0


if __name__ == "__main__":
    sys.exit(main())

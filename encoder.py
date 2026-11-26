#!/usr/bin/env python3
"""硬件编码器自动探测。

为什么要这个：
    `ffmpeg -encoders` 里永远列着 h264_nvenc / h264_amf / h264_qsv，
    哪怕机器上根本没有对应的显卡。列表里有 ≠ 能用——没有 N 卡的机器
    一启动 h264_nvenc 就报 "Cannot load nvcuda.dll"。
    所以必须拿真数据跑一帧，看它到底出不出得来。

探测顺序按「这台机器上大概率延迟最低」排：
    1. h264_nvenc   NVIDIA 原生，参数控制最细（我们现在用的档）
    2. h264_amf     AMD 原生
    3. h264_qsv     Intel 核显原生
    4. h264_mf      微软 Media Foundation，能自动派给本机硬件，
                    没有硬件就走软件兜底。参数控制没原生细，
                    延迟和码控会差一点，所以排最后。
    5. h264_mf (软件)  连长个"强制硬件"都不同意时的最后一档。

为什么不用 libx264 兜底：
    它是 GPL。随包分发要开源整个程序，商业化直接死。

结果会缓存到 encoder.json，第二次启动不用再探（省 1~3 秒）。
换 ffmpeg 或删掉这个文件就会重新探。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(HERE, "encoder.json")
CREATE_NO_WINDOW = 0x08000000

# 探测逻辑改了就把这个数字 +1，旧缓存自动失效。
PROBE_VERSION = 3


# ============================================================
#  各家编码器的参数
#
#  注意参数名互相不通用：nvenc 的 -preset p4、amf 的 -usage、qsv 的
#  -async_depth 各是各的。写死一家就会在另一家上直接启动失败。
# ============================================================

def _nvenc_args(fps, bitrate, keyint):
    return [
        "-c:v", "h264_nvenc",
        "-preset", "p4",        # p1 太快画质最差，p4 对 1080p 依然实时
        # ll -> ull：2026-11-18 01:56 实测（latency/pipeline_probe.py），
        # 在「ddagrab 出帧 -> Python 收到」这段上 p90 24.2 -> 20.5ms、最大 41.6 -> 36.2ms。
        # ull 不管画质只压延迟，画质损失在 1080p 串流上察觉不到。
        "-tune", "ull",
        # 这两个是关键：-delay 默认 INT_MAX（攒帧），
        # -zerolatency 默认 false，-tune ll 不会自动打开它们。
        "-zerolatency", "1",
        "-delay", "0",
        # cbr_ld_hq = "Constant bitrate, low delay, high quality"，
        # NVIDIA 给游戏串流专门做的低延迟 CBR 模式。普通 cbr 的码控
        # 会先攒几帧再平滑分配，cbr_ld_hq 是逐帧即时出的。
        # （ffmpeg -h encoder=h264_nvenc 里能看到这个值）
        "-rc", "cbr_ld_hq",
        "-b:v", bitrate,
        "-maxrate", bitrate,
        # bufsize 是 CBR 的码控窗口。给大了等于允许编码器攒帧，延迟起飞。
        # Sunshine 的算法：bitrate / framerate，给 1M 正好是 1.5 帧。
        "-bufsize", "1M",
        "-rc-lookahead", "0",
        # 并发 surface 数。默认 0=auto（驱动自己定，往往给 4~8 个），
        # 每个 surface 都是一帧的流水线深度。设 1 逼驱动单帧进出，
        # 同一次实测里延迟尾部也跟着降了（p90 24.2 -> 20.5ms）。
        "-surfaces", "1",
        "-g", str(keyint),
        "-keyint_min", str(keyint),
        "-bf", "0",
    ]


def _amf_args(fps, bitrate, keyint):
    return [
        "-c:v", "h264_amf",
        "-usage", "ultralowlatency",
        "-quality", "speed",
        "-latency", "1",
        "-rc", "cbr",
        "-b:v", bitrate,
        "-maxrate", bitrate,
        "-bufsize", "1M",
        "-g", str(keyint),
        "-keyint_min", str(keyint),
        "-bf", "0",
    ]


def _qsv_args(fps, bitrate, keyint):
    return [
        "-c:v", "h264_qsv",
        "-preset", "veryfast",
        "-look_ahead", "0",
        "-async_depth", "1",
        "-b:v", bitrate,
        "-maxrate", bitrate,
        "-bufsize", "1M",
        "-g", str(keyint),
        "-keyint_min", str(keyint),
        "-bf", "0",
    ]


def _mf_args(fps, bitrate, keyint, hw=True, capture=False):
    # Media Foundation 的参数比原生编码器少得多，它能调的只有这些。
    args = ["-c:v", "h264_mf"]
    if hw:
        args += ["-hw_encoding", "1"]
    args += [
        "-rate_control", "cbr",
        "-b:v", bitrate,
        "-g", str(keyint),
    ]
    if capture:
        # 抓屏那一路喂进来的是 D3D11 硬件帧，而 h264_mf 只吃软件 nv12。
        # ffmpeg 自己会尝试插自动转换，但在我们裁剪过的构建里那一步会失败
        # （auto_scale 不支持 d3d11 → nv12）。这里显式写死下载 + 转格式。
        # 只在真实抓屏时加：探测用的是 lavfi color（软件帧），
        # 对软件帧跑 hwdownload 会直接报错。
        args += ["-vf", "hwdownload,format=bgra,format=nv12"]
    return args


CANDIDATES = [
    # (内部代号, 给用户看的名字, 参数构造函数)
    ("nvenc", "NVIDIA 显卡硬编（NVENC）", _nvenc_args),
    ("amf", "AMD 显卡硬编（AMF）", _amf_args),
    ("qsv", "Intel 核显硬编（QSV）", _qsv_args),
    ("mf-hw", "Windows 通用硬编（Media Foundation）",
     lambda f, b, k: _mf_args(f, b, k, hw=True)),
    ("mf-sw", "Windows 通用编码（软件兜底）",
     lambda f, b, k: _mf_args(f, b, k, hw=False)),
]

_BY_CODE = {c[0]: c for c in CANDIDATES}


class Encoder:
    def __init__(self, code, label, args_fn):
        self.code = code
        self.label = label
        self._args_fn = args_fn

    def args(self, fps, bitrate, keyint, capture=False):
        try:
            return self._args_fn(fps, bitrate, keyint, capture=capture)
        except TypeError:
            # nvenc / amf / qsv 三家不需要这个开关
            return self._args_fn(fps, bitrate, keyint)

    def __str__(self):
        return "%s（%s）" % (self.label, self.code)


# ============================================================
#  探测
# ============================================================

def _fingerprint(ffmpeg):
    """ffmpeg 的身份：路径 + 大小 + 探测逻辑版本。任一变了缓存就失效。"""
    try:
        st = os.stat(ffmpeg)
        return "%s|%d|v%d" % (os.path.abspath(ffmpeg), st.st_size, PROBE_VERSION)
    except OSError:
        return "%s|v%d" % (os.path.abspath(ffmpeg), PROBE_VERSION)


def _probe(ffmpeg, args_fn, timeout=20):
    """拿真数据跑两帧，看编码器到底出不出得来。

    用的是真实要用的参数（码率、关键帧间隔都带上），这样参数不兼容
    也能在探测阶段暴露，而不是等画面起来了才发现。
    """
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=1280x720:d=0.2:r=30",
        "-frames:v", "2",
    ] + args_fn(30, "8M", 60) + [
        # 实际启动时会带这个，探测也带上，免得探通了启动却失败。
        "-profile:v", "high",
        "-f", "null", "-",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=CREATE_NO_WINDOW)
    except Exception:
        return False
    if r.returncode != 0:
        return False
    err = (r.stderr or b"").decode("utf-8", "replace")
    # 有些编码器"成功"退出但实际退回了软件实现，会在 stderr 里留一句 warning。
    # 这里不拦——只要它能编码就算可用，日志里能看到用过哪个。
    if "not supported" in err.lower() and "fallback" in err.lower():
        return False
    return True


def detect(ffmpeg, force=None, log=print, use_cache=True):
    """返回第一个能用的 Encoder。全都不行抛 RuntimeError。

    force: 强制用某个代号（nvenc / amf / qsv / mf-hw / mf-sw），跳过探测。
    """
    if force:
        cand = _BY_CODE.get(force)
        if not cand:
            raise RuntimeError("未知编码器代号 %r，可选：%s"
                               % (force, ", ".join(_BY_CODE)))
        log("[enc] 强制使用 %s" % cand[0])
        return Encoder(*cand)

    fp = _fingerprint(ffmpeg)

    if use_cache and os.path.isfile(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if saved.get("ffmpeg") == fp and saved.get("code") in _BY_CODE:
                cand = _BY_CODE[saved["code"]]
                log("[enc] 用缓存的探测结果：%s" % cand[1])
                return Encoder(*cand)
        except Exception:
            pass  # 缓存坏了就重探，不该让启动失败

    log("[enc] 探测硬件编码器（第一次会慢几秒，之后走缓存）…")
    for code, label, args_fn in CANDIDATES:
        if _probe(ffmpeg, args_fn):
            log("[enc] 选 %s" % label)
            _save_cache(fp, code)
            return Encoder(code, label, args_fn)
        log("[enc]   %s 不可用，试下一个" % label)

    raise RuntimeError(
        "这台机器上找不到能用的 H.264 编码器。\n"
        "检查：显卡驱动装了吗？ffmpeg 是不是换过了？\n"
        "可以手动指定：--encoder nvenc|amf|qsv|mf-hw|mf-sw")


def _save_cache(fingerprint, code):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({"ffmpeg": fingerprint, "code": code}, f,
                      ensure_ascii=False, indent=2)
    except Exception:
        pass  # 写不了缓存不影响使用，只是下次要重探


def list_all(ffmpeg, log=print):
    """把每个候选都测一遍，用来做诊断（不选，只报告）。"""
    fp = _fingerprint(ffmpeg)
    rows = []
    for code, label, args_fn in CANDIDATES:
        ok = _probe(ffmpeg, args_fn)
        rows.append((code, label, ok))
        log("  %-8s %-40s %s" % (code, label, "可用" if ok else "不可用"))
    return rows


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        print("用法：python encoder.py <ffmpeg路径> [--list]")
        raise SystemExit(1)
    ff = sys.argv[1]
    if "--list" in sys.argv:
        print("逐个探测：")
        list_all(ff)
    else:
        enc = detect(ff)
        print("结果：%s" % enc)
        print("参数：%s" % " ".join(enc.args(100, "40M", 120)))
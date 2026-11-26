#!/usr/bin/env python3
"""
PenPad H.264 服务端 —— 突破 JPEG 天花板

链路：
    ddagrab(DXGI) --d3d11纹理--> h264_nvenc --Annex-B--> 本进程 --TCP--> 平板 MediaCodec

平板端协议（大端序）：
    StreamHeader 16B: b"PENP" | ver u16 | w u16 | h u16 | fps u16 | codec u8 | rsv 3B
    FrameHeader  16B: len u32 | pts_ns u64 | flags u8(bit0=key) | rsv 3B
    Input 25B: type u8 | x f32 | y f32 | pressure f32 | tiltX f32 | tiltY f32 | buttons u32
"""
import collections
import os
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import displays

# ---------- 配置 ----------
PORT = 8767
# 帧率必须 ≤ 平板解码能力，否则 MediaCodec 输入队列积压，延迟越跑越大。
# 平板实测硬解 c2.qti.avc.decoder 上限约 112fps。
# 100fps 卡在上限下面：能吃到 120Hz 屏的大部分刷新，又不积压。
# （120 会每秒多出 8 帧，只能靠丢帧压回去；60 太保守，白瞎了这块屏。）
FPS = 100
# 实测 adb reverse 的 TCP 通道只有 29.6 MB/s（237 Mbps），
# 1080p60 桌面内容 40Mbps 已经能把文字和 UI 看清，只占通道 17%。
BITRATE = "40M"
# 关键帧间隔 = 2 秒。原来 60 帧在 120fps 下是每 0.5 秒一个 IDR，
# 一帧 200~340KB 比整个码控窗口还大，码控每次都欠账 → 周期性糊一下。
# Sunshine 的做法几乎是「不发 IDR」，只在需要时按需请求；但我们没法在运行时
# 让 ffmpeg 现插一个 IDR，只能靠固定间隔。2 秒是折中：
# 码控冲击小，客户端连上最多等 2 秒就能从 IDR 起步。
KEYINT = 120
# 抓屏队列里最多允许积压几帧。
#
# 这是**延迟**，不是缓存：30 帧 @100fps = 300ms。实测平板比电脑慢 0.45 秒，
# 大头就在这个队列里——编码器出帧比「发送+解码」能吃下的快几个百分点，
# 一晚下来队列会慢慢涨到几十帧，而且每涨满一次就清空重同步（画面冻 1 秒）。
#
# 现在改成硬反压：队列超过 BACKLOG_MAX，读取线程就停一下，让 ffmpeg 堵在
# 管道上。ddagrab 拿不到消费者就会丢旧帧、只留最新画面——画面是跳了一下，
# 但时钟跟得上手，这正是我们要的。
#
# 2026-11-19：3 → 0。发送端现在按 pts 卡节奏（见 SEND_LAG_MAX_MS 那段），
# 编码端只要比 100fps 快一点点，多出来的帧就只能停在本地队列里等——3 帧
# = 40ms 的常驻延迟（实测 停留 40~47ms）。队列留一帧当缓冲就够了：
# 再慢就直接把管道堵死，让 ddagrab 去丢抓屏帧，而不是在这儿排成队。
BACKLOG_MAX = 0
# ---- 发送端节奏控制（2026-11-19）----
# 本地队列管得住「抓屏→编码」，管不住「编码→平板」：出站方向是
# adb reverse + 手机 socket，两头都是内核缓冲，**没有反压**。
# 编码端一突发（实测桌面剧变时 ddagrab 吐过 322fps，而 ddagrab 的
# framerate 参数并不封顶），多出来的帧就全塞进那段缓冲里，只进不出。
# 结果就是本地 队列 0 帧、平板却落后 2.8 秒，非重启 App 不下来。
#
# 所以发出去的节奏必须由发送端自己卡：按 pts 的时间线均匀发，
# 比时间线快就等。这样「编码端太能出帧」会被管道反压成 ddagrab 丢帧，
# 而不是变成下游的积压。
#
# 万一下游还是堆起来了（手机卡一下、App 被切后台），靠回执兜：
# 连续几次端到端都超过 SEND_LAG_MAX_MS，就丢非关键帧等下一个 IDR。
SEND_LAG_MAX_MS = 600.0
SEND_LAG_STRIKES = 3
# ---- 抓屏自动恢复 ----
# 有客户端在看的时候，超过这么久没新帧就当抓屏死了。
# 在 Windows 里「重新排列显示器」会让 DXGI 的 Output Duplication 失效
# （Access Lost），ffmpeg 的 ddagrab 接不住——最常见的结果是整个 ffmpeg
# 直接退出，而 TCP 连接还好好的，平板就冻在最后一帧上，看着像程序卡死。
STALL_SECONDS = 4.0
# 静止桌面本来就不吐新帧（ddagrab 只在新画面时给帧）。以前超过 STALL_SECONDS
# 就重抓，结果用户盯着不动的桌面看几秒，客户端就被踢下来重连。
# 真正的「卡死」交给 STALL_HARD_SECONDS 和「有输入却没画面」两条线兜。
STALL_HARD_SECONDS = 30.0
# 两次重抓之间至少隔这么久，别在屏被禁用/锁屏时疯狂重启。
RESTART_MIN_GAP = 3.0
# 流尺寸。现在跟着「抓的那块屏」走，main() 里会被真实分辨率覆盖：
# 单屏是主屏分辨率，副屏是虚拟屏分辨率（比如 2560x1600）。
STREAM_WIDTH = 1920
STREAM_HEIGHT = 1080

# 抓哪块屏。None = 主屏（原来的行为，不变）。
#
#   None           主屏
#   "auto"         有虚拟屏就抓虚拟屏，没有就主屏
#   "virtual"      必须是虚拟屏，没有就报错退出
#   "2"            显示器列表里的第 2 块（0 开始，见 python displays.py）
#   "\\.\DISPLAY2" 设备名
#   "virtual-display"  按型号/适配器名做子串匹配
#
# 命令行 --display 会覆盖它。
TARGET_DISPLAY = None

# 副屏模式下要不要把笔坐标映射到「被抓的那块屏」。
# 关掉就等于笔满桌面跑（跨屏乱画），只在调试时有用。
PEN_MAP_TO_TARGET = True

# ffmpeg 的选型：优先用我们自己裁过的 LGPL 静态版。
#
#   vendor/ffmpeg-slim/ffmpeg.exe   自编译，只留 ddagrab + h264 硬编，约 9MB
#   vendor/ffmpeg-lgpl/ffmpeg.exe   BtbN 的全量 LGPL 共享版，152MB（开发机对照用）
#   vendor/imageio_ffmpeg/...       GPL 版，只在源码运行且前两个都缺时才用
#
# 为什么裁：BtbN 的 avcodec 88MB 里 99% 的编解码器我们一辈子用不到，
# 而 LGPL 允许我们只留用到的部分——只要按 LGPL 附带许可证和源码获取方式
# （见 vendor/ffmpeg-slim/LICENSE.txt 和 BUILD.txt）。
#
# 发货包里只放 slim 那份。GPL 版那条路在打包版（frozen）里被掐掉了：
# 哪天 slim 丢了，程序宁可报错，也不许静默退到 GPL 二进制——
# 那会变成"卖的是违反 GPL 的货"，这条坑记在 NEXT.md 里。
_FFMPEG_SLIM = os.path.join(HERE, "vendor", "ffmpeg-slim", "ffmpeg.exe")
_FFMPEG_LGPL = os.path.join(HERE, "vendor", "ffmpeg-lgpl", "ffmpeg.exe")
_FFMPEG_GPL = os.path.join(
    HERE, "vendor", "imageio_ffmpeg", "binaries",
    "ffmpeg-win-x86_64-v9.0.2.exe",
)
# 源码运行时优先 slim：低延迟参数里的 -rc cbr_ld_hq 是 NVENC SDK 12.2+
# 才有的模式，BtbN 全量版虽然新，但没编进这个 rc 枚举，会在探测阶段就
# 报 "Unable to parse rc option value cbr_ld_hq"。以前这里优先 lgpl，
# 结果开发机上源码启动全军覆没；发货包只有 slim，所以这个坑只在源码跑时现。
FFMPEG = (_FFMPEG_SLIM if os.path.isfile(_FFMPEG_SLIM) else
          _FFMPEG_LGPL if os.path.isfile(_FFMPEG_LGPL) else _FFMPEG_GPL)
CREATE_NO_WINDOW = 0x08000000

# 命令行 --encoder nvenc|amf|qsv|mf-hw|mf-sw 可以强制指定，跳过探测。
FORCE_ENCODER = None


# ============================================================
#  配对码（口令认证）
#
#  USB 直连是物理连接，不过同一台机器，所以免认证——用户插上线就能用。
#  WiFi 模式则可能坐在一个咖啡厅的同一个 SSID 里，谁都能连上来看到屏幕、
#  往你电脑里注入笔事件，所以必须验一次码。
#
#  规则：连接的对端如果在「本机 RNDIS 网卡的网段」里 → 免认证；
#        否则 → 要求配对码。
# ============================================================

TOKEN_FILE = os.path.join(HERE, "token.txt")
# 去掉容易看错的 I O 0 1，方便用户照着屏幕输
_TOKEN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def load_token():
    """读配对码，没有就生成一个。格式 XXXX-XXXX。"""
    try:
        if os.path.isfile(TOKEN_FILE):
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                saved = f.read().strip()
            if len(saved) >= 8:
                return saved
    except Exception:
        pass
    raw = "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(8))
    token = raw[:4] + "-" + raw[4:]
    try:
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(token)
    except Exception:
        pass
    return token


def rndis_subnets():
    """本机 RNDIS 网卡的 /24 前缀集合，例如 {"10.37.47."}。

    查不到就返回空集合——调用方会降级成「全部信任」，宁可可用也别把
    正常用户挡在门外。
    """
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Get-NetAdapter | Where-Object {"
        "  $_.InterfaceDescription -match 'Remote NDIS' -and $_.Status -eq 'Up'"
        "} | Get-NetIPAddress -AddressFamily IPv4 | "
        "Select-Object -ExpandProperty IPAddress"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=12,
            creationflags=CREATE_NO_WINDOW)
    except Exception:
        return set()
    out = set()
    for line in (r.stdout or "").splitlines():
        ip = line.strip()
        parts = ip.split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts):
            out.add(".".join(parts[:3]) + ".")
    return out


def _read_line(conn, limit=256):
    """从 socket 读一行（到 \\n 为止）。超时/断开返回 None。"""
    buf = b""
    while b"\n" not in buf:
        if len(buf) >= limit:
            return None
        chunk = conn.recv(64)
        if not chunk:
            return None
        buf += chunk
    return buf.split(b"\n", 1)[0].decode("ascii", "replace").strip()

# ---------- 笔注入 ----------
# 只从 pen_injector 借 PenInjector，不要再 import server：
# server.py 是老的 MJPEG 网页版，头上挂着 mss / PIL / websockets / numpy，
# 一句 from server import 就会把 38MB 图像依赖全拖进 exe（78MB 的病根）。
from pen_injector import PenInjector  # noqa: E402
import psm_bridge  # noqa: E402
import discovery  # noqa: E402
import encoder  # noqa: E402
import tls_stream  # noqa: E402  （P3：传输加密）


# ============================================================
#  Annex-B 解析：把 ffmpeg 的裸 H.264 流切成 access unit
# ============================================================

def iter_nals(stream, chunk_size=65536):
    """从字节流里逐个吐出 NAL（含起始码）。

    用 bytearray + del 前缀，而不是 bytes 的 `buf = buf[n:]`。
    后者每切一个 NAL 就把整个剩余缓冲重新拷一遍，帧一多就是 O(n²)，
    CPU 会周期性地卡一下——这也是画面「一顿一顿」的一个来源。
    """
    buf = bytearray()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        buf.extend(chunk)
        while True:
            i = buf.find(b"\x00\x00\x00\x01")
            j = buf.find(b"\x00\x00\x01")
            if i == -1 and j == -1:
                break
            if i != -1 and (j == -1 or i <= j):
                start, sc_len = i, 4
            else:
                start, sc_len = j, 3
            body = start + sc_len
            k4 = buf.find(b"\x00\x00\x00\x01", body)
            k3 = buf.find(b"\x00\x00\x01", body)
            if k4 != -1 and (k3 == -1 or k4 <= k3):
                nxt = k4
            elif k3 != -1:
                nxt = k3
            else:
                nxt = -1
            if nxt == -1:
                # 关键：这里绝对不能 yield。
                # 一帧 NAL 可能几十到几百 KB（关键帧实测 200~340 KB），
                # 会跨好几个 64 KB 的 chunk。读第一个 chunk 时当然找不到
                # 下一个起始码，提前 yield 就等于把一整帧砍成几段发出去——
                # 解码端 Y 还大致能出，色度数据全废，画面下半截就是纯绿。
                # 正确做法：丢掉已经确认无用的前缀，保留剩余数据等下一个 chunk。
                if start > 0:
                    del buf[:start]
                break
            yield bytes(buf[start:nxt])
            del buf[:nxt]
    if buf:
        yield bytes(buf)


def _sc_len(data):
    """返回开头起始码的长度（4、3 或 0）。"""
    if data.startswith(b"\x00\x00\x00\x01"):
        return 4
    if data.startswith(b"\x00\x00\x01"):
        return 3
    return 0


def _wrap_au(cur, key, sps, pps):
    """给关键帧补上 SPS/PPS。

    注意：不能按固定字节数切 AUD。ffmpeg -aud 1 生成的是
    `00 00 00 01 09 F0`（6 字节：起始码 + NAL header + primary_pic_type），
    早先按 data[:5] 切会把 0xF0 粘到 PPS 后面，PPS payload 被污染，
    解码端色度参数就错了 —— 表现就是画面正常一半、下半截纯绿。
    """
    data = b"".join(cur)
    if not (key and sps and pps):
        return data

    sc = _sc_len(data)
    insert_at = 0
    if sc and len(data) > sc and (data[sc] & 0x1F) == 9:  # 以 AUD 开头
        # 找到 AUD 这个 NAL 的真正结束位置（下一个起始码）
        nxt = -1
        i = sc + 1
        while i < len(data):
            if data[i] == 0 and data[i:i + 4] == b"\x00\x00\x00\x01":
                nxt = i
                break
            if data[i] == 0 and data[i:i + 3] == b"\x00\x00\x01":
                nxt = i
                break
            i += 1
        insert_at = nxt if nxt != -1 else len(data)
    elif sc:
        insert_at = sc

    return data[:insert_at] + sps + pps + data[insert_at:]


def iter_aus(stream):
    """按 AUD 切分 access unit，并单独暴露 SPS/PPS。"""
    cur = []
    key = False
    sps = None
    pps = None

    for nal in iter_nals(stream):
        if len(nal) <= 4:
            continue
        off = 4 if nal.startswith(b"\x00\x00\x00\x01") else 3
        if len(nal) <= off:
            continue
        nal_type = nal[off] & 0x1F

        if nal_type == 7:             # SPS
            sps = nal
            continue
        if nal_type == 8:             # PPS
            pps = nal
            continue

        if nal_type == 9:             # AUD：新的一帧
            if cur:
                yield _wrap_au(cur, key, sps, pps), key, sps, pps
                cur = []
                key = False

        cur.append(nal)
        if nal_type == 5:
            key = True

    if cur:
        yield _wrap_au(cur, key, sps, pps), key, sps, pps


# ============================================================
#  ffmpeg 抓屏 + 硬编
# ============================================================

class Capture:
    def __init__(self, resolver, on_monitor=None):
        # resolver() -> (显示器 dict, ddagrab output_idx)。
        # 每次（重）启动都重新问一遍：重新排列显示器之后，DXGI 输出序号、
        # 桌面坐标都可能变，那块虚拟屏还可能被临时摘掉——第一次算出来的
        # 值不能一直用。
        self.resolver = resolver
        self.on_monitor = on_monitor        # 把新矩形同步给笔注入
        self.proc = None
        self.frame_q = []
        self.cond = threading.Condition()
        self.sps = None
        self.pps = None
        self.frames = 0
        self.bytes = 0
        self.last_stat = time.time()
        self.fps_val = 0.0
        self.kbps = 0.0
        # 积压太多时，整段重置到下一个关键帧（而不是逐帧丢）
        self.resync = False
        # 有几个客户端在看。没人看的时候帧直接扔，不然队列会一直涨。
        # 用计数而不是布尔：重连时新连接可能比旧连接的收尾更早到，
        # 布尔会被旧连接最后那一下 "detach" 抹掉。
        self._clients = 0
        # ---- 抓屏自动恢复 ----
        self.mon = None
        self.output_idx = 0
        self.w = STREAM_WIDTH
        self.h = STREAM_HEIGHT
        # 每重抓一次 +1。服务端看到它就断开客户端让平板重连：
        # 只有新连接才会拿到新的 WxH 和新的 SPS/PPS，MediaCodec 得按新的配。
        self.epoch = 0
        self.last_frame_ts = 0.0
        # ffmpeg 的 stderr 最后几行。以前这里是 DEVNULL——抓屏死了，
        # 日志里一个字都没有，只能靠猜。
        self.stderr_tail = collections.deque(maxlen=40)
        # 最近一个关键帧（IDR）本身。新客户端接入时直接把它塞进队列，
        # 就不用干等下一个 IDR（KEYINT=120、100fps → 最长 1.2 秒黑屏）。
        self.last_key_au = None
        self.last_key_gen = -1
        self.last_key_ts = 0.0
        self._gen = 0
        self.restarts = 0
        self._last_restart = 0.0
        self._restart_hist = collections.deque(maxlen=16)
        self._rec_lock = threading.Lock()
        self._stopping = False
        # 无客户端时抓屏进程退出的报警只打一次，重抓成功后复位。
        self._idle_dead_reported = False

    @property
    def has_client(self):
        return self._clients > 0

    @has_client.setter
    def has_client(self, value):
        self._clients = 1 if value else 0

    def start(self):
        self._spawn()
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _spawn(self):
        """（重新）起一个 ffmpeg。每次都会重新解析抓哪块屏、用哪个 output_idx。"""
        global STREAM_WIDTH, STREAM_HEIGHT

        mon, idx = self.resolver()
        restart = self.mon is not None
        if restart and (self.w, self.h) != (mon["w"], mon["h"]):
            print("[capture] 分辨率变了 %dx%d → %dx%d"
                  % (self.w, self.h, mon["w"], mon["h"]), flush=True)
        self.mon = mon
        self.output_idx = int(idx)
        self.w, self.h = mon["w"], mon["h"]
        STREAM_WIDTH, STREAM_HEIGHT = self.w, self.h
        if self.on_monitor is not None:
            try:
                self.on_monitor(mon)
            except Exception as e:
                print("[capture] 同步笔映射失败：%s" % e, flush=True)

        # 不带 video_size：抓整块屏的原始分辨率。
        # 驱动默认 CAPTURE 几何是 1920x1088，只有 1080p 不会触发 stride 残留 bug；
        # 副屏（2560x1600）走的是同一个路径，没有这个问题。
        src = "ddagrab=output_idx=%d:framerate=%d" % (self.output_idx, FPS)

        # 编码器不再写死 NVENC：A 卡、Intel 核显的机器上原来一启动就废。
        # 探测顺序 nvenc → amf → qsv → mf-hw → mf-sw，第一个能跑的胜出。
        self.encoder = encoder.detect(FFMPEG, force=FORCE_ENCODER)
        print("[enc] 编码器：%s" % self.encoder, flush=True)

        cmd = [
            FFMPEG, "-hide_banner", "-loglevel", "error",
            # 低延迟：输入不缓冲 + 全局 low_delay。
            "-fflags", "nobuffer",
            "-flags", "+low_delay",
            "-f", "lavfi", "-i", src,
        ] + self.encoder.args(FPS, BITRATE, KEYINT) + [
            "-aud", "1",              # 每帧前插 AUD，用来可靠切分帧边界
            # 显式声明色彩：不写的话 SPS 里的 VUI 可能带奇怪的默认值，
            # 解码端按错的标准解释色度平面就会整屏发绿。
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-color_range", "tv",
            "-profile:v", "high",
            # 输出不经缓冲：AVIO 默认在内存里攒 32KB 再 write。静止画面每帧只有
            # 2KB，要攒十几帧才吐一次——那时你一动，先看见的是一串旧帧。
            # direct 让每个包直接落到管道，flush 保证不留库缓冲。
            # 注意：这段在 sent_at 之前，[lat] 那个端到端指标量不到它。
            "-flush_packets", "1",
            "-avioflags", "direct",
            "-f", "h264", "-",
        ]
        print("[capture] ddagrab output_idx=%d，抓 %s %dx%d"
              % (self.output_idx, mon["device"], self.w, self.h), flush=True)
        print("[ffmpeg] " + " ".join(cmd), flush=True)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        with self.cond:
            # 新的 ffmpeg 是全新的码流，积压和参数集都得作废
            self.frame_q.clear()
            self.resync = True
            self.sps = None
            self.pps = None
        self.proc = proc
        # 每次 spawn 一个新的代号：老 ffmpeg 的残留帧不能冒充新流的关键帧
        self._gen += 1
        if restart:
            # 新 ffmpeg 已经起来了，现在才踢客户端：重抓失败时不该白踢一次。
            self.epoch += 1
        self.stderr_tail.clear()
        self._idle_dead_reported = False
        self.last_frame_ts = time.time()
        threading.Thread(target=self._reader, args=(proc, self._gen),
                         daemon=True).start()
        threading.Thread(target=self._stderr_pump, args=(proc,),
                         daemon=True).start()

    def _reader(self, proc, gen):
        try:
            for au, key, sps, pps in iter_aus(proc.stdout):
                # 反压：队列里还有没发出去的帧，就先别读。
                # 不这么做的话，编码器一直出帧、发送端按带宽慢慢发，中间那几帧
                # 就变成「延迟」存在队列里。堵住管道后 ddagrab 会丢旧帧，
                # 恢复时拿到的是当下这一帧。
                while len(self.frame_q) > BACKLOG_MAX and self._clients > 0:
                    time.sleep(0.002)
                if sps and pps and self.sps is None:
                    self.sps, self.pps = sps, pps
                with self.cond:
                    # 没客户端：只留最后一帧，攒着没意义。
                    if not self.has_client:
                        self.frame_q.clear()
                    # 不按帧丢。原来 maxsize=3 时 pop(0) 丢的是队列里的 P 帧，
                    # 而 H.264 的 P 帧是「参考前一帧」的——丢一帧，后面整片花，
                    # 用户看到的就是「一顿 + 花一下」。
                    # 只有积压到 30 帧（≈半秒）才整体清空，并让发送端
                    # 跳过非关键帧，重新从 IDR 起步（画面会停一下，但不会花）。
                    elif len(self.frame_q) > 30:
                        self.frame_q.clear()
                        self.resync = True
                        print("[ffmpeg] backlog, resync to next keyframe", flush=True)
                    self.frame_q.append((au, key, time.time()))
                    self.cond.notify_all()
                    self.frames += 1
                    self.bytes += len(au)
                    self.last_frame_ts = time.time()
                    if key:
                        self.last_key_au = au
                        self.last_key_gen = gen
                        self.last_key_ts = self.last_frame_ts
        except Exception as e:
            if not self._stopping:
                print("[ffmpeg] reader stopped: %s" % e, flush=True)
        finally:
            with self.cond:
                self.cond.notify_all()
            try:
                proc.stdout.close()
            except Exception:
                pass

    def _stderr_pump(self, proc):
        """把 ffmpeg 的 stderr 收下来。

        原来接的是 DEVNULL：抓屏一死，原因连一个字都留不下来。
        现在 -loglevel error 只在实际出错时才有输出，所以直接转进日志，
        同时留最后 40 行，重抓时再打一次。
        """
        try:
            while True:
                raw = proc.stderr.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").rstrip()
                if not line:
                    continue
                self.stderr_tail.append(line)
                print("[ffmpeg!] " + line, flush=True)
        except Exception:
            pass
        finally:
            try:
                proc.stderr.close()
            except Exception:
                pass

    def _watchdog(self):
        """抓屏看门狗：ffmpeg 没了、或者不吐帧了，就重抓。

        为什么要它：「重新排列显示器」会让 DXGI 的 duplication 收到
        Access Lost，ddagrab 自己不会重建，ffmpeg 多半直接退出；
        而 TCP 服务还活着、笔也还通，用户只能看到画面冻住。
        """
        while not self._stopping:
            time.sleep(0.4)
            if self._stopping:
                return
            proc = self.proc
            dead = proc is not None and proc.poll() is not None
            # 没人看的时候不折腾：锁屏/断连时 DDA 可能本来就不吐帧，
            # 这时候反复重启只会刷屏。等客户端接入时再补救。
            if not self.has_client:
                # 但「抓屏进程已经退出」必须留一行证据（2026-11-20 加）：
                # 以前这里静默 continue，日志里只剩一路 0.0 fps，事后完全
                # 查不出是抓屏死了还是在等客户端——11-20 凌晨那次就是这样
                # 查了半天。只在状态变化时打一次，不会刷屏。
                if dead and not self._idle_dead_reported:
                    self._idle_dead_reported = True
                    print("[capture] 抓屏进程已退出（返回码 %s），当前没有客户端，"
                          "等下次接入时再重抓" % proc.returncode, flush=True)
                continue
            now = time.time()
            if dead:
                reason = "ffmpeg 退出了（返回码 %s）" % proc.returncode
            elif now - self.last_frame_ts > STALL_HARD_SECONDS:
                reason = "%.1f 秒没有新帧" % (now - self.last_frame_ts)
            else:
                # 静止桌面：ddagrab 不给新帧是正常的，别重启、别踢客户端。
                # 画面冻住但真有输入进来时，_dispatch 会直接调 _recover。
                continue
            # 间隔由 _recover 自己在锁里判断，这里不用重复
            self._recover(reason)

    def _recover(self, reason):
        """杀掉死掉的抓屏，重新解析显示器，再起一个。"""
        with self._rec_lock:
            # 别人（看门狗 / 新客户端接入）可能刚重抓过，别重复开
            if time.time() - self._last_restart < RESTART_MIN_GAP:
                return
            self._last_restart = time.time()
            self._recover_locked(reason)

    def _recover_locked(self, reason):
        self.restarts += 1
        self._restart_hist.append(time.time())
        print("[capture] 抓屏断了：%s → 重抓（第 %d 次）"
              % (reason, self.restarts), flush=True)
        for line in list(self.stderr_tail)[-6:]:
            print("[capture]   ffmpeg: " + line, flush=True)
        self._kill_proc()
        time.sleep(0.3)
        try:
            self._spawn()
            print("[capture] 重抓成功，等平板重连", flush=True)
        except Exception as e:
            print("[capture] 重抓失败：%s" % e, flush=True)
            print("[capture] 5 秒后再试", flush=True)
            self._last_restart = time.time() + 5.0
            self.last_frame_ts = time.time()
            return
        # 一分钟内重开太多次 = 那块屏大概真的没了（被禁用/锁屏），
        # 退到每 20 秒试一次，别把日志和 CPU 烧在这儿。
        recent = [t for t in self._restart_hist if time.time() - t < 60]
        if len(recent) >= 6:
            print("[capture] 一分钟内重开 %d 次，放慢到 20 秒一次"
                  % len(recent), flush=True)
            self._last_restart = time.time() + 20.0

    def _kill_proc(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _healthy(self):
        """现在这一刻画面是不是在流。"""
        now = time.time()
        return (self.proc is not None and self.proc.poll() is None
                and now - self.last_frame_ts < STALL_SECONDS)

    def get(self, timeout=1.0):
        deadline = time.time() + timeout
        with self.cond:
            while not self.frame_q:
                left = deadline - time.time()
                if left <= 0:
                    return None
                self.cond.wait(left)
            return self.frame_q.pop(0)

    def attach_client(self):
        """新客户端接入：清空积压，并要求从下一个关键帧重新起算。"""
        with self.cond:
            self._clients += 1
            self.frame_q.clear()
            fresh_key = (self.last_key_au is not None
                         and self.last_key_gen == self._gen
                         and time.time() - self.last_key_ts < 1.0)
            if fresh_key:
                # 手上有刚才那个 IDR：先发它，客户端立刻有画面，
                # 不用干等下一个关键帧（最多 1.2 秒黑屏）。
                self.frame_q.append((self.last_key_au, True, time.time()))
                self.resync = False
            else:
                self.resync = True
        healthy = self._healthy()
        # 接进来的时候画面就是死的（上一轮重排显示器留下的烂摊子）：
        # 立刻重抓，别让客户端一直等 SPS 等到超时、然后无限重连。
        #
        # 这里必须**同步**重抓，不能开个线程就返回（2026-11-20 修）：
        # 旧实现是异步的，_handle 于是紧接着把**上一次那条死流**的 SPS/PPS
        # 发给客户端，几秒后 _spawn 把 epoch 加一，发送循环看到 epoch 变了
        # 又会「主动断开让平板重连」——刚接上的那一轮必被踢，用户看到的是
        # 连上→黑屏→又断开。同步之后，spawn 已经把 self.sps 清空、epoch 也
        # 已经加过，_handle 接下来等的是**新流**的 SPS，epoch 也不会再变。
        if not healthy and not self._stopping:
            self._recover("客户端接入时画面已经是死的")

    def detach_client(self):
        with self.cond:
            if self._clients > 0:
                self._clients -= 1
            gone = self._clients == 0
        if gone:
            # 启动器靠这行数客户端。只在真的断开时打一次，避免刷屏。
            print("[tcp] client gone", flush=True)

    def stats(self):
        now = time.time()
        dt = now - self.last_stat
        if dt >= 2.0:
            self.fps_val = self.frames / dt
            self.kbps = (self.bytes / 1024.0) / dt
            self.frames = 0
            self.bytes = 0
            self.last_stat = now
        return self.fps_val, self.kbps

    def stop(self):
        self._stopping = True
        self._kill_proc()


# ============================================================
#  TCP 服务 + 输入注入
# ============================================================

class Server:
    def __init__(self, cap, injector, psm=None):
        self.cap = cap
        self.injector = injector
        self.psm = psm
        # 从 TCP 收到并真正走到 _dispatch 的事件数。
        # 和注入成功/失败数对比，就能看出事件丢在哪一环：
        #   平板发出 > recv_count   → 传输/发送端丢了
        #   recv_count > ok+fail    → 服务端处理时丢了（_dispatch 里被忽略）
        #   ok+fail 都正常但画面还错 → 注入 API 本身的问题
        self.recv_count = 0
        # ---- 端到端延迟（平板回执） ----
        # 帧头里的 pts 是「从 0 开始的合成计数器」，只为让平板那边的时间线
        # 平滑，不能拿来测延迟（它是常量步长，和真实时间无关）。
        # 所以延迟用另一条路量：服务端发每一帧时记下自己的墙钟时间，
        # 平板解完并交给 Surface 之后回一条「第 X 帧我显示了」（type 10，
        # buttons 里是那一帧的 pts 毫秒）。这条回执到达时再减掉当时的发送
        # 时刻，就是「同一台电脑的时钟量出来的」单向延迟 —— 不需要两台机器
        # 对表，误差只剩平板回执的那一次 TCP（USB 上约 0.5ms）。
        self.sent_at = {}                    # pts_ns -> 发送时刻 time_ns
        self.lat_samples = collections.deque(maxlen=300)
        # 这一帧在抓屏队列里排了多久（毫秒）= 编码端攒了多少延迟。
        # [lat] 那条端到端只量「发送之后」，这一段它看不见。
        self.q_dwell = 0.0
        self.lat_total = 0                   # 累计收到多少条回执
        self.lat_last = 0                    # 上一次打印时已统计的样本数
        # 积压哨兵：端到端连续偏高就是下游堆起来了，发送循环要重同步。
        self.lag_strikes = 0
        self.force_resync = False
        # 发送端为了卡节奏睡了多久（毫秒）。>0 说明编码端比平板能吃的快，
        # 正被限速——这是好事，说明限速在工作，不是病。
        self.pace_ms = 0.0
        self.token = load_token()
        # RNDIS 网段是「现在」的状态：服务先起、后插线是常态，所以不能
        # 只在启动时查一次（那时网卡还不存在），要在连接进来时按需刷新。
        self.trusted = rndis_subnets()
        self._trusted_ts = time.time()
        if self.trusted:
            print("[auth] USB 直连网段 %s，这些来源免配对码"
                  % ", ".join(sorted(self.trusted)), flush=True)
        else:
            print("[auth] 暂时没查到 RNDIS 网段（还没插线？连接时会再查）",
                  flush=True)
        # ---- P3：传输加密 ----
        self.tls_ctx = None
        self.tls_fp = None
        if os.environ.get("PENPAD_TLS", "1") not in ("0", "off", "false"):
            try:
                self.tls_ctx = tls_stream.server_context()
                self.tls_fp = tls_stream.describe_for_gui()
                print("[tls] 已启用。证书指纹（平板第一次连接会记住）：",
                      flush=True)
                print("[tls]   %s" % self.tls_fp, flush=True)
            except Exception as e:
                # 不能静默降级：没有加密就只让 USB 直连明文进来，
                # 并且把原因说清楚。
                print("[tls] 没法启用（%s）。WiFi 连接会被拒绝，只放行 USB 直连"
                      % e, flush=True)
        else:
            print("[tls] 被 PENPAD_TLS=0 关掉了（仅调试用）", flush=True)
        print("[auth] WiFi 连接用的配对码：%s" % self.token, flush=True)

    def _refresh_trusted(self):
        """按需刷新 RNDIS 网段（10 秒缓存）。

        启动时线还没插上、网卡还不存在，是常态。只查一次会把 USB 直连
        误判成「不明来源」——那正好是 P3 想收紧的那一刀，不能误伤。
        PowerShell 查网卡大约 1 秒，所以只能在「真的需要判断」时查，
        而且 10 秒内复用结果。
        """
        now = time.time()
        if self.trusted and now - self._trusted_ts < 10.0:
            return
        subs = rndis_subnets()
        self._trusted_ts = now
        if subs != self.trusted:
            self.trusted = subs
            if subs:
                print("[auth] USB 直连网段 %s" % ", ".join(sorted(subs)), flush=True)
            else:
                print("[auth] 没查到 RNDIS 网段（未插线？）", flush=True)

    def _is_trusted(self, peer):
        """USB 共享网络来的连接免认证——那是根物理线，不是网络。

        回环地址也算：adb reverse 把平板流量转发到 127.0.0.1，物理上
        走的还是那根 USB 线，只是 TCP 层面看不出来。

        P3 收紧了原来「查不到网段就全信任」的退路：查不到 = 不知道对方
        是不是那根线，就按网络处理（要配对码）。代价是极端情况下 USB
        用户被多问一次配对码；收益是 WiFi 上不会因为网卡探测失败就敞开。
        """
        if peer in ("127.0.0.1", "::1", "localhost"):
            return True
        self._refresh_trusted()
        if not self.trusted:
            return False
        return any(peer.startswith(p) for p in self.trusted)

    def _plaintext_allowed(self, peer):
        """只有物理 USB 直连才允许明文。

        这是迁移期的口子：老大那台平板还装着明文版 APK，插着线时它
        什么都不发就直接等电脑开口。放行它的同时，WiFi 上的明文一律拒绝。
        网段查不到时按「不是 USB」处理。
        """
        if peer in ("127.0.0.1", "::1", "localhost"):
            return True
        self._refresh_trusted()
        return bool(self.trusted) and any(peer.startswith(p) for p in self.trusted)

    def _authorize(self, conn, peer):
        if self._is_trusted(peer):
            return True
        print("[auth] %s 不在 USB 网段，要求配对码" % peer, flush=True)
        line = None
        try:
            conn.sendall(b"PENAUTH\n")
            conn.settimeout(15)
            line = _read_line(conn)
        except Exception:
            line = None
        finally:
            try:
                conn.settimeout(None)   # 必须恢复，否则读视频流会超时断开
            except Exception:
                pass
        if line and line == "PENAUTH " + self.token:
            print("[auth] %s 配对成功" % peer, flush=True)
            return True
        print("[auth] %s 配对失败，断开" % peer, flush=True)
        try:
            conn.sendall(b"PENFAIL\n")
        except Exception:
            pass
        return False

    def run(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", PORT))
        srv.listen(2)
        print("[tcp] listening on %d" % PORT, flush=True)
        while True:
            conn, addr = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            print("[tcp] 连接请求 %s" % (addr[0],), flush=True)
            threading.Thread(target=self._handle, args=(conn, addr),
                             daemon=True).start()

    def _gate_connection(self, conn, peer):
        """P3 的入口闸门：决定一条连接走加密、明文还是直接拒绝。

        返回包装后的 socket；拒绝时返回 None（连接已被关掉）。
        抽成单独方法的理由很实际：这段逻辑不碰推流、不碰注入，可以端着
        一个假 Server 在桌面上把四条分支各测一遍（见 test_tls_gate.py）。
        """
        # 只看第一个字节（MSG_PEEK，不消费）：
        #   0x16 = TLS ClientHello → 走 TLS
        #   其他 / 超时 = 旧版平板（它什么都不先发，等电脑开口）
        #     · 来自 USB 直连 → 放行明文（迁移期）
        #     · 其他来源     → 拒绝，回一行 "PENTLS" 让新版 App 提示升级
        first = b""
        try:
            # 2 秒：TLS 的 ClientHello 本该在 TCP 建连后立刻到（局域网几毫秒），
            # 但 Android 第一次建 SSLContext 要几百毫秒，冷启动时实测超过
            # 0.5 秒——那一下会被误判成「旧版明文」，加密连接直接掉回明文。
            # 旧版平板什么都不发，只能等满这个超时，所以也不能随手放大。
            conn.settimeout(2.0)
            first = conn.recv(1, socket.MSG_PEEK)
        except Exception:
            first = b""
        finally:
            try:
                conn.settimeout(None)
            except Exception:
                pass

        action = tls_stream.classify_connection(
            first, self._plaintext_allowed(peer))
        if action == "reject":
            print("[tls] 拒绝 %s 的明文连接（不是 USB 直连，必须加密）"
                  % (peer,), flush=True)
            try:
                conn.sendall(b"PENTLS\n")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            return

        if action == "tls":
            if self.tls_ctx is None:
                print("[tls] 收到 TLS 握手但没有可用证书，拒绝 %s"
                      % (peer,), flush=True)
                try:
                    conn.close()
                except Exception:
                    pass
                return
            try:
                conn.settimeout(10.0)
                conn = self.tls_ctx.wrap_socket(conn, server_side=True)
                print("[tls] 加密通道就绪 %s" % (peer,), flush=True)
            except Exception as e:
                print("[tls] 握手失败 %s：%s" % (peer, e), flush=True)
                try:
                    conn.close()
                except Exception:
                    pass
                return
            finally:
                try:
                    conn.settimeout(None)
                except Exception:
                    pass
        elif self.tls_ctx is not None:
            print("[tls] 迁移期：%s 是 USB 直连，本次走明文（建议升级平板 App）"
                  % (peer,), flush=True)

        return conn

    def _handle(self, conn, addr):
        conn = self._gate_connection(conn, addr[0])
        if conn is None:
            return

        # 先过认证，通过了才算一个真客户端。
        # 注意顺序：认证失败不 attach_client，否则计数和推流都会被污染。
        if not self._authorize(conn, addr[0]):
            try:
                conn.close()
            except Exception:
                pass
            return
        print("[tcp] client %s" % (addr,), flush=True)
        self.cap.attach_client()
        # 宽高必须取抓屏当下的值：重新排列显示器之后它可能已经变了，
        # 用模块里的旧全局值会让平板按错的分辨率去配 MediaCodec。
        header = struct.pack(
            ">4sHHHHB3x", b"PENP", 1, self.cap.w, self.cap.h, FPS, 0)
        try:
            conn.sendall(header)
            # SPS/PPS 单独发一次，客户端用来配 csd-0 / csd-1。
            # 只靠码流里的参数集，某些硬解器会解出色度错乱。
            # 15 秒：重排显示器之后客户端可能正好接在「重抓还没起来」的时候，
            # 那边要杀 ffmpeg、重新探测 output_idx，5 秒不够。
            deadline = time.time() + 15.0
            while self.cap.sps is None and time.time() < deadline:
                time.sleep(0.02)
            if not self.cap.sps or not self.cap.pps:
                print("[tcp] no SPS/PPS available", flush=True)
                self.cap.detach_client()
                conn.close()
                return
            conn.sendall(struct.pack(">I", len(self.cap.sps)) + self.cap.sps)
            conn.sendall(struct.pack(">I", len(self.cap.pps)) + self.cap.pps)
            print("[tcp] sent SPS/PPS (%d + %d bytes)"
                  % (len(self.cap.sps), len(self.cap.pps)), flush=True)
        except Exception:
            self.cap.detach_client()
            conn.close()
            return

        threading.Thread(target=self._input_loop, args=(conn,), daemon=True).start()
        self.sent_at.clear()     # 新会话 pts 从头来，旧的发送时刻全部作废

        # pts 用固定步长从 0 递增：单调、节奏稳定，且不依赖两台机器的时钟。
        # 平板端拿它当「这一帧该在什么时刻显示」的时间线，用来吸收网络到达抖动。
        step_ns = int(1e9 / FPS)
        pts_ns = 0
        started = False
        # 节奏控制的零点：第一帧发出去的时刻。pts 是相对于它的时间线。
        t0 = None
        # 抓屏换了（重抓/换分辨率）就断开这个客户端，让平板拿新参数重连
        epoch = self.cap.epoch

        try:
            while True:
                item = self.cap.get(timeout=1.0)
                if self.cap.epoch != epoch:
                    print("[tcp] 抓屏来源换了，主动断开让平板重连", flush=True)
                    break
                if item is None:
                    continue
                au, key, enq = item
                self.q_dwell = max(0.0, (time.time() - enq) * 1000.0)
                # 回执哨兵说下游已经堆起来了：从下一个 IDR 重新起算。
                if self.force_resync:
                    self.force_resync = False
                    self.cap.resync = True
                    print("[tcp] 端到端持续偏高，丢到下一个关键帧", flush=True)
                # 积压后被要求重新同步：丢掉非关键帧，等下一个 IDR
                if self.cap.resync:
                    if not key:
                        continue
                    self.cap.resync = False
                    pts_ns = 0
                    t0 = None        # 时间线跟着这个 IDR 重新锚，别拿旧零点算
                    self.sent_at.clear()
                # 新连接必须从关键帧开始：没有参考帧的 P 帧一定花屏
                if not started:
                    if not key:
                        continue
                    started = True
                # ---- 节奏控制 ----
                # pts 就是「这一帧该在什么时候送到平板」。
                # 早于时间线就睡到点再发——多出来的帧留在 ffmpeg 的管道里，
                # 让它去堵 ddagrab（丢的是抓屏帧，不是码流里的 P 帧，不会花屏）。
                # 绝不能像以前那样一路 sendall 塞进 adb/手机 那段没有反压的缓冲，
                # 那里攒下来的每一帧都是纯粹的延迟。
                if t0 is None:
                    t0 = time.monotonic()
                ahead = (t0 + pts_ns / 1e9) - time.monotonic()
                if ahead > 0.0005:
                    if ahead > 0.5:
                        # 时间线被重置过 / 时钟跳了：重锚到当下，别睡出个黑洞
                        t0 = time.monotonic()
                    else:
                        time.sleep(ahead)
                        self.pace_ms += ahead * 1000.0
                elif ahead < -0.030:
                    # 比时间线慢了（编码端本来就慢于 FPS）：重锚，把这点落后
                    # 直接抹掉。不抹的话会攒成「追帧额度」，等编码端一突发就
                    # 连着几帧全速发出去——那正是我们要杜绝的下游积压。
                    t0 = time.monotonic() - pts_ns / 1e9
                flags = 1 if key else 0
                hdr = struct.pack(">IqB3x", len(au), pts_ns, flags)
                # 记下这一帧的发送时刻（延迟回执要靠它对账）。
                # 放在 sendall 之前：sendall 堵住的时间也算进延迟里，那是真延迟。
                #
                # 键用「毫秒」（pts_ns // 1e6），因为回执里只有整数毫秒：
                # pts 是 16.666ms 的步长，用纳秒当键的话 15316.666ms 会被回执
                # 截成 15316 —— 永远差 0.6ms 对不上，回执全被丢掉，
                # 于是「[lat] 数字停在 84 帧不动、消息却一直在收」。
                self.sent_at[pts_ns // 1_000_000] = time.time_ns()
                # 一次 sendall 而不是两次：少一次系统调用，少一个 flush 边界。
                conn.sendall(hdr + au)
                pts_ns += step_ns
        except Exception as e:
            print("[tcp] send stopped: %s" % e, flush=True)
        finally:
            self.cap.detach_client()
            try:
                conn.close()
            except Exception:
                pass

    def _input_loop(self, conn):
        buf = b""
        try:
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while len(buf) >= 25:
                    msg, buf = buf[:25], buf[25:]
                    self._dispatch(msg)
        except Exception:
            pass
        finally:
            print("[tcp] input loop ended", flush=True)

    def _trace_pen(self, kind, x, y, p):
        """把一整笔的轨迹记下来，用来定位「n 字」这种形状异常。

        每笔一行：时间 结束方式 点数 然后是一串 x,y,压力。
        画出来的线不对时，把这行拿去看有没有回勾、跳点、压力掉零。
        """
        tr = getattr(self, "_trace", None)
        if kind == "down":
            self._trace = [(x, y, p)]
        elif kind == "move":
            if tr is not None and len(tr) < 400:
                tr.append((x, y, p))
        elif kind in ("up", "cancel"):
            if tr is not None:
                tr.append((x, y, p))
                self._trace = None
                try:
                    line = "%s %s n=%d %s\n" % (
                        time.strftime("%H:%M:%S"), kind, len(tr),
                        " ".join("%.3f,%.3f,%.2f" % pt for pt in tr))
                    with open(os.path.join(HERE, "pen_trace.log"), "a",
                              encoding="utf-8") as f:
                        f.write(line)
                except Exception:
                    pass

    def _latency_report(self, pts_ms):
        """平板说「第 pts_ms 这一帧我交给屏幕了」，在这里算单向延迟。

        为什么用发送时刻对账而不是对表：两台机器的时间钟不一定同步，
        而对表本身就要一次往返。这里平板发回执、服务端收到时看自己钟，
        减掉自己记的发送时刻——全程只有一台机器的时钟，误差只剩平板
        回执那 25 字节走的一趟 USB（约 0.5ms）。
        """
        self.lat_total += 1
        # sent_at 是按毫秒记的（见发送循环），回执也是毫秒，直接对。
        sent = self.sent_at.get(pts_ms)
        if sent is None:
            # 回执来了、发送记录却没了。两种可能，必须分开：
            #   a) 这一帧晚了超过 5 秒，旧记录被清掉了 —— 真积压
            #   b) 刚重同步过，这是上一条时间线的回执 —— 不算，否则会
            #      「重同步 → 旧回执 → 又重同步」自己踢自己
            # 用「比现存最老的发送记录还老」来区分。
            if self.sent_at and pts_ms < min(self.sent_at):
                self._lag_strike(9999.0)
            return
        ms = (time.time_ns() - sent) / 1e6
        self.lat_samples.append(ms)
        self._lag_strike(ms)
        # 清掉比这一帧更老的发送记录：会话开久了也不会一直涨。
        # 窗口给到 5 秒 + 1024 条：100fps 下 1 秒窗口会把「晚了 0.6 秒」的
        # 回执提前清掉，等于对积压视而不见。
        if len(self.sent_at) > 1024:
            cut = pts_ms - 5000          # 只留最近 5 秒（键是毫秒）
            for k in [k for k in self.sent_at if k < cut]:
                del self.sent_at[k]

    def _lag_strike(self, ms):
        """积压哨兵：端到端连续偏高 → 下游缓冲堆起来了，让发送循环重同步。

        单次抖动（解码器重排、GC、系统抢一下 CPU）不冤枉人，
        所以要求连续 SEND_LAG_STRIKES 次都超阈值才动手。
        """
        if ms > SEND_LAG_MAX_MS:
            self.lag_strikes += 1
            if self.lag_strikes >= SEND_LAG_STRIKES:
                self.lag_strikes = 0
                self.force_resync = True
        else:
            self.lag_strikes = 0

    def take_pace_ms(self):
        """取走「发送端为了卡节奏睡了多久」，读完归零。

        这个数就是「编码端比平板能吃的快多少」的度量：
        ≈0 说明两边一样快；接近 2000 说明编码端被限速了一倍。
        """
        ms, self.pace_ms = self.pace_ms, 0.0
        return ms

    def _dispatch(self, msg):
        t = msg[0]
        x, y, p, tx, ty = struct.unpack(">fffff", msg[1:21])
        buttons = struct.unpack(">I", msg[21:25])[0]

        # type 10 是延迟回执，不是笔事件。必须在这里分流，不能计进 recv_count——
        # 那个数是拿给「笔事件有没有丢」对账的，混进回执会让 stats 显示「少注入 N」。
        if t == 10:
            self._latency_report(buttons)
            return

        # 手上有输入、画面却冻着 → DXGI duplication 卡住了（Access Lost 后
        # ddagrab 不会自愈）。静止桌面不会触发看门狗，所以在这里补一刀。
        if self.cap.has_client and time.time() - self.cap.last_frame_ts > 2.0:
            self.cap._recover("有输入但画面 %.1f 秒没动"
                              % (time.time() - self.cap.last_frame_ts))

        self.recv_count += 1
        kind = {1: "down", 2: "move", 3: "up", 4: "cancel"}.get(t)
        if not kind:
            return

        # 诊断：落下/抬起必须成对。丢一个 up，Windows 就以为笔还按着，
        # 下一笔会从上一笔的终点拉一条直线过去 —— 画面上那个「n」字
        # 基本就是欠了一个 up，或者 up 的坐标跳了。
        if kind != "move":
            n = getattr(self, "_seq", 0) + 1
            self._seq = n
            print("[%s] [pen] #%d %s (%.3f, %.3f) p=%.2f"
                  % (time.strftime("%H:%M:%S"), n, kind, x, y, p),
                  flush=True)

        self._trace_pen(kind, x, y, p)

        # Wintab 通道（CSP / SAI）：走本地 TCP，不碰输入桌面，
        # 所以权限受限时这条路依然通
        if self.psm is not None:
            try:
                self.psm.send(kind, x, y, pressure=p, buttons=buttons)
            except Exception:
                pass

        if self.injector is None:
            return
        try:
            self.injector.send(kind, x, y, pressure=p, tilt_x=int(tx),
                               tilt_y=int(ty), buttons=buttons)
        except Exception:
            pass


# ============================================================
def adb_path():
    """找 adb。PATH 里没有就试常见的安装位置。"""
    for name in ("adb", r"G:\adb\adb.exe", r"D:\android-build\sdk\platform-tools\adb.exe"):
        try:
            p = subprocess.run([name, "version"], capture_output=True,
                               timeout=8, creationflags=CREATE_NO_WINDOW)
            if p.returncode == 0:
                return name
        except Exception:
            continue
    return None


def setup_adb_reverse():
    """自动把平板的 127.0.0.1:PORT 转到 PC 的 PORT。

    这一步以前要手动敲，忘了就「平板一直连不上」。
    现在服务一起来就自己设好，拔插 USB 之后重启服务也能修复。
    """
    adb = adb_path()
    if not adb:
        print("[adb] 没找到 adb，跳过自动端口转发。手动跑：adb reverse tcp:%d tcp:%d"
              % (PORT, PORT), flush=True)
        return False
    try:
        r = subprocess.run(
            [adb, "reverse", "tcp:%d" % PORT, "tcp:%d" % PORT],
            capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW)
        if r.returncode == 0:
            print("[adb] 端口转发就绪 tcp:%d" % PORT, flush=True)
            return True
        err = (r.stderr or b"").decode("utf-8", "replace").strip()
        print("[adb] 端口转发失败：%s" % err, flush=True)
        print("[adb] 检查：USB 线插好了吗？平板上「USB 调试」开了吗？"
              "弹授权框的话要点允许。", flush=True)
    except Exception as e:
        print("[adb] 端口转发出错：%s" % e, flush=True)
    return False


def _arg(name, default=None):
    """读一个 --name value 形式的命令行长参数。"""
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


CFG_PATH = os.path.join(HERE, "penpad.ini")


def _load_ini(path=CFG_PATH):
    """读 penpad.ini，返回 {键: 值}。

    格式故意做得最笨：一行一个 `键 = 值`，# 号后面到行尾是注释。
    这么写是为了让人（我）在资源管理器里双击记事本就能改，不用懂代码。

    文件不存在就当空配置——老版本没有这个文件，照样能跑。
    读坏了也只打一行日志，不拦启动：配置字段的锅不该让整个服务起不来。
    """
    cfg = {}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if not line or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                cfg[k.strip().lower()] = v.strip()
    except FileNotFoundError:
        pass
    except Exception as e:
        print("[cfg] 读 %s 失败（忽略，用默认值）：%s" % (path, e), flush=True)
    return cfg


def _reread(mon):
    """改完分辨率/位置之后重新读一遍这块屏的矩形。

    set_mode / place_at 生效后，EnumDisplayMonitors 里的坐标和分辨率会变，
    笔映射必须用新的值，否则笔会偏到屏幕外。
    """
    for m in displays.list_monitors():
        if m["device"].lower() == mon["device"].lower():
            return m
    return mon


def resolve_output_index(mon, ffmpeg):
    """找到 mon 对应的 ddagrab output_idx。

    ddagrab 只认 DXGI 序号，而 Windows 那边是 "\.DISPLAYn"，没有官方映射。
    所以先真抓一帧量尺寸来对号（不同分辨率一测就分得开），对不上再按
    monitors 的顺序兜底——DXGI 顺序通常和 DISPLAYn 一致，但不保证。
    """
    try:
        rows = displays.map_outputs(ffmpeg)
    except Exception as e:
        print("[display] 探测 ddagrab 输出失败：%s" % e, flush=True)
        rows = []
    for idx, m in rows:
        if m and m["device"].lower() == mon["device"].lower():
            return idx
    for i, m in enumerate(displays.list_monitors()):
        if m["device"].lower() == mon["device"].lower():
            print("[display] 没对上号，按顺序兜底 output_idx=%d" % i, flush=True)
            return i
    return 0


def _idx_for_monitor(mon, ffmpeg, prev_idx=None):
    """mon 对应的 ddagrab 序号。

    先试上次用的那个：尺寸对得上就直接用，省掉 2~3 秒的全量探测。
    注意调用时不能有别的 ffmpeg 还占着 DDA（同一个输出不能复制两次）。
    """
    if prev_idx is not None:
        size = displays.probe_dda_output(ffmpeg, prev_idx)
        if size == (mon["w"], mon["h"]):
            return prev_idx
    return resolve_output_index(mon, ffmpeg)


def build_resolver(mon0, ffmpeg):
    """给 Capture 的「重新定位」函数：每次（重）抓屏都重新问一遍。

    在 Windows 里重新排列显示器之后：DXGI 的输出序号可能变、桌面坐标一定
    可能变、那块虚拟屏还可能被临时摘掉再回来。所以第一次解析出来的
    mon / output_idx 只能当起点，不能当答案。
    """
    state = {"device": mon0["device"] if mon0 else None, "idx": None}

    def _resolve():
        dev = state["device"]
        if dev:
            # 重排过程中屏会短暂消失，最多等 4 秒让它回来
            for _ in range(8):
                for m in displays.list_monitors():
                    if m["device"].lower() == dev.lower():
                        idx = _idx_for_monitor(m, ffmpeg, state["idx"])
                        state["idx"] = idx
                        return m, idx
                time.sleep(0.5)
            print("[display] %s 找不到了（被禁用/拔掉？），按 --display 重新选"
                  % dev, flush=True)
            state["device"] = None

        m = displays.resolve(TARGET_DISPLAY, log=lambda *a: print(*a, flush=True))
        idx = _idx_for_monitor(m, ffmpeg, None)
        state["device"] = m["device"]
        state["idx"] = idx
        return m, idx

    return _resolve


class _Tee(object):
    """把 stdout 同时写到控制台和日志文件。

    以前日志是启动脚本用 Tee-Object 接的：只要不用那个脚本起（计划任务、
    start_silent.vbs、我这边直接跑），日志就没了。现在由程序自己写
    penpad.log，启动方式再怎么变都有日志可查。
    """

    def __init__(self, *streams):
        self.streams = [s for s in streams if s is not None]

    def write(self, s):
        for st in self.streams:
            try:
                st.write(s)
            except Exception:
                pass
        return len(s)

    def flush(self):
        for st in self.streams:
            try:
                st.flush()
            except Exception:
                pass

    def isatty(self):
        return False


def _attach_log(path):
    """日志追加到 path，同时保留控制台输出。"""
    try:
        f = open(path, "a", encoding="utf-8", buffering=1)
    except Exception:
        return None
    try:
        f.write("\n===== %s 启动 =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        f.flush()
    except Exception:
        pass
    base = sys.stdout
    sys.stdout = _Tee(base, f) if base is not None else f
    return f


def main():
    global FORCE_ENCODER, TARGET_DISPLAY, PEN_MAP_TO_TARGET
    global FPS, BITRATE, KEYINT, STREAM_WIDTH, STREAM_HEIGHT

    if "--list-displays" in sys.argv:
        displays.report()
        return 0

    # 日志由程序自己写：不管谁把它拉起来的（计划任务 / vbs / 我），
    # 出问题都能翻 H:\编程区\tablet-pad\penpad.log
    _attach_log(os.path.join(HERE, "penpad.log"))

    v = _arg("--encoder")
    if v:
        FORCE_ENCODER = v
    v = _arg("--display")
    if v:
        TARGET_DISPLAY = v
    if "--no-pen-map" in sys.argv:
        PEN_MAP_TO_TARGET = False
    # 配置来源优先级：命令行 > penpad.ini > 代码里的默认值。
    # ini 的存在就是为了「改完重启就生效」：不用懂命令行、不用碰源码。
    cfg = _load_ini()

    v = _arg("--fps", cfg.get("fps"))
    if v:
        try:
            FPS = max(30, min(240, int(v)))
        except ValueError:
            print("[cfg] fps 要一个整数，忽略 %r" % v, flush=True)
    # 关键帧间隔跟着帧率走：FPS=100 时 120 帧 ≈ 1.2 秒，和原来一致。
    # 显式给了 --keyint 就用它；没给就先记着，等下面 set-mode 把 FPS
    # 修正完再算——不然按一个最终用不上的帧率算，间隔就歪了。
    _keyint_want = _arg("--keyint")
    v = _arg("--bitrate", cfg.get("bitrate"))
    if v:
        BITRATE = v

    if not os.path.isfile(FFMPEG):
        print("找不到 ffmpeg: %s" % FFMPEG)
        return 1

    # 必须先声明 DPI 感知，再读屏幕尺寸/坐标。
    # 否则有缩放的机器上读到的是被系统缩放过的逻辑坐标，
    # 而笔注入要的是物理像素——副屏上会整体偏 1.25 倍。
    displays.enable_dpi_awareness()

    # ---------- 选屏（副屏就是在这一步换的） ----------
    # "auto" 是「有虚拟屏就用」的意思，不是用户点名要某块屏，
    # 这种不算 explicit——找不到虚拟屏退回主屏时不该报警。
    explicit = TARGET_DISPLAY not in (None, "", "auto")
    mon = None
    # 开机自启的时候，虚拟屏驱动可能比服务晚几秒才被枚举到。
    # 所以这里最多等 30 秒，别一上来就判死、然后任务悄无声息地结束。
    for attempt in range(20):
        try:
            mon = displays.resolve(TARGET_DISPLAY,
                                   log=lambda *a: print(*a, flush=True))
            break
        except Exception as e:
            if attempt == 0:
                print("[display] 还没找到目标屏：%s" % e, flush=True)
                print("[display] 等它出现（最多 30 秒，虚拟屏驱动可能还没加载完）",
                      flush=True)
            if attempt < 19:
                time.sleep(1.5)
                continue
            print("[display] %s" % e, flush=True)
            if explicit:
                # 用户明确指定了却没找到，就老实报错，别偷偷抓主屏
                return 2
            mon = None

    # ---------- 需要的话改虚拟屏的分辨率 / 摆放 ----------
    if mon:
        want = _arg("--set-mode")           # 形如 2560x1600 或 2560x1600@100
        if want:
            # 帧率和屏幕刷新率必须是同一个数：100fps 的流打在 60Hz 的屏上，
            # 一半的帧要白等一个 vsync，白送 8~16ms。
            # penpad.ini 里的 fps 是唯一的真相，--set-mode 里写的赫兹跟它
            # 打架时以 fps 为准——启动脚本是老的、ini 是刚改的，这种时候
            # 不能拿旧的覆盖新的。
            size, _, hz = want.partition("@")
            hz = hz.strip()
            if hz and hz != str(FPS):
                print("[cfg] --set-mode 的 %sHz 和 fps=%d 对不上，"
                      "按 fps 改成 %dHz" % (hz, FPS, FPS), flush=True)
            try:
                w_s, _, h_s = size.lower().partition("x")
                ok, note = displays.set_mode(
                    mon["device"], int(w_s), int(h_s),
                    FPS if hz else None)
                print("[display] %s：%s" % ("改分辨率成功" if ok else "改分辨率失败",
                                          note), flush=True)
                if ok:
                    mon = _reread(mon)
                # 驱动不一定支持你填的那个刷新率。不管 set_mode 报成没成，
                # 都以屏幕实际能跑的为准——FPS 和屏刷新率悄悄错开，比不改
                # 还糟（一半的帧要白等一个 vsync）。这里回退是无声的坑，
                # 所以必须打一行日志告诉你。
                if hz and mon.get("hz") and mon["hz"] != FPS:
                    print("[cfg] 虚拟屏实际只有 %dHz，FPS 从 %d 退回 %d"
                          % (mon["hz"], FPS, mon["hz"]), flush=True)
                    FPS = mon["hz"]
            except Exception as e:
                print("[display] --set-mode 参数不对：%r（%s）" % (want, e),
                      flush=True)
        where = _arg("--arrange")           # right | left | none
        if where in ("right", "left"):
            if where == "right":
                ok, note = displays.attach_right_of_primary(mon["device"])
            else:
                ok, note = displays.attach_left_of_primary(mon["device"])
            print("[display] %s：%s" % ("摆位置成功" if ok else "摆位置失败",
                                       note), flush=True)
            if ok:
                mon = _reread(mon)

    # FPS 到这一步才真正定下来（ini/命令行给的，再被虚拟屏实际能力修正过），
    # 关键帧间隔现在跟着它算。KEYINT 不管 FPS，发送端和编码端就会错拍。
    if _keyint_want:
        KEYINT = int(_keyint_want)
    else:
        KEYINT = max(30, int(round(FPS * 1.2)))

    if mon:
        STREAM_WIDTH, STREAM_HEIGHT = mon["w"], mon["h"]
        print("[display] 抓 %s「%s」%dx%d@%d 位置(%d,%d)%s"
              % (mon["device"], mon["model"] or mon["adapter"],
                 mon["w"], mon["h"], mon["hz"], mon["x"], mon["y"],
                 "  虚拟屏" if mon["virtual"] else ""), flush=True)
        if not mon["virtual"] and explicit:
            print("[display] 注意：选中的这块不是虚拟屏，抓到的就是它本身",
                  flush=True)

    try:
        injector = PenInjector()
        if mon and PEN_MAP_TO_TARGET:
            # 笔的归一化坐标映射到「被抓的那块屏」，而不是整个虚拟桌面。
            # 不设这一句，副屏上落笔会画到主屏去（两屏共用一套桌面坐标）。
            injector.set_target_rect(mon["x"], mon["y"], mon["w"], mon["h"])
            print("[inject] PT_PEN 就绪，笔映射到 (%d,%d) %dx%d"
                  % (mon["x"], mon["y"], mon["w"], mon["h"]), flush=True)
        else:
            print("[inject] PT_PEN 就绪，屏幕 %dx%d（整桌面）"
                  % (injector.sw, injector.sh), flush=True)
    except Exception as e:
        injector = None
        print("[inject] 笔注入不可用（画面照常）：%s" % e, flush=True)

    # Capture 每次（重）抓屏都调一次它：重新解析抓哪块屏、用哪个 output_idx
    if mon:
        resolver = build_resolver(mon, FFMPEG)
    else:
        def resolver():
            m = displays.resolve(None)
            return m, _idx_for_monitor(m, FFMPEG)

    # 笔的映射矩形要跟着抓的那块屏走：重新排列显示器之后桌面坐标会变，
    # 还用旧矩形的话笔会整体偏出去（画面回来了但笔不准，一样没法用）。
    _rect = [(mon["x"], mon["y"], mon["w"], mon["h"]) if mon else None]

    def _apply_mon(m):
        rect = (m["x"], m["y"], m["w"], m["h"])
        if _rect[0] == rect:
            return
        _rect[0] = rect
        if injector is not None and PEN_MAP_TO_TARGET:
            injector.set_target_rect(*rect)
            print("[inject] 笔映射更新到 (%d,%d) %dx%d" % rect, flush=True)

    cap = Capture(resolver, on_monitor=_apply_mon)
    cap.start()
    time.sleep(1.5)
    setup_adb_reverse()

    # Wintab 专用通道：CSP / SAI 这类只认 Wintab 的软件走这条路。
    # 它只是往 127.0.0.1:40302 发 TCP，不碰输入桌面，
    # 所以即使 Windows Ink 注入因为权限被拒（err=5），CSP 里照样有笔。
    psm = psm_bridge.PsmBridge(name="PenPad")
    psm.start()
    print("[wintab] 通道已就绪，等 127.0.0.1:40302（CSP 启动后自动接上）",
          flush=True)

    srv = Server(cap, injector, psm)
    threading.Thread(target=srv.run, daemon=True).start()

    # 广播自己的门牌号。平板/手机听到 UDP 广播就直接连过来，
    # 不再需要 adb reverse —— 这是「不开开发者选项也能用」的关键。
    # USB 共享网络和局域网 WiFi 走的是同一套广播。
    announcer = discovery.Announcer(PORT)
    announcer.start()

    print()
    print("=" * 62)
    print("  PenPad H.264 就绪  (%dfps, %s, ddagrab/DXGI)"
          % (FPS, BITRATE))
    if mon:
        print("  画面来源：%s %dx%d%s"
              % (mon["device"], mon["w"], mon["h"],
                 "（虚拟屏 → 副屏模式）" if mon["virtual"] else ""))
    print("  平板/手机：装好 APK 打开就行，会自动找到这台电脑")
    print("            （走 USB 共享网络，不用开发者选项；")
    print("             老用户走 adb reverse 也照样能用）")
    print("  Ctrl+C 退出")
    print("=" * 62)
    print(flush=True)

    try:
        last_ok = 0
        last_fail = 0
        last_recv = 0
        last_skip = 0
        while True:
            time.sleep(2)
            fps, kbps = cap.stats()
            if injector is not None:
                recv = srv.recv_count
                drecv = recv - last_recv
                dok = injector.ok_count - last_ok
                dfail = injector.fail_count - last_fail
                dskip = injector.skip_move - last_skip
                last_recv = recv
                last_ok = injector.ok_count
                last_fail = injector.fail_count
                last_skip = injector.skip_move
                # 三个数应当相等：收到多少就该注入多少。
                #   drecv > dok + dfail → 有事件在服务端被吃掉，没送进 API
                #   dfail > 0           → API 拒绝了，输入栈吃不下
                #   三个都相等但画还是错 → 那就是注入 API 本身的语义问题
                gap = drecv - dok - dfail - dskip
                detail = ""
                if dfail and injector.fail_kind:
                    detail = "  失败分布 " + " ".join(
                        "%s=%d" % (k, v)
                        for k, v in sorted(injector.fail_kind.items()))
                extra = ""
                if dskip:
                    extra += "  跳过move %d" % dskip
                if gap:
                    extra += "  少注入 %d" % gap
                # 加时间戳：日志是追加模式，不分时间的话分不清哪次测试是哪次。
                #   「跳过move」是上游没限住、本地主动合并掉的，正常不算病；
                #   「少注入」是真丢了（连 down/up 都可能），必须为 0。
                print("[%s] [enc] %.1f fps, %.0f KB/s | 队列 %d 帧 / 停留 %.0f ms"
                      " / 节流 %.0f ms | 回执 %d | 笔: 收到 %d 成功 %d 失败 %d%s%s"
                      % (time.strftime("%H:%M:%S"), fps, kbps,
                         len(cap.frame_q), srv.q_dwell, srv.take_pace_ms(),
                         srv.lat_total, drecv, dok, dfail, extra, detail),
                      flush=True)
            else:
                print("[enc] %.1f fps, %.0f KB/s | 队列 %d 帧 / 停留 %.0f ms"
                      " / 节流 %.0f ms"
                      % (fps, kbps, len(cap.frame_q), srv.q_dwell,
                         srv.take_pace_ms()), flush=True)

            # 端到端延迟：只在收到新回执时打，免得每周期刷同一行。
            # 数字含义是「服务端发出这一帧 → 平板把它交给屏幕」，含传输、解码、
            # 上屏排队；不含 Surface 到玻璃的物理刷新（那属于面板，量不到）。
            if srv.lat_total != srv.lat_last:
                srv.lat_last = srv.lat_total
                v = sorted(srv.lat_samples)
                if v:
                    n = len(v)
                    p95 = v[min(n - 1, int(n * 0.95))]
                    print("[lat] 端到端 %.1fms 中位 / %.1fms p95 / "
                          "%.1fms 最大（共 %d 帧回执）"
                          % (v[n // 2], p95, v[-1], srv.lat_total), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            announcer.stop()
        except Exception:
            pass
        cap.stop()
        try:
            psm.stop()
        except Exception:
            pass
        return 0


if __name__ == "__main__":
    sys.exit(main())

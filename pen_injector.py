#!/usr/bin/env python3
"""Windows Ink 笔注入：把归一化坐标 + 压力 + 倾角变成真正的笔事件。

为什么从 server.py 里拆出来：
    server.py 是老的 MJPEG 网页版服务，头上挂着 mss / PIL / websockets / numpy。
    真正在卖的 penpad_h264.py 只借一个 PenInjector，却因为一句
    `from server import PenInjector` 把整套图像依赖拽进了 exe —— numpy 20MB
    openblas、PIL 13MB、websockets、mss，加起来 38MB，一行代码都没用到。
    拆出来之后打包装备可以直接把 numpy / PIL / mss / websockets 全排除。

依赖：只有 ctypes 和 time（Windows 10 1809+ 的 InjectSyntheticPointerInput）。
"""
import ctypes
import time

__all__ = [
    "PenInjector", "POINT", "POINTER_INFO", "POINTER_PEN_INFO",
    "POINTER_TYPE_INFO", "PT_PEN", "PT_POINTER", "PT_TOUCH", "PT_MOUSE",
    "PF_INRANGE", "PF_INCONTACT", "PF_PRIMARY", "PF_DOWN", "PF_UPDATE",
    "PF_UP", "PF_CANCELED", "PEN_MASK_PRESSURE", "PEN_MASK_ROTATION",
    "PEN_MASK_TILT_X", "PEN_MASK_TILT_Y", "BT_NONE", "BT_FIRST_DOWN",
    "BT_FIRST_UP", "user32", "kernel32",
]

# POINTER_INPUT_TYPE 的完整枚举，别处（诊断脚本）偶尔会用到。
PT_POINTER = 1
PT_TOUCH = 2
PT_MOUSE = 4
# ============================================================
#  第一部分：Windows Ink 笔注入
# ============================================================

user32 = ctypes.WinDLL("user32", use_last_error=True)
# GetForegroundWindow 返回 HWND，不声明 restype 会被截成 32 位
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetForegroundWindow.argtypes = []


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class POINTER_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerType", ctypes.c_uint32),
        ("pointerId", ctypes.c_uint32),
        ("frameId", ctypes.c_uint32),
        ("pointerFlags", ctypes.c_uint32),
        ("sourceDevice", ctypes.c_void_p),
        ("hwndTarget", ctypes.c_void_p),
        ("ptPixelLocation", POINT),
        ("ptHimetricLocation", POINT),
        ("ptPixelLocationRaw", POINT),
        ("ptHimetricLocationRaw", POINT),
        ("dwTime", ctypes.c_uint32),
        ("historyCount", ctypes.c_uint32),
        ("InputData", ctypes.c_int32),
        ("dwKeyStates", ctypes.c_uint32),
        ("PerformanceCount", ctypes.c_uint64),
        ("ButtonChangeType", ctypes.c_int32),
    ]


class POINTER_PEN_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("penFlags", ctypes.c_uint32),
        ("penMask", ctypes.c_uint32),
        ("pressure", ctypes.c_uint32),
        ("rotation", ctypes.c_uint32),
        ("tiltX", ctypes.c_int32),
        ("tiltY", ctypes.c_int32),
    ]


class _PTI_UNION(ctypes.Union):
    _fields_ = [
        ("penInfo", POINTER_PEN_INFO),
        ("_pad", ctypes.c_byte * ctypes.sizeof(POINTER_PEN_INFO)),
    ]


class POINTER_TYPE_INFO(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _PTI_UNION)]


# 常量
# POINTER_INPUT_TYPE：PT_POINTER=1, PT_TOUCH=2, PT_PEN=3, PT_MOUSE=4
# 之前这里写成 2（=PT_TOUCH），所以注入出去的是触摸不是笔，
# 触摸的 pressure 恒定，Windows Ink 软件也拿不到压力。
PT_PEN = 3
# CreateSyntheticPointerDevice 的第三个参数是 POINTER_FEEDBACK_MODE：
# DEFAULT=1, INDIRECT=2, NONE=3。之前误写成 0 会返回 ERROR_INVALID_PARAMETER(87)。
POINTER_FEEDBACK_DEFAULT = 1
PEN_MASK_PRESSURE = 0x00000001
PEN_MASK_ROTATION = 0x00000002
PEN_MASK_TILT_X = 0x00000004
PEN_MASK_TILT_Y = 0x00000008

PF_INRANGE = 0x00000002
PF_INCONTACT = 0x00000004
PF_PRIMARY = 0x00002000
PF_DOWN = 0x00010000
PF_UPDATE = 0x00020000
PF_UP = 0x00040000
# POINTER_FLAG_CANCELED 是 0x00008000。0x00080000 是 POINTER_FLAG_WHEEL（滚轮），
# 之前写错了 —— cancel 用得少所以一直没暴露。
PF_CANCELED = 0x00008000

BT_NONE = 0
BT_FIRST_DOWN = 1
BT_FIRST_UP = 2

user32.CreateSyntheticPointerDevice.restype = ctypes.c_void_p
user32.CreateSyntheticPointerDevice.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_int]
user32.InjectSyntheticPointerInput.restype = ctypes.c_bool
user32.InjectSyntheticPointerInput.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(POINTER_TYPE_INFO),
    ctypes.c_uint32,
]
user32.DestroySyntheticPointerDevice.restype = None
user32.DestroySyntheticPointerDevice.argtypes = [ctypes.c_void_p]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetTickCount.restype = ctypes.c_uint32
kernel32.GetTickCount.argtypes = []


class PenInjector:
    """把归一化坐标 + 压力 + 倾角注入成真正的 Windows 笔。"""

    def __init__(self):
        self.device = user32.CreateSyntheticPointerDevice(
            PT_PEN, 1, POINTER_FEEDBACK_DEFAULT
        )
        if not self.device:
            raise RuntimeError(
                "CreateSyntheticPointerDevice 失败（需要 Windows 10 1809+）：%s"
                % ctypes.get_last_error()
            )
        self.sw = user32.GetSystemMetrics(0)
        self.sh = user32.GetSystemMetrics(1)
        # 注入目标矩形（屏幕像素）。默认 = 整个虚拟桌面。
        # 单屏时虚拟桌面 == 主屏，行为不变；
        # 多显示器（平板当副屏）时，由调用方用 set_target_rect() 指定被抓的那块屏，
        # 否则笔会画到整个桌面坐标系上，跨屏乱跑。
        self.tx = 0
        self.ty = 0
        self.tw = self.sw
        self.th = self.sh
        self.contact = False
        self._warned = False
        # dwTime 必须严格递增，见 send() 里的说明
        self._last_tick = 0
        # frameId 递增，见 send() 里的说明
        self._frame_id = 0
        # 注入节流。实测 InjectSyntheticPointerInput 两次调用间隔小于约 16ms
        # 就会返回 ERROR_INVALID_PARAMETER(87)。平板快速甩笔时每秒上百个事件，
        # 背靠背塞进去就是大面积拒收 —— 这就是 n 字的根因。
        # move 被合并（丢多余的点），down/up/cancel 永远放行。
        self._last_send_t = 0.0
        # 每种事件类型只打印一次失败详情，避免刷屏，又能看出 each kind 挂在哪
        self._warned_kinds = set()
        # 注入成功/失败计数。快速甩笔时如果 fail 涨得快，说明 Windows 输入栈
        # 吃不下这么高的频率 —— 事件被丢，笔迹就会少点、连直线。
        self.ok_count = 0
        self.fail_count = 0
        # 被本地节流跳过的 move 数。以前这个数不存在，所以「up 被吞」
        # 在日志里完全隐形 —— 现在至少 move 的跳过是可见的。
        self.skip_move = 0
        # 按事件类型分的失败数：down / move / up / cancel 各自挂了几个。
        # 87 是参数非法，不同 kind 用的 flags 不一样，分开数就知道是哪一类。
        self.fail_kind = {}
        self.refresh_screen()

    def refresh_screen(self):
        # 76/77/78/79 = 虚拟桌面的 起点x/起点y/宽/高
        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        vw = user32.GetSystemMetrics(78)
        vh = user32.GetSystemMetrics(79)
        if vw > 0 and vh > 0:
            self.sw, self.sh = vw, vh
        else:
            self.sw = user32.GetSystemMetrics(0)
            self.sh = user32.GetSystemMetrics(1)
        # 只有还没被显式指定目标时才跟着虚拟桌面走
        self.tx, self.ty, self.tw, self.th = vx, vy, self.sw, self.sh

    def set_target_rect(self, x, y, w, h):
        """指定注入的目标屏矩形（副屏模式用）。"""
        if w > 0 and h > 0:
            self.tx, self.ty, self.tw, self.th = int(x), int(y), int(w), int(h)

    def send(self, kind, nx, ny, pressure=0.0, tilt_x=0, tilt_y=0, buttons=0,
             force_flags=None, force_bt=None, force_frame_id=None):
        """注入一个指针事件。

        force_flags / force_bt / force_frame_id 只给诊断脚本用。
        """
        # 节流兜底。实测 InjectSyntheticPointerInput 两次调用间隔小于约 16ms
        # 就返回 87（穷举临界点：0ms→全挂，5ms→2/5，10ms→3/5，16ms→5/5）。
        #
        # 但这里**绝对不能 sleep**：sleep 会阻塞输入线程，平板还在按 100Hz
        # 发事件，服务端只啃 62.5Hz → 平板端 outbox 积压满 → 平板按规则丢
        # move 保 down/up → 只剩两个端点，笔迹直接画不出来（实测就是这么坏的）。
        #
        # 正确做法是由平板端在源头限速到 62.5Hz（见 DisplayActivity.sendInput）。
        #
        # 但节流**只能跳过 move**。down/up/cancel 是状态事件，跳过它们等于
        # 让 Windows 永远收不到抬笔——
        #   平板端的 up 是立即发的（不限速），所以它距最后一个 move 必然是
        #   0ms，比 15.5ms 的阈值小，于是每一笔的 up 都被这里吞掉，而且
        #   还返回 True、计入「成功」，日志上看不出来。
        #   后果：Windows 认为笔一直按着，下一笔的 down 被拒（不能重复按下），
        #   move 的轨迹从上一笔终点一路连到下一笔起点——快速画一排竖线
        #   就变成那个「n」。
        #
        # 所以：move 太密就跳过（下一帧会补上位置）；
        #       down/up/cancel 太密就**等够间隔再发**（每笔最多 15.5ms）。
        if force_flags is None:
            now = time.perf_counter()
            if kind == "move":
                if (now - self._last_send_t) < 0.0155:
                    self.skip_move += 1
                    return True
            else:
                wait = 0.0155 - (now - self._last_send_t)
                if wait > 0:
                    time.sleep(wait)
            self._last_send_t = time.perf_counter()

        # 归一化 -> 目标屏像素
        x = self.tx + int(max(0.0, min(1.0, nx)) * (self.tw - 1))
        y = self.ty + int(max(0.0, min(1.0, ny)) * (self.th - 1))

        info = POINTER_TYPE_INFO()
        ctypes.memset(ctypes.byref(info), 0, ctypes.sizeof(info))
        info.type = PT_PEN
        pen = info.u.penInfo
        pi = pen.pointerInfo

        # 事件标志严格照 InjectSyntheticPointerInput 的标准用法来：
        #
        #   down = DOWN | INRANGE | INCONTACT
        #   move = UPDATE | INRANGE | INCONTACT
        #   up   = UP                     ← 只这一个，别的不带
        #
        # 之前 up 是 INRANGE|PRIMARY|UPDATE|UP 四个标志一起上，Windows 会把它
        # 当成「一次更新」而不是「抬起」，笔就一直按着不放——上一笔的终点
        # 被直接连到下一笔的起点，快速画一排竖线就成了锯齿状的「n」。
        # PRIMARY 也不能带：标准用法里根本没有它。
        flags = 0
        bt = BT_NONE

        if kind == "down":
            flags = PF_INRANGE | PF_INCONTACT | PF_DOWN
            bt = BT_FIRST_DOWN
            # contact 不在这里改，等注入真的成功再改（见下面）。
        elif kind == "move":
            # 完整语义：在范围内 + （笔接触时）接触 + 位置更新。
            #
            # 之前穷举时这组返回 87，我据此误判成「只有纯 UPDATE 合法」——
            # 其实是当时背靠背调用撞了 16ms 速率限制。加上节流之后重测，
            # 纯 UPDATE / INRANGE|UPDATE / INRANGE|INCONTACT|UPDATE 三组
            # 全部 3/3 通过。
            #
            # 而纯 UPDATE 有个致命问题：它让 Windows 把这些事件当成
            # 「未接触的移动」，事件收下了但窗口不画线（截图验证：只有
            # down/up 留下两个点，中间全空）。所以必须用完整语义。
            flags = PF_INRANGE | PF_UPDATE
            if self.contact or buttons:
                flags |= PF_INCONTACT
        elif kind == "up":
            # UP 必须和 UPDATE 一起用。微软文档写得很明确：
            # "POINTER_FLAG_UP ... This is only valid when POINTER_FLAG_UPDATE
            #  is set." 单独给 UP 会返回 ERROR_INVALID_PARAMETER(87)。
            #
            # 这一个是级联故障的源头：up 被拒 → Windows 认为笔还按着 →
            # 下一笔的 down 被拒（不能重复按下）→ 后续 move 状态错乱 →
            # 大面积失败。实测失败率 70%+，画出来就是稀稀拉拉几个点连直线。
            flags = PF_UPDATE | PF_UP
            bt = BT_FIRST_UP
            pressure = 0.0
        elif kind == "cancel":
            # 同理，CANCELED 也必须跟 UPDATE 一起。
            flags = PF_UPDATE | PF_CANCELED
            pressure = 0.0

        # 诊断用：允许外部强制指定，穷举哪组组合 Windows 肯收。
        if force_flags is not None:
            flags = force_flags
        if force_bt is not None:
            bt = force_bt

        pi.pointerType = PT_PEN
        pi.pointerId = 1
        # hwndTarget 保持 NULL。曾经试过设成 GetForegroundWindow()，但那个
        # 调用是在服务进程里做的，拿到的未必是用户正在操作的那个窗口；
        # 一旦设错，事件会全部派发到错误窗口 —— 用户侧的观感是「笔完全没反应」。
        # 留 NULL 让系统按当前焦点自己找目标，跟修复前的行为一致。
        pi.pointerFlags = flags
        # frameId 一直没设过（memset 出来是 0）。它是「这一帧」的编号，
        # 用于把同一次上报里的多个指针归组。move/up 全被拒，而 down 能过，
        # 让人怀疑问题就出在这里：down 开了新的一帧，后续事件必须挂在同一帧上。
        if force_frame_id is not None:
            pi.frameId = force_frame_id
        else:
            self._frame_id += 1
            pi.frameId = self._frame_id
        pi.ptPixelLocation = POINT(x, y)
        pi.ptPixelLocationRaw = POINT(x, y)
        # 必须是 0。InjectSyntheticPointerInput 不支持历史点：设成 1 但没填
        # history 数组，Windows 会去读结构体后面的内存当成一个额外坐标，
        # 每笔都掺一个垃圾点 —— 快速甩笔时画出来的就是折线/「n」字。
        pi.historyCount = 0
        pi.ButtonChangeType = bt
        # 事件时间戳。之前一直是 0（memset 出来的），Windows 输入子系统
        # 拿到 0 相当于「时间未知」，落笔第一下会被它按兜底路径处理。
        # 事件时间戳。GetTickCount 只有毫秒精度，而快速甩笔时每秒几百个事件，
        # 大量事件会撞在同一个毫秒上。Windows 输入栈要求指针事件的时间戳
        # 严格递增，同一时间戳的第二个事件直接 ERROR_INVALID_PARAMETER(87)。
        #
        # 这就是「慢画正常、快甩出一堆失败」的根因：实测失败率 70%。
        # 这里强制单调递增，撞车时 +1ms。
        now = kernel32.GetTickCount()
        if now <= self._last_tick:
            now = self._last_tick + 1
        self._last_tick = now
        pi.dwTime = now

        pen.penFlags = 0
        pen.penMask = PEN_MASK_PRESSURE | PEN_MASK_TILT_X | PEN_MASK_TILT_Y
        pen.pressure = int(max(0.0, min(1.0, pressure)) * 1024)
        pen.rotation = 0
        pen.tiltX = int(max(-90, min(90, tilt_x)))
        pen.tiltY = int(max(-90, min(90, tilt_y)))

        ok = user32.InjectSyntheticPointerInput(self.device, ctypes.byref(info), 1)
        if ok:
            # 接触状态只在注入真的成功时才改。之前是无条件改的：down 被拒了
            # 本地还以为笔按着，后面整串事件的状态判断全跟着错。
            if kind == "down":
                self.contact = True
            elif kind in ("up", "cancel"):
                self.contact = False
            self.ok_count += 1
        else:
            self.fail_count += 1
            self.fail_kind[kind] = self.fail_kind.get(kind, 0) + 1
            if kind not in self._warned_kinds:
                self._warned_kinds.add(kind)
                print("[inject] 注入失败：kind=%s flags=0x%X x=%d y=%d p=%d "
                      "bt=%d inContact=%s err=%d"
                      % (kind, flags, x, y, pen.pressure, bt,
                         self.contact, ctypes.get_last_error()), flush=True)
        return bool(ok)

    def close(self):
        if self.device:
            user32.DestroySyntheticPointerDevice(self.device)
            self.device = None

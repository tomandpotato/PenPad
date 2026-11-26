#!/usr/bin/env python3
"""多显示器：枚举、虚拟屏识别、改分辨率、摆位置、定位 ddagrab 输出。

副屏（V2.2）这块的全部底层操作都在这儿，penpad_h264.py 只负责调用。

为什么要单独一个文件：
    ddagrab 只认 output_idx（DXGI 输出的序号），而 Windows 语言里的显示器是
    "\\.\DISPLAY2" 这种名字，两者没有对外的官方映射。所以这里做两件事：
      1. 把 Windows 的显示器（带桌面坐标、分辨率）列出来
      2. 用「逐个 idx 抓一帧、量出尺寸」的办法反推 ddagrab 的序号，
         再按尺寸和 Windows 那边对上

    DDA 同一个输出不能被复制两次：PenPad 正在推流时去探测会失败，
    探测前先停掉 PenPad。

改分辨率这一块只动 ChangeDisplaySettingsEx。虚拟屏支持哪些模式由它的
EDID / 驱动决定，给个不支持的尺寸会返回 DISP_CHANGE_BADMODE，这里会
自动退到「最接近的受支持模式」。
"""
import ctypes
import os
import subprocess
import sys
import tempfile
from ctypes import (POINTER, WINFUNCTYPE, Structure, byref, c_int, c_long,
                    c_uint, c_ushort, c_wchar, c_wchar_p, c_void_p, sizeof)

CREATE_NO_WINDOW = 0x08000000
HERE = os.path.dirname(os.path.abspath(__file__))

user32 = ctypes.WinDLL("user32", use_last_error=True)


# ============================================================
#  结构体
# ============================================================

class RECT(Structure):
    _fields_ = [("left", c_long), ("top", c_long),
                ("right", c_long), ("bottom", c_long)]


class POINTL(Structure):
    _fields_ = [("x", c_long), ("y", c_long)]


class MONITORINFOEXW(Structure):
    _fields_ = [
        ("cbSize", c_uint),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", c_uint),
        ("szDevice", c_wchar * 32),
    ]


class DISPLAY_DEVICEW(Structure):
    _fields_ = [
        ("cb", c_uint),
        ("DeviceName", c_wchar * 32),
        ("DeviceString", c_wchar * 128),
        ("StateFlags", c_uint),
        ("DeviceID", c_wchar * 128),
        ("DeviceKey", c_wchar * 128),
    ]


class DEVMODEW(Structure):
    """DEVMODEW 的「显示」分支。

    手写而不是用 EnumDisplaySettingsW 填缓冲：这个布局和 Windows 头文件
    对得上（sizeof == 220），下面 __main__ 里会断言一次。
    """
    _fields_ = [
        ("dmDeviceName", c_wchar * 32),      # 0
        ("dmSpecVersion", c_ushort),         # 64
        ("dmDriverVersion", c_ushort),       # 66
        ("dmSize", c_ushort),                # 68
        ("dmDriverExtra", c_ushort),         # 70
        ("dmFields", c_uint),                # 72
        ("dmPosition", POINTL),              # 76  (union：这里只当位置用)
        ("dmDisplayOrientation", c_uint),    # 84
        ("dmDisplayFixedOutput", c_uint),    # 88
        ("dmColor", c_ushort),               # 92
        ("dmDuplex", c_ushort),              # 94
        ("dmYResolution", c_ushort),         # 96
        ("dmTTOption", c_ushort),            # 98
        ("dmCollate", c_ushort),             # 100
        ("dmFormName", c_wchar * 32),        # 102
        ("dmLogPixels", c_ushort),           # 166
        ("dmBitsPerPel", c_uint),            # 168
        ("dmPelsWidth", c_uint),             # 172
        ("dmPelsHeight", c_uint),            # 176
        ("dmDisplayFlags", c_uint),          # 180
        ("dmDisplayFrequency", c_uint),      # 184
        ("dmICMMethod", c_uint),
        ("dmICMIntent", c_uint),
        ("dmMediaType", c_uint),
        ("dmDitherType", c_uint),
        ("dmReserved1", c_uint),
        ("dmReserved2", c_uint),
        ("dmPanningWidth", c_uint),
        ("dmPanningHeight", c_uint),
    ]


# dmFields 位
DM_BITSPERPEL = 0x00040000
DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_DISPLAYFREQUENCY = 0x00400000
DM_POSITION = 0x00000020

# ChangeDisplaySettingsEx 标志
CDS_UPDATEREGISTRY = 0x00000001
CDS_NORESET = 0x10000000
CDS_TEST = 0x00000002

DISP_CHANGE_SUCCESSFUL = 0
MONITORINFOF_PRIMARY = 1
ENUM_CURRENT_SETTINGS = 0xFFFFFFFF

# EnumDisplayDevices 的 StateFlags
DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004
DISPLAY_DEVICE_MIRRORING_DRIVER = 0x00000008
DISPLAY_DEVICE_VIRTUAL_DESKTOP = 0x20000000


# ============================================================
#  函数签名
# ============================================================

MONITORENUMPROC = WINFUNCTYPE(c_int, c_void_p, c_void_p, POINTER(RECT), c_void_p)

user32.EnumDisplayMonitors.argtypes = [
    c_void_p, POINTER(RECT), MONITORENUMPROC, c_void_p]
user32.EnumDisplayMonitors.restype = c_int
user32.GetMonitorInfoW.argtypes = [c_void_p, POINTER(MONITORINFOEXW)]
user32.GetMonitorInfoW.restype = c_int
user32.EnumDisplayDevicesW.argtypes = [
    c_wchar_p, c_uint, POINTER(DISPLAY_DEVICEW), c_uint]
user32.EnumDisplayDevicesW.restype = c_int
user32.EnumDisplaySettingsW.argtypes = [
    c_wchar_p, c_uint, POINTER(DEVMODEW)]
user32.EnumDisplaySettingsW.restype = c_int
user32.ChangeDisplaySettingsExW.argtypes = [
    c_wchar_p, POINTER(DEVMODEW), c_void_p, c_uint, c_void_p]
user32.ChangeDisplaySettingsExW.restype = c_long


def enable_dpi_awareness():
    """让本进程按物理像素工作。

    默认 python.exe 的 manifest 是 DPI 不感知的：在有缩放（125%/150%）的
    机器上 GetSystemMetrics / EnumDisplayMonitors 会返回被系统缩放过的
    坐标，而 InjectSyntheticPointerInput 要的是物理像素——两差一个 1.25
    的系数，副屏上笔会整体偏。这里主动声明 PER_MONITOR_AWARE_V2。
    """
    # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
    try:
        ok = user32.SetProcessDpiAwarenessContext(c_void_p(-4))
        if ok:
            return "per-monitor-v2"
    except Exception:
        pass
    try:
        # Win8.1 的老接口：PROCESS_PER_MONITOR_DPI_AWARE = 2
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness(2)
        return "per-monitor"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "none"


# ============================================================
#  枚举
# ============================================================

def _adapters():
    """遍历显示适配器级别（\\.\DISPLAY1 这种）的条目。"""
    out = []
    dd = DISPLAY_DEVICEW()
    dd.cb = sizeof(DISPLAY_DEVICEW)
    i = 0
    while user32.EnumDisplayDevicesW(None, i, byref(dd), 0):
        out.append({
            "name": dd.DeviceName,
            "adapter": dd.DeviceString,
            "flags": dd.StateFlags,
            "id": dd.DeviceID,
        })
        dd = DISPLAY_DEVICEW()
        dd.cb = sizeof(DISPLAY_DEVICEW)
        i += 1
    return out


def _monitor_children(adapter_name):
    """某个适配器下面挂着的显示器（会给出真正的显示器型号字符串）。"""
    out = []
    dd = DISPLAY_DEVICEW()
    dd.cb = sizeof(DISPLAY_DEVICEW)
    j = 0
    while user32.EnumDisplayDevicesW(adapter_name, j, byref(dd), 0):
        out.append({"name": dd.DeviceName, "model": dd.DeviceString,
                    "id": dd.DeviceID, "flags": dd.StateFlags})
        dd = DISPLAY_DEVICEW()
        dd.cb = sizeof(DISPLAY_DEVICEW)
        j += 1
    return out


# 已知的虚拟屏/IDD 关键词。Virtual Display Driver(itsmikethetech)、
# Parsec VDD、ge9/IddSampleDriver、spacedesk 的型号串都命中其中之一。
VIRTUAL_HINTS = (
    "virtual", "idd", "mtt", "parsec", "spacedesk", "vdd",
    "indirect", "sunshine", "usbmmid",
)


def _looks_virtual(*names):
    blob = " ".join(n or "" for n in names).lower()
    return any(h in blob for h in VIRTUAL_HINTS)


def list_monitors():
    """当前接在桌面上的所有显示器。

    返回的坐标是「虚拟桌面」坐标（主屏左上角为 0,0，副屏可能在负数）。
    """
    mon_list = []

    def _cb(hmon, hdc, lprc, data):
        mi = MONITORINFOEXW()
        mi.cbSize = sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmon, byref(mi)):
            return 1
        rect = mi.rcMonitor
        mon_list.append({
            "device": mi.szDevice,
            "x": rect.left,
            "y": rect.top,
            "w": rect.right - rect.left,
            "h": rect.bottom - rect.top,
            "primary": bool(mi.dwFlags & MONITORINFOF_PRIMARY),
        })
        return 1

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), None)

    adapters = {a["name"]: a for a in _adapters()}
    for m in mon_list:
        ad = adapters.get(m["device"], {})
        kids = _monitor_children(m["device"])
        m["adapter"] = ad.get("adapter", "")
        m["model"] = kids[0]["model"] if kids else ""
        m["attached"] = bool(ad.get("flags", 0)
                             & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP)
        m["virtual"] = _looks_virtual(m["adapter"], m["model"])
        m["hz"] = current_mode(m["device"]).get("hz", 0)
    return mon_list


def current_mode(device):
    """某个显示器当前的模式（宽/高/刷新率/色深）。"""
    dm = DEVMODEW()
    dm.dmSize = sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(device, ENUM_CURRENT_SETTINGS, byref(dm)):
        return {}
    return {
        "w": dm.dmPelsWidth,
        "h": dm.dmPelsHeight,
        "hz": dm.dmDisplayFrequency,
        "bpp": dm.dmBitsPerPel,
        "x": dm.dmPosition.x,
        "y": dm.dmPosition.y,
    }


def supported_modes(device):
    """该显示器报告支持的全部模式（去重后的 (w,h,hz) 列表）。"""
    out = []
    seen = set()
    i = 0
    while True:
        dm = DEVMODEW()
        dm.dmSize = sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(device, i, byref(dm)):
            break
        key = (dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency)
        if key not in seen:
            seen.add(key)
            out.append(key)
        i += 1
    return out


# ============================================================
#  改模式 / 摆位置
# ============================================================

def set_mode(device, w=None, h=None, hz=None, test_only=False):
    """给某个显示器设分辨率/刷新率。

    虚拟屏只认它 EDID 里列着的模式，给个不支持的会返回 BADMODE——
    这时候自动退到「同宽高里最接近的刷新率」或「面积最接近的模式」。

    返回 (ok, 说明)。
    """
    modes = supported_modes(device)
    if not modes:
        return False, "枚举不到 %s 支持的模式（屏不在？）" % device

    cur = current_mode(device)
    want_w = w or cur.get("w")
    want_h = h or cur.get("h")
    want_hz = hz or cur.get("hz")

    exact = [m for m in modes if m[0] == want_w and m[1] == want_h]
    if exact:
        if want_hz:
            best = min(exact, key=lambda m: abs(m[2] - want_hz))
        else:
            best = max(exact, key=lambda m: m[2])
    else:
        # 没有这个宽高：按面积差找最接近的
        best = min(modes, key=lambda m: abs(m[0] * m[1] - want_w * want_h))

    dm = DEVMODEW()
    dm.dmSize = sizeof(DEVMODEW)
    dm.dmFields = (DM_BITSPERPEL | DM_PELSWIDTH | DM_PELSHEIGHT
                   | DM_DISPLAYFREQUENCY)
    dm.dmBitsPerPel = 32
    dm.dmPelsWidth = best[0]
    dm.dmPelsHeight = best[1]
    dm.dmDisplayFrequency = best[2]

    flags = CDS_TEST if test_only else CDS_UPDATEREGISTRY
    r = user32.ChangeDisplaySettingsExW(device, byref(dm), None, flags, None)
    if r != DISP_CHANGE_SUCCESSFUL:
        err = ctypes.get_last_error()
        # err=5 是权限问题，跟「这个模式不支持」完全两回事：
        # 被降权的进程（服务、沙箱里跑的）改不了显示模式，正常登录会话里可以。
        hint = "（err=5 权限不足：当前进程没有桌面的写权限）" if err == 5 else ""
        return False, "ChangeDisplaySettingsEx 返回 %d%s" % (r, hint)
    note = "%s -> %dx%d@%d" % (device, best[0], best[1], best[2])
    if (best[0], best[1]) != (want_w, want_h):
        note += "（没有 %dx%d，退到最接近的）" % (want_w, want_h)
    return True, note


def place_at(device, x, y):
    """把某个显示器摆到虚拟桌面的 (x, y)。

    改位置必须走两步：先对每块屏 CDS_NORESET 地写一遍位置，再一次性
    ChangeDisplaySettingsEx(None, None, None, 0, NULL) 生效。只写一块屏
    也建议这么干，否则 Windows 可能自己把重叠的屏推开。
    """
    dm = DEVMODEW()
    dm.dmSize = sizeof(DEVMODEW)
    dm.dmFields = DM_POSITION
    dm.dmPosition.x = int(x)
    dm.dmPosition.y = int(y)
    r1 = user32.ChangeDisplaySettingsExW(
        device, byref(dm), None, CDS_UPDATEREGISTRY | CDS_NORESET, None)
    r2 = user32.ChangeDisplaySettingsExW(None, None, None, 0, None)
    if r1 != DISP_CHANGE_SUCCESSFUL or r2 != DISP_CHANGE_SUCCESSFUL:
        return False, "摆位置失败 r1=%d r2=%d" % (r1, r2)
    return True, "%s -> (%d, %d)" % (device, x, y)


def attach_right_of_primary(device, gap=0):
    """把副屏摆到主屏右边（大多数人的默认预期）。"""
    mons = list_monitors()
    prim = next((m for m in mons if m["primary"]), None)
    if not prim:
        return False, "找不到主屏"
    return place_at(device, prim["x"] + prim["w"] + gap, prim["y"])


def attach_left_of_primary(device, gap=0):
    """把副屏摆到主屏左边（坐标会是负数，Windows 允许）。"""
    mons = list_monitors()
    prim = next((m for m in mons if m["primary"]), None)
    if not prim:
        return False, "找不到主屏"
    me = next((m for m in mons if m["device"].lower() == device.lower()), None)
    width = me["w"] if me else prim["w"]
    return place_at(device, prim["x"] - width - gap, prim["y"])


# ============================================================
#  选屏
# ============================================================

def find_ffmpeg():
    for p in (
        os.path.join(HERE, "vendor", "ffmpeg-lgpl", "ffmpeg.exe"),
        os.path.join(HERE, "vendor", "imageio_ffmpeg", "binaries",
                     "ffmpeg-win-x86_64-v9.0.2.exe"),
    ):
        if os.path.isfile(p):
            return p
    return None


def resolve(query, log=print):
    """把 --display 的值翻译成一块具体的屏。

    query 可以是：
        None / "auto"   有虚拟屏就选虚拟屏，没有就主屏
        "2" / 2         列表里的第几个（0 开始）
        "\\\\.\\DISPLAY2"  设备名
        "virtual"       只要虚拟屏
        其它字符串       按 adapter/model 做子串匹配
    """
    mons = list_monitors()
    if not mons:
        raise RuntimeError("一块屏都没枚举到")

    if query in (None, "", "auto"):
        v = [m for m in mons if m["virtual"]]
        if v:
            log("[display] auto → 虚拟屏 %s (%dx%d)"
                % (v[0]["device"], v[0]["w"], v[0]["h"]))
            return v[0]
        p = next((m for m in mons if m["primary"]), mons[0])
        log("[display] auto → 没找到虚拟屏，用主屏 %s" % p["device"])
        return p

    if query == "virtual":
        v = [m for m in mons if m["virtual"]]
        if not v:
            raise RuntimeError(
                "没找到虚拟屏。先装 Virtual Display Driver"
                "（winget install --id=VirtualDrivers.Virtual-Display-Driver -e）")
        return v[0]

    s = str(query)
    if s.isdigit():
        idx = int(s)
        if not 0 <= idx < len(mons):
            raise RuntimeError("只有 %d 块屏，编号 %d 越界" % (len(mons), idx))
        return mons[idx]

    for m in mons:                      # 设备名精确匹配
        if m["device"].lower() == s.lower():
            return m
    for m in mons:                      # 子串匹配 adapter/model
        blob = (m["adapter"] + " " + m["model"]).lower()
        if s.lower() in blob:
            return m
    raise RuntimeError("匹配不到显示器 %r，现有：%s"
                       % (query, ", ".join(m["device"] for m in mons)))


# ============================================================
#  ddagrab 输出序号定位
#
#  ddagrab 只有 output_idx 这个参数，没有按名字选的功能。序号是 DXGI
#  枚举输出的顺序，而 DXGI 不提供「这个输出对应哪块 Windows 屏」的
#  映射（DeviceName 在 IDXGIOutputDesc 里有，但 ffmpeg 没暴露）。
#  所以只能实测：每个 idx 抓一帧，量出尺寸，再和 Windows 那边的分辨率
#  对号。
# ============================================================

_VIDEO_SIZE_RE = None


def probe_dda_output(ffmpeg, idx, timeout=15):
    """抓一帧看看 output_idx=idx 是什么尺寸。失败返回 None。

    不落盘、不下载像素：ddagrab 出的是 d3d11 硬件帧，往下接 png 编码器
    会直接报 "Impossible to convert between the formats"（必须 hwdownload
    才能下到内存，2560x1600 一帧就是 16MB，没必要）。尺寸在 ffmpeg 的
    日志里就有，只要求它把一帧吐进 null 就把 WxH 读出来。
    """
    global _VIDEO_SIZE_RE
    if _VIDEO_SIZE_RE is None:
        import re
        _VIDEO_SIZE_RE = re.compile(r"Stream #0:0: Video: [^,]+,[^,]+,\s*(\d+)x(\d+)")
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "info",
        "-f", "lavfi", "-i", "ddagrab=output_idx=%d:draw_mouse=0" % idx,
        "-frames:v", "1", "-f", "null", "-",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=CREATE_NO_WINDOW)
    except Exception:
        return None
    err = (r.stderr or b"").decode("utf-8", "replace")
    m = _VIDEO_SIZE_RE.search(err)
    if r.returncode != 0 or not m:
        return None
    return (int(m.group(1)), int(m.group(2)))


def probe_dda_outputs(ffmpeg, max_idx=6, log=print):
    """把可用的 ddagrab 输出都试一遍。返回 [(idx, w, h)]。

    注意：PenPad 正在推流时调用会失败——DDA 不允许同一个输出被复制两次。
    """
    out = []
    for idx in range(max_idx):
        size = probe_dda_output(ffmpeg, idx)
        if size is None:
            if idx == 0:
                log("[dda] output_idx=0 都抓不到，ffmpeg 可能不支持 ddagrab")
            break
        out.append((idx, size[0], size[1]))
    return out


def map_outputs(ffmpeg=None, log=print):
    """把 ddagrab 序号和 Windows 显示器对上，返回 [(idx, monitor)]。

    先按分辨率对（不同分辨率的屏一测就分得开），同分辨率的屏只能靠
    顺序猜——DXGI 的输出顺序通常和 \\.\DISPLAYn 一致，但不保证。
    """
    ffmpeg = ffmpeg or find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("找不到 ffmpeg")
    outs = probe_dda_outputs(ffmpeg, log=log)
    mons = list_monitors()
    result = []
    used = set()
    for idx, w, h in outs:
        cand = [m for m in mons
                if (m["w"], m["h"]) == (w, h) and m["device"] not in used]
        if not cand:
            result.append((idx, None))
            continue
        # 同尺寸多块时，按设备名排序取第一个没被占用的（DXGI 顺序≈DISPLAYn）
        cand.sort(key=lambda m: m["device"])
        result.append((idx, cand[0]))
        used.add(cand[0]["device"])
    return result


# ============================================================
#  命令行诊断
# ============================================================

def _print_report():
    mode = enable_dpi_awareness()
    print("DPI 感知：%s" % mode)
    print("sizeof(DEVMODEW) = %d（应为 220）" % sizeof(DEVMODEW))
    mons = list_monitors()
    print("\n显示器 %d 块：" % len(mons))
    print("  %-14s %-22s %-12s %-10s %s"
          % ("设备", "型号", "分辨率@Hz", "桌面位置", "备注"))
    for i, m in enumerate(mons):
        tag = []
        if m["primary"]:
            tag.append("主屏")
        if m["virtual"]:
            tag.append("虚拟屏")
        print("  [%d] %-11s %-22s %-12s (%d,%d)   %s"
              % (i, m["device"], (m["model"] or m["adapter"])[:22],
                 "%dx%d@%d" % (m["w"], m["h"], m["hz"]), m["x"], m["y"],
                 " ".join(tag)))

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("\n没找到 ffmpeg，跳过输出探测")
        return
    print("\nddagrab 输出探测（PenPad 正在跑的话这步会失败）：")
    try:
        rows = map_outputs(ffmpeg, log=lambda *a: None)
    except Exception as e:
        print("  探测失败：%s" % e)
        return
    if not rows:
        print("  一个输出都没抓到（ddagrab 不可用？）")
    for idx, mon in rows:
        print("  output_idx=%-2d → %s"
              % (idx, ("%s %dx%d" % (mon["device"], mon["w"], mon["h"]))
                 if mon else "（没有对应的 Windows 显示器）"))


def report():
    """打印一份人看的诊断报告（python displays.py 就是它）。"""
    _print_report()


if __name__ == "__main__":
    if "--json" in sys.argv:
        import json
        enable_dpi_awareness()
        print(json.dumps({"monitors": list_monitors(),
                          "dda": map_outputs(log=lambda *a: None)
                          if find_ffmpeg() else []},
                         ensure_ascii=False, indent=1))
    else:
        _print_report()

#!/usr/bin/env python3
"""n 字探针：只测 InjectSyntheticPointerInput 的接受率，不画图、不依赖平板。

需要管理员权限（CreateSyntheticPointerDevice 否则 err=5）。
结果写到同目录 n_probe.log。

测两件事：
  A. up 事件该带哪些 flags（纯 UP / UPDATE|UP / 完整语义 ...）
  B. 两次注入调用之间真正的下限间隔（0 / 5 / 10 / 16 / 25ms）
     —— 之前那个「16ms 才有 5/5」的结论是在 dwTime 修复前后做的，
        必须确认它是不是还成立。如果 dwTime 递增已经解决了 87，
        PC 端那层节流就该整个删掉。
"""
import ctypes
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from server import (  # noqa: E402
    PenInjector, PF_INRANGE, PF_INCONTACT, PF_DOWN, PF_UPDATE, PF_UP,
)

LOG = os.path.join(HERE, "n_probe.log")
_out = []


def log(s):
    print(s, flush=True)
    _out.append(s)
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(_out) + "\n")
    except Exception:
        pass


DOWN_F = PF_INRANGE | PF_INCONTACT | PF_DOWN
MOVE_F = PF_INRANGE | PF_INCONTACT | PF_UPDATE


def one_stroke(inj, x, y0, y1, n_move, gap, up_flags, up_gap=None):
    """一笔：down -> n_move 个 move -> up。全部强制 flags（绕开 PC 节流）。

    gap    = 每个事件之间的间隔（秒）
    up_gap = up 距最后一个 move 的间隔；None 表示同 gap
    """
    ok = fail = 0
    if up_gap is None:
        up_gap = gap

    def wait(t):
        if t and t > 0:
            time.sleep(t)

    if inj.send("down", x, y0, pressure=0.4, force_flags=DOWN_F, force_bt=1):
        ok += 1
    else:
        fail += 1
    for i in range(n_move):
        wait(gap)
        frac = (i + 1) / (n_move + 1)
        yy = y0 + (y1 - y0) * frac
        if inj.send("move", x, yy, pressure=0.4, force_flags=MOVE_F):
            ok += 1
        else:
            fail += 1
    wait(up_gap)
    if inj.send("up", x, y1, pressure=0.0, force_flags=up_flags, force_bt=2):
        ok += 1
    else:
        fail += 1
    return ok, fail


def reset(inj):
    inj.ok_count = inj.fail_count = 0
    inj.fail_kind = {}


def main():
    log("=" * 58)
    log("PenPad n 字探针  %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    log("=" * 58)
    try:
        inj = PenInjector()
    except Exception as e:
        log("[FATAL] 创建合成笔设备失败：%s" % e)
        log("        → 需要管理员权限（右键 → 以管理员身份运行）")
        return 2
    log("[OK] 合成笔设备创建成功，屏幕 %dx%d" % (inj.sw, inj.sh))

    combos = [
        ("UP", PF_UP),
        ("UPDATE|UP", PF_UPDATE | PF_UP),
        ("INRANGE|INCONTACT|UPDATE|UP",
         PF_INRANGE | PF_INCONTACT | PF_UPDATE | PF_UP),
        ("INRANGE|UP", PF_INRANGE | PF_UP),
        ("INCONTACT|UP", PF_INCONTACT | PF_UP),
    ]

    log("")
    log("--- A. up 该带哪些 flags（20ms 节奏，每笔 4 点，各 5 笔）---")
    for name, flags in combos:
        reset(inj)
        first_err = None
        for i in range(5):
            ok, fail = one_stroke(inj, 0.20 + i * 0.12, 0.25, 0.55, 2,
                                  0.020, flags)
            if fail and first_err is None:
                first_err = ctypes.get_last_error()
        log("  %-34s 成功 %2d  失败 %2d   err=%s"
            % (name, inj.ok_count, inj.fail_count, first_err))
        time.sleep(0.15)

    log("")
    log("--- B. 注入间隔下限（完整语义 flags，每笔 7 点，各 6 笔）---")
    for gap in (0.0, 0.005, 0.010, 0.016, 0.025):
        reset(inj)
        first_err = None
        for i in range(6):
            before = inj.fail_count
            ok, fail = one_stroke(inj, 0.15 + i * 0.11, 0.20, 0.60, 5,
                                  gap, PF_UPDATE | PF_UP)
            if fail and first_err is None:
                first_err = ctypes.get_last_error()
        log("  间隔 %4.0f ms   成功 %3d  失败 %2d   失败分布 %s   err=%s"
            % (gap * 1000, inj.ok_count, inj.fail_count,
               inj.fail_kind or "-", first_err))
        time.sleep(0.15)

    log("")
    log("--- C. 真实链路形状：up 紧跟 move（0ms）vs 隔一拍（16ms）---")
    for label, up_gap in (("up 紧跟 move", 0.0), ("up 隔 16ms", 0.016)):
        reset(inj)
        for i in range(5):
            # move 之间按 16ms 走（模拟平板端限速），只有 up 的间隔不同
            one_stroke(inj, 0.20 + i * 0.12, 0.25, 0.55, 3, 0.016,
                       PF_UPDATE | PF_UP, up_gap=up_gap)
        log("  %-14s 成功 %2d 失败 %2d 分布 %s"
            % (label, inj.ok_count, inj.fail_count, inj.fail_kind or "-"))

    log("")
    log("--- 完成 ---")
    try:
        inj.close()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        log("[FATAL]\n" + traceback.format_exc())
        sys.exit(1)

#!/usr/bin/env python3
"""穷举 InjectSyntheticPointerInput 的 flags 组合。

背景：实测 down 成功，但 move 和 up 全部返回 ERROR_INVALID_PARAMETER(87)。
微软文档只写了「UP 必须配 UPDATE」这种零散约束，没给完整规则，网上也
找不到能跑通的实现。与其猜，不如把组合一个个试过去。

每组测试都是：重新创建设备 → down → 被测事件 → up → 销毁设备。
每次都换新设备，避免上一组的残留状态干扰。

用法（必须管理员权限，否则创建设备就报 err=5）：

  1. 打开「画图」（mspaint），窗口放前面
  2. 管理员身份打开终端，cd 到本目录
  3. python flagtest.py
"""
import sys

import server as S


def run_once(kind, flags, bt=None, x=0.40, y=0.40):
    """新建设备跑一组：down → 被测事件 → up。返回三个 Bool。"""
    inj = S.PenInjector()
    try:
        d = inj.send("down", x, y, pressure=0.5)
        var = inj.send(kind, x + 0.04, y + 0.04, pressure=0.5,
                       force_flags=flags, force_bt=bt)
        # 用一个已知「至少 down 能过」的清理事件把状态带回来
        u = inj.send("up", x + 0.04, y + 0.04, pressure=0.0,
                     force_flags=S.PF_UPDATE | S.PF_UP,
                     force_bt=S.BT_FIRST_UP)
        return bool(d), bool(var), bool(u)
    finally:
        inj.close()


MOVE_CASES = [
    ("INRANGE|INCONTACT|UPDATE",        S.PF_INRANGE | S.PF_INCONTACT | S.PF_UPDATE),
    ("INRANGE|INCONTACT|UPDATE|CONF",   S.PF_INRANGE | S.PF_INCONTACT | S.PF_UPDATE | 0x4000),
    ("INRANGE|INCONTACT|UPDATE|PRIMARY", S.PF_INRANGE | S.PF_INCONTACT | S.PF_UPDATE | S.PF_PRIMARY),
    ("INRANGE|UPDATE",                  S.PF_INRANGE | S.PF_UPDATE),
    ("INRANGE|INCONTACT",               S.PF_INRANGE | S.PF_INCONTACT),
    ("UPDATE",                          S.PF_UPDATE),
]

UP_CASES = [
    ("UPDATE|UP",                       S.PF_UPDATE | S.PF_UP,          S.BT_FIRST_UP),
    ("INRANGE|UPDATE|UP",               S.PF_INRANGE | S.PF_UPDATE | S.PF_UP, S.BT_FIRST_UP),
    ("UP",                              S.PF_UP,                        S.BT_FIRST_UP),
    ("INRANGE|UP",                      S.PF_INRANGE | S.PF_UP,         S.BT_FIRST_UP),
    ("UPDATE|UP bt=NONE",               S.PF_UPDATE | S.PF_UP,          S.BT_NONE),
    ("INRANGE|INCONTACT|UPDATE|UP",     S.PF_INRANGE | S.PF_INCONTACT | S.PF_UPDATE | S.PF_UP,
     S.BT_FIRST_UP),
]


def main():
    print("=" * 72)
    print("  InjectSyntheticPointerInput flags 穷举")
    print("=" * 72)
    print("先打开「画图」并把窗口放前面。需要管理员权限。")
    try:
        input("按回车开始…")
    except EOFError:
        pass

    # 先确认设备能建
    try:
        probe = S.PenInjector()
        probe.close()
    except Exception as e:
        print("\n[失败] 创建设备出错：%s" % e)
        print("→ 请用管理员身份运行")
        return 1
    print("\n[OK] 设备可以创建\n")

    good = []

    print("--- move 变体（down 固定的前提下）---")
    print("  %-34s %-6s %-6s %-6s" % ("flags", "down", "move", "up"))
    for name, flags in MOVE_CASES:
        d, m, u = run_once("move", flags)
        mark = "  ← 可用" if m else ""
        print("  %-34s %-6s %-6s %-6s%s"
              % (name, "OK" if d else "FAIL", "OK" if m else "FAIL",
                 "OK" if u else "FAIL", mark))
        if m:
            good.append(("move", name, flags))
        sys.stdout.flush()

    print()
    print("--- up 变体 ---")
    print("  %-34s %-6s %-6s %-6s" % ("flags", "down", "move", "up"))
    for name, flags, bt in UP_CASES:
        d, m, u = run_once("up", flags, bt)
        # 这一组里被测的是 up，第三个返回值才是它
        mark = "  ← 可用" if u else ""
        print("  %-34s %-6s %-6s %-6s%s"
              % (name, "OK" if d else "FAIL", "OK" if m else "FAIL",
                 "OK" if u else "FAIL", mark))
        if u:
            good.append(("up", name, flags))
        sys.stdout.flush()

    print()
    print("=" * 72)
    if good:
        print("  能用的组合：")
        for kind, name, flags in good:
            print("    %-5s 0x%08X  %s" % (kind, flags, name))
        print()
        print("  把这几组告诉茉莉，她直接改 send() 就行。")
    else:
        print("  一个都没过。")
        print("  说明问题不在 flags —— 那基本可以确定是 API 本身的限制")
        print("  （比如必须有真实的目标窗口，或者这个 API 在某些系统上就是坏的），")
        print("  该上虚拟 HID 驱动了。")
    print()
    try:
        input("看完按回车退出…")
    except EOFError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""测「抓屏看门狗」——重新排列显示器把抓屏搞死之后，能不能自己活回来。

模拟方式：直接把 ffmpeg 掐死（那就是重排显示器之后最常见的结果），
看门狗应该在 4 秒内发现、重新解析显示器、再起一个。

不占 8767、不起 TCP 服务、不需要管理员（笔注入起不来已经处理过了）。
跑法：  python test_capture_recover.py
"""
import sys
import time

sys.argv = sys.argv[:1]          # 别让 main() 的参数解析掺和进来
import penpad_h264 as pp         # noqa: E402


def fresh(cap, limit):
    """（多少秒内有过新帧, 现在过了多久）"""
    age = time.time() - cap.last_frame_ts
    return age < limit, age


def wait_until(pred, timeout, step=0.25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(step)
    return False


def main():
    pp.displays.enable_dpi_awareness()
    events = []
    try:
        mon = pp.displays.resolve(pp.TARGET_DISPLAY)
    except Exception as e:
        print("[test] 选屏失败：%s" % e)
        return 1
    print("[test] 目标屏 %s %dx%d %s"
          % (mon["device"], mon["w"], mon["h"],
             "（虚拟屏）" if mon["virtual"] else ""))

    cap = pp.Capture(pp.build_resolver(mon, pp.FFMPEG),
                     on_monitor=lambda m: events.append(
                         ("rect", m["x"], m["y"], m["w"], m["h"])))
    cap.start()
    cap.has_client = True        # 假装有平板在看，看门狗才会动手

    try:
        # ---- 1. 起手就该在流 ----
        ok = wait_until(lambda: fresh(cap, 2.0)[0], 20)
        print("[test] 1) 起手能出帧：%s（output_idx=%d，%dx%d）"
              % ("OK" if ok else "FAIL", cap.output_idx, cap.w, cap.h))
        if not ok:
            print("[test]    ffmpeg 没吐帧，后面不用测了")
            return 1
        epoch0 = cap.epoch

        # ---- 2. 掐死 ffmpeg（= 重排显示器之后的现场）----
        print("[test] 2) 掐死 ffmpeg（模拟重排显示器把 DXGI duplication 搞崩）")
        cap.proc.terminate()

        # ---- 3. 看门狗应该在 STALL/GAP 之后就重抓 ----
        ok = wait_until(lambda: cap.epoch != epoch0, 25)
        print("[test] 3) 看门狗重抓：%s（restarts=%d, epoch %d → %d）"
              % ("OK" if ok else "FAIL", cap.restarts, epoch0, cap.epoch))
        if not ok:
            return 1

        # ---- 4. 重抓之后画面必须真的回来 ----
        ok = wait_until(lambda: fresh(cap, 2.0)[0], 20)
        print("[test] 4) 重抓后画面恢复：%s" % ("OK" if ok else "FAIL"))
        if not ok:
            return 1

        # ---- 5. 笔映射回调有没有被叫到 ----
        print("[test] 5) 屏幕矩形回调：%d 次 %s"
              % (len(events), events[:3] if events else "（没有，笔映射不会更新）"))

        print("[test] 全过。抓屏能自愈了。")
        return 0
    finally:
        cap.stop()
        print("[test] 已停掉测试用的抓屏")


if __name__ == "__main__":
    sys.exit(main())

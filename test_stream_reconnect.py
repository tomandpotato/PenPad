#!/usr/bin/env python3
"""端到端测「抓屏重抓 → 踢客户端 → 平板重连拿到新参数」。

占的是 8768，不碰正在用的 8767；不需要管理员。
跑法：  python test_stream_reconnect.py
"""
import socket
import struct
import sys
import threading
import time

sys.argv = sys.argv[:1]
import penpad_h264 as pp         # noqa: E402

PORT = 8768


def read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("对端关了")
        buf += chunk
    return buf


def read_header(sock):
    hdr = read_exact(sock, 16)
    magic, ver, w, h, fps, codec = struct.unpack(">4sHHHHB3x", hdr)
    n = struct.unpack(">I", read_exact(sock, 4))[0]
    sps = read_exact(sock, n)
    n = struct.unpack(">I", read_exact(sock, 4))[0]
    pps = read_exact(sock, n)
    return dict(magic=magic, ver=ver, w=w, h=h, fps=fps, codec=codec,
                sps=len(sps), pps=len(pps))


def read_one_frame(sock):
    n = struct.unpack(">I", read_exact(sock, 4))[0]
    read_exact(sock, 12)                 # pts(8) + flags(1) + rsv(3)
    read_exact(sock, n)


def count_frames(sock, seconds, first_timeout=5.0):
    """数 seconds 秒内收到多少完整帧（首帧单独给 first_timeout）。"""
    sock.settimeout(first_timeout)
    try:
        read_one_frame(sock)
    except (socket.timeout, ConnectionError, OSError) as e:
        return 0, "首帧都没来（%s）" % type(e).__name__
    frames = 1
    end = time.time() + seconds
    sock.settimeout(1.0)
    while time.time() < end:
        try:
            read_one_frame(sock)
            frames += 1
        except (socket.timeout, ConnectionError, OSError):
            return frames, "中途断了"
    return frames, "正常"


def main():
    pp.PORT = PORT
    pp.displays.enable_dpi_awareness()
    mon = pp.displays.resolve(pp.TARGET_DISPLAY)
    print("[test] 抓 %s %dx%d @ %d" % (mon["device"], mon["w"], mon["h"], PORT))

    cap = pp.Capture(pp.build_resolver(mon, pp.FFMPEG))
    cap.start()
    srv = pp.Server(cap, None, None)
    threading.Thread(target=srv.run, daemon=True).start()
    time.sleep(1.0)

    try:
        # ---- 1. 正常连一次 ----
        s = socket.create_connection(("127.0.0.1", PORT), 10)
        info = read_header(s)
        print("[test] 1) 头：%r %dx%d fps=%d codec=%d SPS=%dB PPS=%dB"
              % (info["magic"], info["w"], info["h"], info["fps"],
                 info["codec"], info["sps"], info["pps"]))
        frames, why = count_frames(s, 2.0)
        print("[test] 2) 2 秒收到 %d 帧（%s）" % (frames, why))
        if frames < 30:
            print("[test] 帧太少，判 FAIL")
            return 1

        # ---- 2. 强制重抓（等价于看门狗重开 ffmpeg）----
        epoch0 = cap.epoch
        print("[test] 3) 强制重抓一次")
        cap._recover("测试用：模拟重排显示器后的重开")

        # ---- 3. 旧连接必须被踢掉 ----
        s.settimeout(20)
        try:
            while True:
                n = struct.unpack(">I", read_exact(s, 4))[0]
                read_exact(s, n + 12)
        except (ConnectionError, OSError):
            print("[test] 4) 旧连接已被服务端断开：OK")
        finally:
            s.close()

        # ---- 4. 重连拿到的必须还是对的头（分辨率+参数集）----
        s2 = socket.create_connection(("127.0.0.1", PORT), 10)
        info2 = read_header(s2)
        same = (info2["w"], info2["h"]) == (info["w"], info["h"])
        print("[test] 5) 重连：%dx%d SPS=%dB PPS=%dB（分辨率%s，epoch %d → %d）"
              % (info2["w"], info2["h"], info2["sps"], info2["pps"],
                 "一致" if same else "变了", epoch0, cap.epoch))
        frames2, why2 = count_frames(s2, 2.0)
        print("[test] 6) 重连后 2 秒收到 %d 帧（%s）" % (frames2, why2))
        s2.close()
        ok = same and frames2 >= 30 and cap.epoch != epoch0
        print("[test] %s" % ("全过" if ok else "FAIL"))
        return 0 if ok else 1
    finally:
        cap.stop()
        print("[test] 已停掉测试服务")


if __name__ == "__main__":
    sys.exit(main())

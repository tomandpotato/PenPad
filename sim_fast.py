#!/usr/bin/env python3
"""模拟一个「快速甩笔」的平板客户端，连本机 PenPad 服务打笔。

这不是画图工具，是用来复现 n 字的事件流：
  - 每笔 down 之后 6 个 move，间隔 16ms（平板端源头限速后的节奏）
  - up **紧跟**最后一个 move（0ms）—— 真实平板就是这样，因此旧版
    PC 端节流会把每一个 up 静默吞掉
  - 笔与笔之间 0ms（甩笔时抬笔就立刻落下）

用法：
    python sim_fast.py            # 默认连 127.0.0.1:8767
    python sim_fast.py --strokes 8 --gap-ms 16
"""
import argparse
import socket
import struct
import sys
import threading
import time

PORT = 8767


def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        d = s.recv(n - len(buf))
        if not d:
            raise ConnectionError("server closed")
        buf += d
    return buf


def ev(t, x, y, p=0.5, tx=0.0, ty=0.0, buttons=0):
    return struct.pack(">BfffffI", t, x, y, p, tx, ty, buttons)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--strokes", type=int, default=5)
    ap.add_argument("--moves", type=int, default=6)
    ap.add_argument("--gap-ms", type=float, default=16.0,
                    help="move 之间的间隔，模拟平板端限速后的节奏")
    ap.add_argument("--between-ms", type=float, default=0.0,
                    help="笔与笔之间的间隔，0 = 甩笔（最狠）")
    args = ap.parse_args()

    s = socket.create_connection((args.host, args.port), timeout=10)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    hdr = recv_exact(s, 16)
    magic, ver, w, h, fps, codec = struct.unpack(">4sHHHHB3x", hdr)
    sps_len = struct.unpack(">I", recv_exact(s, 4))[0]
    recv_exact(s, sps_len)
    pps_len = struct.unpack(">I", recv_exact(s, 4))[0]
    recv_exact(s, pps_len)
    print("handshake ok: %s v%d %dx%d@%d codec=%d"
          % (magic.decode(errors="replace"), ver, w, h, fps, codec))

    # 把视频流读掉，不然 socket 缓冲满了服务端推流会卡
    def drain():
        try:
            while True:
                if not s.recv(65536):
                    break
        except Exception:
            pass

    threading.Thread(target=drain, daemon=True).start()
    time.sleep(0.6)

    total = 0
    t0 = time.perf_counter()
    for i in range(args.strokes):
        x = 0.15 + (i % 5) * 0.14
        y0 = 0.20 + (i // 5) * 0.25
        y1 = y0 + 0.35
        s.sendall(ev(1, x, y0, 0.5))
        total += 1
        for k in range(args.moves):
            time.sleep(args.gap_ms / 1000.0)
            frac = (k + 1) / (args.moves + 1)
            s.sendall(ev(2, x, y0 + (y1 - y0) * frac, 0.5))
            total += 1
        # up 紧跟最后一个 move，不再等
        s.sendall(ev(3, x, y1, 0.0))
        total += 1
        if args.between_ms > 0:
            time.sleep(args.between_ms / 1000.0)

    dt = time.perf_counter() - t0
    print("sent %d events in %.2fs (%.0f ev/s)" % (total, dt, total / dt))
    time.sleep(1.5)
    try:
        s.close()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("[ERR]", e)
        sys.exit(1)

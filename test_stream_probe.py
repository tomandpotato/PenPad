#!/usr/bin/env python3
"""不用平板，直接从电脑这一端验证「整条推流链路」。

用途：验证 P3 的「加密通道里跑满帧」这一项——没有平板时，用这个脚本冒充
客户端连 127.0.0.1:8767，量帧率/码率，并核对证书指纹。

    python test_stream_probe.py            # TLS
    python test_stream_probe.py --plain    # 明文（模拟 adb reverse 的旧平板）

两种模式都按真实协议走：16 字节头 → 4+SPS → 4+PPS → 每帧 16 字节头 + AU。
这不是单元测试，是端到端探针，退出码 0 = 链路通且收到了帧。

需要 PenPad 服务已经在跑（python penpad_h264.py）。
"""
import hashlib
import socket
import ssl
import struct
import sys
import time

HOST, PORT = "127.0.0.1", 8767
READ_SECONDS = 3.0


def recvn(sock, n):
    buf = b""
    while len(buf) < n:
        b = sock.recv(n - len(buf))
        if not b:
            raise EOFError("对端提前关闭")
        buf += b
    return buf


def main():
    plain = "--plain" in sys.argv
    t0 = time.time()
    raw = socket.create_connection((HOST, PORT), timeout=20)

    if plain:
        sock = raw
        print("transport  plaintext")
    else:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        sock = ctx.wrap_socket(raw, server_hostname="penpad")
        print("transport  %s, handshake %.1f ms"
              % (sock.version(), (time.time() - t0) * 1000))
        fp = hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest().upper()
        print("peer       " + ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)))

    hdr = recvn(sock, 16)
    tag, ver, w, h, fps, codec = struct.unpack(">4sHHHHB", hdr[:13])
    print("header     %s v%d %dx%d @%dfps codec=%d" % (tag, ver, w, h, fps, codec))

    n = struct.unpack(">I", recvn(sock, 4))[0]
    sps = recvn(sock, n)
    pps = recvn(sock, struct.unpack(">I", recvn(sock, 4))[0])
    print("sps/pps    %d + %d bytes (%.2f s)" % (len(sps), len(pps), time.time() - t0))

    sock.settimeout(READ_SECONDS + 2.0)
    total = frames = 0
    t1 = time.time()
    keyframes = 0
    while time.time() - t1 < READ_SECONDS:
        ln, pts, flags = struct.unpack(">IqB3x", recvn(sock, 16))
        au = recvn(sock, ln)
        total += len(au)
        frames += 1
        keyframes += 1 if flags & 1 else 0
    dt = time.time() - t1
    sock.close()

    mbps = total * 8 / dt / 1e6
    print("frames     %d in %.2f s = %.1f fps, %.1f Mbps, IDR %d"
          % (frames, dt, frames / dt, mbps, keyframes))

    ok = frames > 0 and len(sps) > 0
    print("RESULT     " + ("PASS" if ok else "FAIL (没有收到帧)"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

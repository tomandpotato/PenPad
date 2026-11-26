"""隔离测试：PC 端连续发 3.11MB 常量块（不抓屏、不转换），看平板能收多快。

如果这个也只能到 45MB/s，说明瓶颈在 adb reverse 对 App 连接的转发，
跟抓屏/转换/GL 全都没关系。
"""
import socket
import struct
import threading
import time

PORT = 8767
FRAME_BYTES = 1920 * 1080 * 3 // 2
payload = b'\x5a' * FRAME_BYTES

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(('0.0.0.0', PORT))
srv.listen(1)
print('[bench] listening on %d, sending %d B/frame' % (PORT, FRAME_BYTES), flush=True)

conn, addr = srv.accept()
conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
print('[bench] client %s' % (addr,), flush=True)

sent = 0
t0 = time.time()
try:
    while True:
        conn.sendall(payload)
        sent += len(payload)
        now = time.time()
        if now - t0 >= 2.0:
            mb = sent / 1024 / 1024
            print('[bench] %.1f MB/s, %.1f frames/s'
                  % (mb / (now - t0), sent / FRAME_BYTES / (now - t0)), flush=True)
            sent = 0
            t0 = now
except Exception as e:
    print('[bench] stopped: %s' % e, flush=True)
finally:
    try:
        conn.close()
    except Exception:
        pass

"""测 adb reverse 的下行吞吐：PC 发数据，平板 nc 收（丢弃）。

画面走的就是这个方向，所以这个数字才决定原始帧方案可不可行。
"""
import socket
import time

payload = b'\x5a' * (1024 * 1024)  # 1MB 块

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(('127.0.0.1', 9101))
srv.listen(1)
print('listening on 9101', flush=True)

conn, addr = srv.accept()
conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
print('accepted', addr, flush=True)

total = 0
t0 = time.time()
while time.time() - t0 < 4.0:
    conn.sendall(payload)
    total += len(payload)
dt = max(time.time() - t0, 0.001)
mb = total / 1024.0 / 1024.0
print('sent %.1f MB in %.2fs -> %.1f MB/s' % (mb, dt, mb / dt), flush=True)
conn.close()
srv.close()

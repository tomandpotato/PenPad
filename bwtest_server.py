"""测 adb reverse 的 TCP 吞吐：PC 当 server，平板 nc 灌数据。"""
import socket
import time

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(('127.0.0.1', 9100))
srv.listen(1)
print('listening on 9100', flush=True)

conn, addr = srv.accept()
conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
print('accepted', addr, flush=True)

total = 0
t0 = time.time()
while time.time() - t0 < 4.0:
    data = conn.recv(1 << 20)
    if not data:
        break
    total += len(data)
dt = max(time.time() - t0, 0.001)
mb = total / 1024.0 / 1024.0
print('received %.1f MB in %.2fs -> %.1f MB/s' % (mb, dt, mb / dt), flush=True)
conn.close()
srv.close()

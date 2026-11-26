#!/usr/bin/env python3
"""PenPad 原始帧版：不编码、不解码，直接传 YUV420。

链路：
    dxcam(DXGI) -> numpy -> cv2 RGB->I420 -> TCP -> 平板 GL 直接上屏

省掉 H.264 编码(~8ms) + 解码(~8ms)。

带宽实测：adb reverse 下行 317 MB/s。
1080p60 I420 = 3.11 MB/帧 * 60 = 187 MB/s，占 59%。
（120fps 需要 373 MB/s，超了，所以定 60。）

协议：每个 "帧" 就是 FRAME_BYTES 字节裸 I420，没有头。
平板端按固定长度读即可。
"""
import os
import socket
import sys
import threading
import time

import cv2
import dxcam

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# ---------- 配置 ----------
PORT = 8767
FPS = 60
W = 1920
H = 1080
FRAME_BYTES = W * H * 3 // 2   # I420: Y + U/4 + V/4
OUTPUT_IDX = 0                  # 副屏时改这里（虚拟屏索引）

from server import PenInjector  # noqa: E402


class RawCapture:
    """单线程流水线：抓屏 -> 转 I420 -> 直接交给调用方发送。

    早先是「抓屏线程 + 发送线程」两个线程，PC 端抓屏显示 177MB/s，
    但平板只能收到 45MB/s。同样的 sendall(3.11MB)，纯发送测试能到
    359MB/s，说明瓶颈在跨线程：Python 的 GIL 让 cv2 转换和 socket
    发送互相卡。改成单线程串行后没有这个问题。
    """

    def __init__(self, output_idx=OUTPUT_IDX):
        self.cam = dxcam.create(output_idx=output_idx)
        if self.cam is None:
            raise RuntimeError('dxcam.create failed')
        self.cam.start(target_fps=FPS, video_mode=True)
        self.frames = 0
        self.bytes = 0
        self.t0 = time.time()
        self.fps = 0.0
        self.mbs = 0.0

    def next_frame(self, timeout=1.0):
        """抓一帧、转 I420、返回 bytes。没有新帧返回 None。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            f = self.cam.get_latest_frame()
            if f is None:
                time.sleep(0.001)
                continue
            yuv = cv2.cvtColor(f, cv2.COLOR_RGB2YUV_I420)
            data = yuv.tobytes()
            self.frames += 1
            self.bytes += len(data)
            now = time.time()
            if now - self.t0 >= 2.0:
                dt = now - self.t0
                self.fps = self.frames / dt
                self.mbs = (self.bytes / 1024 / 1024) / dt
                self.frames = 0
                self.bytes = 0
                self.t0 = now
            return data
        return None

    def stop(self):
        try:
            self.cam.stop()
        except Exception:
            pass


class Server:
    def __init__(self, cap, injector):
        self.cap = cap
        self.injector = injector

    def run(self):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('0.0.0.0', PORT))
        srv.listen(1)
        print('[tcp] listening on %d (raw I420 %dx%d@%d)' % (PORT, W, H, FPS), flush=True)

        while True:
            conn, addr = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            print('[tcp] client %s' % (addr,), flush=True)
            threading.Thread(target=self._input_loop, args=(conn,), daemon=True).start()
            try:
                while True:
                    # 单线程：抓 -> 转 -> 发，没有跨线程 GIL 竞争
                    data = self.cap.next_frame()
                    if data is None:
                        continue
                    conn.sendall(data)
            except Exception as e:
                print('[tcp] send stopped: %s' % e, flush=True)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def _input_loop(self, conn):
        buf = b''
        while True:
            try:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while len(buf) >= 25:
                    msg, buf = buf[:25], buf[25:]
                    self._dispatch(msg)
            except Exception:
                break
        print('[tcp] input loop ended', flush=True)

    def _dispatch(self, msg):
        import struct
        t = msg[0]
        x, y, p, tx, ty = struct.unpack('>fffff', msg[1:21])
        buttons = struct.unpack('>I', msg[21:25])[0]
        kind = {1: 'down', 2: 'move', 3: 'up', 4: 'cancel'}.get(t)
        if not kind or self.injector is None:
            return
        self.injector.send(kind, x, y, pressure=p, tilt_x=int(tx),
                           tilt_y=int(ty), buttons=buttons)


def main():
    try:
        injector = PenInjector()
        print('[inject] PT_PEN 就绪 %dx%d' % (injector.tw, injector.th), flush=True)
    except Exception as e:
        injector = None
        print('[inject] 笔注入不可用（画面照常）：%s' % e, flush=True)

    cap = RawCapture()
    print('[cap] dxcam ready, %dx%d@%d, %.1f MB/frame'
          % (W, H, FPS, FRAME_BYTES / 1024 / 1024), flush=True)

    threading.Thread(target=lambda: [print('[cap] %.1f fps, %.1f MB/s'
                                          % (cap.fps, cap.mbs), flush=True) or time.sleep(3)
                                     for _ in iter(int, 1)], daemon=True).start()

    Server(cap, injector).run()


if __name__ == '__main__':
    main()

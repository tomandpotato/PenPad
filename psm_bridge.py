"""PenPad → Wintab 专用通道（PSM 协议客户端）

原理
----
CSP 这类只认 Wintab 的画图软件，会去自己的目录加载 `wintab32.dll`。
我们把 pain-studio-mask 的 wintab32.dll 放到 CSP 旁边，它会在
127.0.0.1:40302 上监听，等一个「数位板数据源」连进来。

这个文件就是那个数据源：把平板的笔事件按 PSM 协议发过去。

    平板笔 → server.py → psm_bridge.py ──TCP 40302──→ wintab32.dll（在 CSP 进程里）
                                                        └→ CSP 以为插了一块数位板

协议：4 字节大端长度 + UTF-8 JSON，字段是 PSM 的 serde 结构。
设备坐标是「平板上的一点」的归一化位置，和屏幕分辨率无关；
画到哪里由 CSP 自己按上下文映射。

依赖：无（标准库）
"""

import json
import os
import queue
import socket
import struct
import threading
import time

# ---------------------------------------------------------------- 协议常量
PSM_HOST = "127.0.0.1"
PSM_PORT = 40302
PROTOCOL_VERSION = 2

# 虚拟数位板的原生坐标范围，默认和 psm.json 里的一致。
# 真正的值从 wintab/psm.json 读——它和装进画图软件目录的那份是同一个文件。
DEFAULT_MAX_X = 1920000
DEFAULT_MAX_Y = 1080000
PRESSURE_MAX = 32767

HERE = os.path.dirname(os.path.abspath(__file__))
PSM_JSON = os.path.join(HERE, "wintab", "psm.json")


def load_extents():
    """读 psm.json 的 in_ext_x / in_ext_y（设备坐标范围）。"""
    try:
        with open(PSM_JSON, "r", encoding="utf-8") as f:
            preset = json.load(f)["preset"]
        return abs(int(preset["in_ext_x"])), abs(int(preset["in_ext_y"]))
    except Exception:
        return DEFAULT_MAX_X, DEFAULT_MAX_Y

# 浏览器 e.buttons 的位和 Wintab pkButtons 的位刚好一样：
# 1=笔尖，2=笔尾/侧键，4=另一个侧键
BUTTON_TIP = 0x0001


class PsmBridge:
    """把笔事件发到一个 PSM 服务端（wintab32.dll）。

    连接不上就慢慢重连——CSP 没开的时候它本来就不在监听。
    事件进队列，由后台线程发，绝不阻塞 WebSocket。
    """

    def __init__(self, host=PSM_HOST, port=PSM_PORT, name="PenPad"):
        self.host = host
        self.port = port
        self.name = name
        self.dev_max_x, self.dev_max_y = load_extents()

        self._q = queue.Queue(maxsize=2048)
        self._sock = None
        self._connected = False
        self._stop = threading.Event()
        self._thread = None

        # 给状态栏看的计数
        self.sent = 0
        self.dropped = 0
        self.connected_ever = False
        self.last_error = ""

    # ------------------------------------------------------------ 生命周期
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._worker, name="psm-bridge", daemon=True
        )
        self._thread.start()

    def stop(self):
        self._stop.set()
        try:
            self._close()
        except Exception:
            pass

    @property
    def connected(self):
        return self._connected

    # ------------------------------------------------------------ 对外接口
    def send(self, kind, nx, ny, pressure=0.0, buttons=0):
        """kind: down / move / up / cancel。坐标是 0..1 归一化。"""
        try:
            self._q.put_nowait((kind, float(nx), float(ny),
                                float(pressure), int(buttons)))
        except queue.Full:
            # 迟到的笔迹比丢掉的更没用，直接丢最老的
            try:
                self._q.get_nowait()
                self._q.put_nowait((kind, float(nx), float(ny),
                                    float(pressure), int(buttons)))
            except Exception:
                pass
            self.dropped += 1

    # ------------------------------------------------------------ 内部
    def _close(self):
        s, self._sock = self._sock, None
        self._connected = False
        if s:
            try:
                s.close()
            except Exception:
                pass

    def _connect(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.0)
        try:
            s.connect((self.host, self.port))
        except Exception as e:
            s.close()
            self.last_error = str(e)
            return None
        try:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        s.settimeout(None)
        try:
            self._send_raw(s, {"type": "Hi", "name": self.name})
        except Exception:
            s.close()
            return None
        self._sock = s
        self._connected = True
        self.connected_ever = True
        print("[psm] 已连上 Wintab 通道 %s:%d" % (self.host, self.port),
              flush=True)
        return s

    @staticmethod
    def _send_raw(sock, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        sock.sendall(struct.pack(">I", len(data)) + data)

    def _device_xy(self, nx, ny):
        x = int(round(max(0.0, min(1.0, nx)) * (self.dev_max_x - 1)))
        y = int(round(max(0.0, min(1.0, ny)) * (self.dev_max_y - 1)))
        return x, y

    def _event(self, kind, nx, ny, pressure, buttons):
        x, y = self._device_xy(nx, ny)
        if kind in ("up", "cancel"):
            buttons = 0
            pressure = 0.0
        npr = int(round(max(0.0, min(1.0, pressure)) * PRESSURE_MAX))
        return {
            "type": "TabletEvent",
            "status": 0,
            "buttons": buttons,
            "x": x,
            "y": y,
            "z": 0,
            "normal_pressure": npr,
            "tangential_pressure": 0,
        }

    def _worker(self):
        last_attempt = 0.0
        in_range = False

        while not self._stop.is_set():
            if self._sock is None:
                now = time.time()
                if now - last_attempt < 0.5:
                    time.sleep(0.02)
                    continue
                last_attempt = now
                if self._connect() is None:
                    time.sleep(0.3)
                    continue
                in_range = False

            try:
                item = self._q.get(timeout=0.1)
            except queue.Empty:
                continue

            kind = item[0]
            sock = self._sock
            if sock is None:
                continue
            try:
                if kind == "down" and not in_range:
                    self._send_raw(sock, {"type": "Proximity", "value": True})
                    in_range = True

                self._send_raw(sock, self._event(*item))
                self.sent += 1

                if kind in ("up", "cancel") and in_range:
                    # 让 up 那条先被处理，再报「笔离开感应区」
                    time.sleep(0.01)
                    try:
                        self._send_raw(sock,
                                       {"type": "Proximity", "value": False})
                    except Exception:
                        pass
                    in_range = False
            except Exception as e:
                if self._stop.is_set():
                    break
                self.last_error = str(e)
                print("[psm] 连接断了：%s（等 CSP 重开）" % e, flush=True)
                self._close()
                time.sleep(0.2)

    # ------------------------------------------------------------ 状态
    def status(self):
        sidecar = self._sock is not None
        return (
            "ON " if sidecar else ("… " if self.connected_ever else "off ")
        ) + ("%d 包" % self.sent if self.sent else "")

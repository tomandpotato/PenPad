#!/usr/bin/env python3
"""
PenPad — 把安卓平板当数位屏（USB 直连，无 WiFi）

链路：
    平板 Chrome  <--WebSocket(JPEG 帧)-->  PC 抓屏
                 --WebSocket(笔事件)-->   ┬ ctypes -> Windows Ink PT_PEN
                                          └ psm_bridge -> 虚拟 wintab32.dll（CSP 等只认 Wintab 的软件）

USB 通路靠 adb reverse：
    adb reverse tcp:8765 tcp:8765   (页面)
    adb reverse tcp:8766 tcp:8766   (WebSocket)

平板浏览器打开 http://localhost:8765 即可。
"""
import asyncio
import ctypes
import io
import json
import os
import queue
import signal
import socket
import sys
import threading
import time
import http.server

# --- 依赖从 vendor 目录加载 ---
HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor")
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

import mss
from PIL import Image

import websockets

import psm_bridge

PAGE_PORT = 8765
WS_PORT = 8766
CAPTURE_FPS = 60       # 抓屏线程上限（mss 单帧 ~17ms，够跑 60）
SCALE_STEP = 1         # 降采样步长：1 = 全分辨率，2 = 半分辨率
JPEG_QUALITY = 78

# ============================================================
#  第一部分：Windows Ink 笔注入 —— 已拆到 pen_injector.py
# ============================================================
# 拆出去是为了打包瘦身：server.py 头上挂着 mss / PIL / websockets / numpy，
# 而真正上线的 penpad_h264.py 只用 PenInjector 一个类，不该为它把 38MB 的
# 图像依赖链条拖进 exe。老的诊断脚本（pentest.py / probe_pen_inject.py 等）
# 继续 from server import PenInjector 也不受影响。
from pen_injector import *          # noqa: F401,F403
from pen_injector import PenInjector  # noqa: F401

# ============================================================
#  第二部分：抓屏
# ============================================================

frame_q: "queue.Queue[bytes]" = queue.Queue(maxsize=1)
raw_q: "queue.Queue" = queue.Queue(maxsize=1)
_stop = threading.Event()
_stats = {"fps": 0.0, "kb": 0.0, "mon": (0, 0)}


def capture_worker():
    """只负责抓屏，抓到就丢进 raw_q（满了丢旧的）。"""
    with mss.mss() as sct:
        mon = sct.monitors[1]
        _stats["mon"] = (mon["width"], mon["height"])
        print(
            "[capture] monitor %dx%d, 1/%d 降采样, 抓屏上限 %dfps"
            % (mon["width"], mon["height"], SCALE_STEP, CAPTURE_FPS),
            flush=True,
        )
        interval = 1.0 / CAPTURE_FPS
        while not _stop.is_set():
            t0 = time.time()
            try:
                raw = sct.grab(mon)
                try:
                    raw_q.get_nowait()
                except queue.Empty:
                    pass
                raw_q.put_nowait(raw)
            except Exception as e:
                print("[capture] error:", e, flush=True)
                time.sleep(0.2)
            dt = interval - (time.time() - t0)
            if dt > 0:
                time.sleep(dt)


def encode_worker():
    """降采样 + JPEG，和抓屏线程并行跑。"""
    import numpy as np

    last = time.time()
    n = 0
    while not _stop.is_set():
        try:
            raw = raw_q.get(timeout=1.0)
        except queue.Empty:
            continue
        try:
            # frombytes 在 C 层一步完成 BGRX -> RGB，比 numpy 转换快 ~9ms
            img = Image.frombytes(
                "RGB", (raw.width, raw.height), raw.bgra, "raw", "BGRX")
            if SCALE_STEP > 1:
                img = img.reduce(SCALE_STEP)   # 整数倍缩小，比 resize 快 8 倍
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=False)
            data = buf.getvalue()
            try:
                frame_q.get_nowait()
            except queue.Empty:
                pass
            frame_q.put_nowait(data)
            _stats["kb"] = len(data) / 1024.0
            n += 1
        except Exception as e:
            print("[encode] error:", e, flush=True)
            time.sleep(0.1)

        now = time.time()
        if now - last >= 2.0:
            _stats["fps"] = n / (now - last)
            print("[encode] %.1f fps, %.0f KB/frame"
                  % (_stats["fps"], _stats["kb"]), flush=True)
            n = 0
            last = now


# ============================================================
#  第三部分：WebSocket 服务
# ============================================================

clients = set()
injector: PenInjector = None
psm: psm_bridge.PsmBridge = None


async def ws_handler(ws):
    global injector
    clients.add(ws)
    peer = ws.remote_address
    print("[ws] client connected %s" % (peer,), flush=True)

    async def sender():
        loop = asyncio.get_running_loop()
        while True:
            try:
                data = await loop.run_in_executor(None, frame_q.get)
            except Exception:
                return
            if not clients:
                return
            try:
                await ws.send(data)
            except Exception:
                return

    send_task = asyncio.create_task(sender())
    try:
        async for msg in ws:
            try:
                ev = json.loads(msg)
            except Exception:
                continue
            if ev.get("t") == "hi":
                injector.refresh_screen()
                continue
            kind = ev.get("k")
            if kind not in ("down", "move", "up", "cancel"):
                continue
            if injector is None:
                pass
            else:
                injector.send(
                    kind,
                    float(ev.get("x", 0)),
                    float(ev.get("y", 0)),
                    pressure=float(ev.get("p", 0)),
                    tilt_x=int(ev.get("tx", 0)),
                    tilt_y=int(ev.get("ty", 0)),
                    buttons=int(ev.get("b", 0)),
                )
            # 第二条路：给只认 Wintab 的软件（CSP / SAI …）
            # 它连的是 CSP 进程里那块虚拟数位板，没开 CSP 时安静地重试。
            if psm is not None:
                psm.send(
                    kind,
                    float(ev.get("x", 0)),
                    float(ev.get("y", 0)),
                    pressure=float(ev.get("p", 0)),
                    buttons=int(ev.get("b", 0)),
                )
    except Exception:
        pass
    finally:
        send_task.cancel()
        clients.discard(ws)
        print("[ws] client gone %s" % (peer,), flush=True)


# ============================================================
#  第四部分：页面
# ============================================================

PAGE = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no,viewport-fit=cover">
<title>PenPad</title>
<link rel="manifest" href="/manifest.json">
<meta name="theme-color" content="#0b0b0c">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<style>
  html,body{margin:0;height:100%;background:#0b0b0c;overflow:hidden;
            -webkit-user-select:none;user-select:none;touch-action:none;
            font:12px/1.4 ui-monospace,monospace;color:#9aa}
  #stage{position:fixed;inset:0;display:flex;align-items:center;justify-content:center}
  canvas{display:block;max-width:100%;max-height:100%;touch-action:none;
         background:#000;box-shadow:0 0 0 1px #222}
  #hud{position:fixed;left:8px;top:8px;padding:6px 10px;border-radius:8px;
       background:rgba(0,0,0,.62);pointer-events:none;font-size:11px;line-height:1.6}
  #hud b{color:#7cf;font-weight:600}
  #hud .warn{color:#f96}
  #hud .ok{color:#7d7}
  #off{position:fixed;inset:0;display:none;align-items:center;justify-content:center;
       background:#111;color:#f66;font-size:16px;pointer-events:none}
</style>
</head>
<body>
<div id="stage"><canvas id="cv"></canvas></div>
<div id="hud">
  <div><b id="st">连接中…</b></div>
  <div>笔 <b id="pt">-</b> 压力 <b id="pr">-</b> 倾角 <b id="ti">-</b></div>
  <div>流 <b id="fps">-</b> fps / <b id="kb">-</b> KB·帧 &nbsp; 注入 <b id="inj">?</b></div>
</div>
<div id="off">断开</div>
<script>
const WS_URL = 'ws://' + location.hostname + ':__WS_PORT__';
const cv = document.getElementById('cv');
const ctx = cv.getContext('2d');
const $ = id => document.getElementById(id);

let ws = null, ready = false, pendingBmp = null, drawing = false;
let frameW = 0, frameH = 0, lastFpsT = 0, frames = 0, lastBytes = 0;

function connect(){
  ws = new WebSocket(WS_URL);
  ws.binaryType = 'blob';
  ws.onopen = () => {
    $('st').textContent = '已连上 USB 通道';
    $('st').className = 'ok';
    ws.send(JSON.stringify({t:'hi'}));
  };
  ws.onclose = () => {
    $('st').textContent = '断开，3 秒后重连';
    $('st').className = 'warn';
    setTimeout(connect, 3000);
  };
  ws.onerror = () => { try{ws.close()}catch(_){} };
  ws.onmessage = async (ev) => {
    if (typeof ev.data === 'string') return;
    lastBytes = ev.data.size;
    if (drawing) { pendingBmp = ev.data; return; }   // 上一帧还没画完就丢
    await drawFrame(ev.data);
  };
}

async function drawFrame(blob){
  drawing = true;
  try {
    const bmp = await createImageBitmap(blob);
    if (!frameW) {
      frameW = bmp.width; frameH = bmp.height;
      cv.width = frameW; cv.height = frameH;
    }
    ctx.drawImage(bmp, 0, 0);
    bmp.close && bmp.close();
    frames++;
  } catch(_) {}
  drawing = false;

  if (pendingBmp) { const b = pendingBmp; pendingBmp = null; drawFrame(b); }

  const now = performance.now();
  if (!lastFpsT) lastFpsT = now;
  if (now - lastFpsT > 1000) {
    $('fps').textContent = (frames * 1000 / (now - lastFpsT)).toFixed(0);
    $('kb').textContent = (lastBytes / 1024).toFixed(0);
    frames = 0; lastFpsT = now;
  }
}

// ---- 笔输入 ----
function mapXY(e){
  const r = cv.getBoundingClientRect();
  return {
    x: (e.clientX - r.left) / r.width,
    y: (e.clientY - r.top) / r.height
  };
}
function push(k, e){
  if (!ws || ws.readyState !== 1) return;
  const {x, y} = mapXY(e);
  ws.send(JSON.stringify({
    k, x: +x.toFixed(5), y: +y.toFixed(5),
    p: e.pressure || 0, tx: e.tiltX || 0, ty: e.tiltY || 0,
    b: e.buttons || 0, pt: e.pointerType || ''
  }));
  $('pt').textContent = e.pointerType || '-';
  $('pr').textContent = (e.pressure ?? 0).toFixed(3);
  $('ti').textContent = (e.tiltX||0) + ',' + (e.tiltY||0);
}
cv.addEventListener('pointerdown', e => {
  e.preventDefault();
  try { cv.setPointerCapture(e.pointerId); } catch(_){}
  push('down', e);
});
cv.addEventListener('pointermove', e => {
  e.preventDefault();
  push('move', e);
});
['pointerup','pointercancel'].forEach(t => {
  cv.addEventListener(t, e => {
    e.preventDefault();
    push(t === 'pointerup' ? 'up' : 'cancel', e);
  });
});
cv.addEventListener('contextmenu', e => e.preventDefault());

connect();

// PWA：注册 service worker，Chrome 才允许「添加到主屏幕」
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
</script>
</body>
</html>
"""


MANIFEST = r"""{
  "name": "PenPad 数位屏",
  "short_name": "PenPad",
  "description": "平板当数位屏，USB 直连",
  "start_url": "/",
  "scope": "/",
  "display": "fullscreen",
  "orientation": "landscape",
  "background_color": "#0b0b0c",
  "theme_color": "#0b0b0c",
  "icons": [
    {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
    {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}
  ]
}"""

SW_JS = r"""/* PenPad service worker：只为满足 PWA 安装条件，不做离线缓存 */
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  // 让所有请求照常走网络（USB 通道），不走缓存
  e.respondWith(fetch(e.request).catch(() => new Response('', {status: 504})));
});
"""

_icons = {}


def build_icons():
    """生成 PWA 图标：深色圆角底 + 一条从细到粗的白色笔迹。"""
    if _icons:
        return
    import math
    from PIL import Image, ImageDraw

    for size in (192, 512):
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(
            [0, 0, size - 1, size - 1],
            radius=int(size * 0.22),
            fill=(14, 14, 18, 255),
        )
        n = 80
        for i in range(n):
            t = i / (n - 1)
            x = size * (0.16 + 0.68 * t)
            y = size * (0.64 - 0.34 * math.sin(t * math.pi * 1.7))
            rad = size * (0.010 + 0.042 * math.sin(t * math.pi) ** 0.7)
            d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=(255, 255, 255, 240))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        _icons["/icon-%d.png" % size] = buf.getvalue()


class PageHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, data, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/manifest.json":
            self._send(MANIFEST.encode("utf-8"), "application/manifest+json")
        elif path == "/sw.js":
            self._send(SW_JS.encode("utf-8"), "application/javascript",
                       {"Service-Worker-Allowed": "/"})
        elif path in _icons:
            self._send(_icons[path], "image/png")
        else:
            body = PAGE.replace("__WS_PORT__", str(WS_PORT)).encode("utf-8")
            self._send(body, "text/html; charset=utf-8")


def start_page_server():
    httpd = http.server.ThreadingHTTPServer(("0.0.0.0", PAGE_PORT), PageHandler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd


# ============================================================
#  入口
# ============================================================

def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


async def main():
    global injector, psm
    try:
        injector = PenInjector()
        print("[inject] PT_PEN 设备已创建，屏幕 %dx%d"
              % (injector.sw, injector.sh), flush=True)
    except Exception as e:
        injector = None
        print("[inject] 笔注入不可用：%s" % e, flush=True)
        print("[inject] 降级模式：画面正常，但笔不会动", flush=True)

    # Wintab 专用通道：CSP 里那块虚拟数位板在监听 40302，
    # 我们把同一批笔事件再发一份过去。CSP 没开就慢慢重试。
    psm = psm_bridge.PsmBridge(name="PenPad")
    psm.start()
    print("[wintab] 通道已就绪，等 127.0.0.1:40302（CSP 启动后自动接上）",
          flush=True)

    threading.Thread(target=capture_worker, daemon=True).start()
    threading.Thread(target=encode_worker, daemon=True).start()
    build_icons()
    start_page_server()

    async with websockets.serve(ws_handler, "0.0.0.0", WS_PORT, max_size=None):
        ip = lan_ip()
        print()
        print("=" * 62)
        print("  PenPad 就绪")
        print("  页面 : http://%s:%d" % (ip, PAGE_PORT))
        print("  USB  : 平板打开 http://localhost:%d  (先跑 adb reverse)" % PAGE_PORT)
        print("  WS   : ws://%s:%d" % (ip, WS_PORT))
        print("  Ctrl+C 退出（退出会销毁虚拟笔设备）")
        print("=" * 62)
        print(flush=True)
        await asyncio.Future()


def shutdown(*_):
    _stop.set()
    try:
        if psm:
            psm.stop()
    except Exception:
        pass
    try:
        if injector:
            injector.close()
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGINT, shutdown)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        shutdown()

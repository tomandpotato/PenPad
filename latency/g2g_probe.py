#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""g2g_probe.py —— 从一段「两个屏幕同框」的慢动作视频里，量玻璃到玻璃的延迟。

原理（学自 mikewzr/latency-clock 与 linckosz/moonlight-web 的 glass-to-glass 文档）：
  主机屏幕上有一个 100ms 的闪光块，平板屏幕上显示的是同一条闪光的「延迟版」。
  视频里同一帧同时拍到两个屏：主机区域第一次变亮 = t0，平板区域第一次变亮 = t1。
  (t1 - t0) / fps 就是这一次的端到端延迟。

这条命令只做视频分析，不碰 PenPad。典型用法：

  ffmpeg -i phone_240fps.mp4 ...        # 不做转码，直接用原片
  python g2g_probe.py --video clip.mp4 --fps 240 \
      --host 0,0,1920,700 --client 0,760,1920,700

区域坐标 = 视频像素坐标 x,y,w,h。先用一帧截图量一下，或者用
  --dump 30   # 把第 30 帧导出成 png，直接看着填

自检（不需要任何硬件、不需要真屏幕）：
  python g2g_probe.py --selftest
"""
import argparse, os, re, subprocess, sys, tempfile

try:
    import numpy as np
except ImportError:
    sys.exit("需要 numpy：用 PenPad 自带的 python，或者 pip install numpy")

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG_DEFAULT = os.path.join(os.path.dirname(HERE), "vendor", "ffmpeg-lgpl", "ffmpeg.exe")


def ffmpeg_exe(explicit=None):
    for c in (explicit, os.environ.get("FFMPEG"), FFMPEG_DEFAULT,
              os.path.join(os.path.dirname(HERE), "vendor", "ffmpeg-slim", "ffmpeg.exe")):
        if c and os.path.isfile(c):
            return c
    return "ffmpeg"          # 交给 PATH


def video_size(ff, path):
    p = subprocess.run([ff, "-hide_banner", "-i", path],
                       capture_output=True, text=True, errors="replace")
    m = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", p.stderr or "")
    if not m:
        raise SystemExit("读不出视频尺寸：\n" + (p.stderr or "")[-800:])
    return int(m.group(1)), int(m.group(2))


def parse_rect(s):
    parts = [int(x) for x in re.split(r"[,\sx]+", s.strip()) if x]
    if len(parts) != 4:
        raise SystemExit("区域格式是 x,y,w,h：%r" % s)
    return parts


def frame_means(ff, path, w, h, rects, max_frames=0):
    """流式解码成灰度，逐帧算每个区域的均值。只在内存里留均值，不留帧。"""
    cmd = [ff, "-hide_banner", "-v", "error", "-i", path,
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    n = w * h
    out = [[] for _ in rects]
    i = 0
    try:
        while True:
            buf = proc.stdout.read(n)
            if len(buf) < n:
                break
            f = np.frombuffer(buf, dtype=np.uint8).reshape(h, w)
            for k, (x, y, rw, rh) in enumerate(rects):
                out[k].append(float(f[y:y + rh, x:x + rw].mean()))
            i += 1
            if max_frames and i >= max_frames:
                break
    finally:
        proc.kill()
        proc.wait()
    return [np.asarray(v, dtype=np.float64) for v in out]


def onsets(v, frac=0.5):
    """闪光开始的下标。按整段视频的 10/99 分位自定阈值，不靠绝对亮度。"""
    if v.size < 3:
        return []
    lo = float(np.percentile(v, 10))
    hi = float(np.percentile(v, 99))
    if hi - lo < 2.0:            # 区域里啥也没变（坐标填错了 / 那块没扫到）
        return []
    thr_on = lo + frac * (hi - lo)
    thr_off = lo + 0.2 * (hi - lo)
    res, on = [], False
    for i, x in enumerate(v):
        if not on and x > thr_on:
            on = True
            res.append(i)
        elif on and x < thr_off:
            on = False
    return res


def pair(host_on, cli_on, fps, max_wait):
    """每个主机闪光，配它之后第一个平板闪光。"""
    samples, used = [], set()
    for h in host_on:
        for c in cli_on:
            if c <= h:
                continue
            d = c - h
            if d > max_wait:
                break
            if c in used:
                continue
            used.add(c)
            samples.append((h, c, d * 1000.0 / fps))
            break
    return samples


def stats(vals):
    a = np.sort(np.asarray(vals, dtype=np.float64))
    if a.size == 0:
        return None
    return dict(n=int(a.size), med=float(np.median(a)),
                p90=float(np.percentile(a, 90)),
                mn=float(a[0]), mx=float(a[-1]))


# ---------------------------------------------------------------- selftest
def selftest():
    ff = ffmpeg_exe()
    fps, W, H, N = 240, 640, 360, 600
    late = 15                       # 平板比主机晚 15 帧 = 62.5ms
    host_r, cli_r = (20, 20, 200, 120), (300, 20, 200, 120)
    flashes = [30, 130, 230, 330, 430, 530]
    tmp = os.path.join(HERE, "_selftest")
    os.makedirs(tmp, exist_ok=True)
    try:
        for i in range(N):
            f = np.full((H, W), 40, dtype=np.uint8)
            hit = any(s <= i < s + 4 for s in flashes)
            hit_late = any(s + late <= i < s + late + 4 for s in flashes)
            if hit:
                x, y, w, h = host_r
                f[y:y + h, x:x + w] = 250
            if hit_late:
                x, y, w, h = cli_r
                f[y:y + h, x:x + w] = 250
            with open(os.path.join(tmp, "%04d.pgm" % i), "wb") as fh:
                fh.write(b"P5\n%d %d\n255\n" % (W, H))
                fh.write(f.tobytes())
        vid = os.path.join(tmp, "selftest.mkv")
        subprocess.run([ff, "-v", "error", "-y", "-f", "image2", "-r", str(fps),
                        "-i", os.path.join(tmp, "%04d.pgm"), "-c:v", "ffv1", vid],
                       check=True)
        print("[selftest] 视频 %s" % vid)
        return run(vid, fps, host_r, cli_r, max_wait=60, csv=None, expect=62.5)
    finally:
        for fn in os.listdir(tmp):
            try:
                os.remove(os.path.join(tmp, fn))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass


def run(video, fps, host_r, cli_r, max_wait, csv, expect=None, ff=None):
    ff = ffmpeg_exe(ff)
    w, h = video_size(ff, video)
    hm, cm = frame_means(ff, video, w, h, [host_r, cli_r])
    n = len(hm)
    print("视频 %dx%d · %d 帧 · %.3fs @ %g fps（每个读数的分辨率 %.2f ms）"
          % (w, h, n, n / fps, fps, 1000.0 / fps))
    if n == 0:
        raise SystemExit("没解出帧")
    ho, co = onsets(hm), onsets(cm)
    print("主机闪光 %d 次 · 平板闪光 %d 次" % (len(ho), len(co)))
    if not ho or not co:
        raise SystemExit("没检测到闪光：先 --dump 一帧看看区域坐标对不对")
    s = pair(ho, co, fps, max_wait)
    if not s:
        raise SystemExit("检测到闪光但配不上对：把 --max-wait 调大，或检查两块屏幕是否都在画面里")
    vals = [d for _, _, d in s]
    out = stats(vals)
    print("\n每次 (主机帧 → 平板帧):")
    for i, (a, b, ms) in enumerate(s, 1):
        print("  #%-2d  %4d → %4d   %7.2f ms" % (i, a, b, ms))
    print("\n端到端延迟：中位 %.2f ms · p90 %.2f ms · 最小 %.2f · 最大 %.2f（n=%d）"
          % (out["med"], out["p90"], out["mn"], out["mx"], out["n"]))
    print("量化误差 ±%.2f ms（一帧），相机读数还要加曝光/滚动快门的影响"
          % (1000.0 / fps))
    if csv:
        with open(csv, "w", encoding="utf-8") as fh:
            fh.write("trial,host_frame,client_frame,latency_ms\n")
            for i, (a, b, ms) in enumerate(s, 1):
                fh.write("%d,%d,%d,%.3f\n" % (i, a, b, ms))
        print("已写 %s" % csv)
    if expect is not None:
        ok = abs(out["med"] - expect) < 1000.0 / fps + 0.6
        print("[selftest] 期望 %.2f ms，实测 %.2f ms → %s"
              % (expect, out["med"], "PASS" if ok else "FAIL"))
        return 0 if ok else 1
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video")
    ap.add_argument("--fps", type=float, help="视频真实帧率（慢动作录的是 240 就填 240）")
    ap.add_argument("--host", help="主机屏幕区域 x,y,w,h（视频像素）")
    ap.add_argument("--client", help="平板屏幕区域 x,y,w,h")
    ap.add_argument("--max-wait", type=int, default=90, help="最多等多少帧（默认 90）")
    ap.add_argument("--csv")
    ap.add_argument("--ffmpeg")
    ap.add_argument("--dump", type=int, help="导出第 N 帧为 png 后退出，用来量区域")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.video and a.fps and a.host and a.client):
        ap.error("--video / --fps / --host / --client 都要给；或者用 --selftest")
    hr, cr = parse_rect(a.host), parse_rect(a.client)
    if a.dump is not None:
        ff = ffmpeg_exe(a.ffmpeg)
        out = os.path.abspath("frame_%d.png" % a.dump)
        subprocess.run([ff, "-v", "error", "-y", "-i", a.video,
                        "-vf", "select=eq(n\\,%d)" % a.dump, "-vframes", "1", out],
                       check=True)
        print("已导出", out)
        return 0
    return run(a.video, a.fps, hr, cr, a.max_wait, a.csv, ff=a.ffmpeg)


if __name__ == "__main__":
    sys.exit(main())

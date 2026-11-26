"""量「ddagrab 抓帧 -> 编码 -> 管道 -> 切帧」这一段。

原理：showinfo 打的是 ddagrab 给每帧的 pts（抓屏时刻），
Python 记的是「这一帧真正到我手里」的墙钟。同一台机器，同一套时钟，所以

    C_i = (recv_i - recv_0) - (pts_i - pts_0)

C 就是全链路在稳态下的固定延迟 —— 不需要任何绝对时间对表。

用法：python latency/pipeline_probe.py --seconds 5 --output-idx 1
"""
import argparse, hashlib, re, subprocess, sys, threading, time, statistics, os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FFMPEG = os.path.join(HERE, "vendor", "ffmpeg-lgpl", "ffmpeg.exe")
RX = re.compile(r"n:\s*(\d+)\s+pts:\s*(\d+)\s+pts_time:([0-9.]+)")


def build_cmd(output_idx, seconds, rc="cbr", tune="ll", surfaces=0):
    return [
        FFMPEG, "-hide_banner", "-loglevel", "info",
        "-fflags", "nobuffer", "-flags", "+low_delay",
        "-f", "lavfi", "-i", "ddagrab=output_idx=%d:framerate=100" % output_idx,
        "-vf", "showinfo",
        "-c:v", "h264_nvenc", "-preset", "p4", "-tune", tune,
        "-zerolatency", "1", "-delay", "0", "-surfaces", str(surfaces),
        "-rc", rc, "-b:v", "40M", "-maxrate", "40M", "-bufsize", "1M",
        # 关掉补帧：ddagrab 出多少帧就编多少帧，输出帧数 == showinfo 行数，
        # 才能和 pts 一一配对。补帧时实测 597 输出帧 / 259 输入帧，根本对不齐。
        "-fps_mode", "passthrough",
        "-rc-lookahead", "0", "-g", "120", "-keyint_min", "120", "-bf", "0", "-aud", "1",
        "-t", str(seconds),
        "-f", "h264", "-",
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--output-idx", type=int, default=1)
    ap.add_argument("--skip", type=int, default=20)
    ap.add_argument("--rc", default="cbr", help="lgpl 版 ffmpeg 不认 cbr_ld_hq，测量用 cbr 即可")
    ap.add_argument("--tune", default="ll", help="ll / ull")
    ap.add_argument("--surfaces", type=int, default=0, help="NVENC 并发 surface 数，0=auto")
    a = ap.parse_args()

    if not os.path.isfile(FFMPEG):
        sys.exit("找不到 %s" % FFMPEG)
    sys.path.insert(0, HERE)
    from penpad_h264 import iter_aus      # 和线上同一套切帧

    print("[probe] 启动 ffmpeg ...", flush=True)
    # stderr 走文件：走管道时 Python 读线程会丢行（实测 598 帧只读到 275 行 showinfo）
    err_path = os.path.join(HERE, "latency", "_probe_stderr.txt")
    ferr = open(err_path, "wb")
    p = subprocess.Popen(build_cmd(a.output_idx, a.seconds, a.rc, a.tune, a.surfaces),
                         stdout=subprocess.PIPE, stderr=ferr,
                         bufsize=0, cwd=HERE)

    pts, frames = [], []
    dups, total = 0, 0
    prev_h = None
    lock = threading.Lock()
    try:
        for au, key, sps, pps in iter_aus(p.stdout):
            frames.append(time.time())
            h = hashlib.sha1(au).hexdigest()
            if h == prev_h:
                dups += 1
            prev_h = h
            total += 1
    except Exception as e:
        print("[probe] 读流出错：%s" % e, flush=True)
    p.wait(timeout=60)
    ferr.close()
    with open(err_path, "rb") as f:
        for raw in f:
            m = RX.search(raw.decode("utf-8", "ignore"))
            if m:
                pts.append((int(m.group(1)), float(m.group(3))))
    try:
        os.remove(err_path)
    except OSError:
        pass

    n = min(len(frames), len(pts))
    print("[probe] 收到 %d 帧 / showinfo %d 行 / 重复帧 %d (%.0f%%)"
          % (len(frames), len(pts), dups, 100.0 * dups / max(1, total)), flush=True)
    if n < a.skip + 10:
        sys.exit("样本不够")
    if frames[n - 1] - frames[0] < 0.5:
        sys.exit("时长太短")

    base_pts, base_recv = pts[0][1], frames[0]
    cs = [((frames[i] - base_recv) - (pts[i][1] - base_pts)) * 1000.0
          for i in range(a.skip, n)]
    cs.sort()
    med, p90 = statistics.median(cs), cs[int(len(cs) * 0.9)]
    print()
    print("[probe] ddagrab 出帧 -> Python 收到：中位 %.1f ms / p90 %.1f / 最小 %.1f / 最大 %.1f（n=%d）"
          % (med, p90, cs[0], cs[-1], len(cs)))
    print("[probe] 含：NVENC 编码 + 管道写出 + AUD 等下一帧 + Python 切帧")
    print("[probe] 不含：应用画完 -> DWM 合成 -> ddagrab 抓到")


if __name__ == "__main__":
    main()

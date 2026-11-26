"""模拟 GUI 启动 exe --server 的方式，抓 stdout/stderr。"""
import subprocess
import time

EXE = r"H:\编程区\tablet-pad\dist\PenPad\PenPad.exe"
CREATE_NO_WINDOW = 0x08000000

p = subprocess.Popen(
    [EXE, "--server"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    creationflags=CREATE_NO_WINDOW,
)
time.sleep(9)
alive = p.poll() is None
print("alive after 9s:", alive)
if alive:
    p.terminate()
    try:
        p.wait(timeout=5)
    except Exception:
        p.kill()
try:
    out = p.stdout.read().decode("utf-8", "replace")
except Exception:
    out = ""
print("---- output ----")
print(out[:3000])

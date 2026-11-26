import time, tkinter as tk
root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.configure(bg="black")
# 副屏在 (1920,0)，1920x1200
root.geometry("1920x1200+1920+0")
lbl = tk.Label(root, text="", font=("Consolas", 150, "bold"), fg="#00ff44", bg="black")
lbl.pack(expand=True, fill="both")
def tick():
    now = time.time()
    lbl.config(text=time.strftime("%H:%M:%S", time.localtime(now)) + ".%03d" % int((now % 1) * 1000))
    root.after(4, tick)
tick()
root.mainloop()

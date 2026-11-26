import time, tkinter as tk

root = tk.Tk()
root.title("latclock")
root.overrideredirect(True)
root.attributes("-topmost", True)
root.configure(bg="black")
root.geometry("520x240+40+1100")

lbl = tk.Label(root, text="", font=("Consolas", 64, "bold"), fg="#00ff66", bg="black")
lbl.pack(expand=True, fill="both")

def tick():
    now = time.time()
    ms = int((now % 1) * 1000)
    lbl.config(text=time.strftime("%H:%M:%S", time.localtime(now)) + ".%03d" % ms)
    root.after(5, tick)

tick()
root.mainloop()

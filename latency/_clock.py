import tkinter as tk, time, sys
x = int(sys.argv[1]) if len(sys.argv) > 1 else 1920
y = int(sys.argv[2]) if len(sys.argv) > 2 else 0
root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.geometry("1920x1200+%d+%d" % (x, y))
lab = tk.Label(root, font=("Consolas", 110, "bold"), fg="#00ff44", bg="#0a0a0a")
lab.pack(expand=1, fill="both")
def tick():
    lab.config(text="%.3f" % (time.time() % 100))
    root.after(5, tick)
tick()
root.mainloop()

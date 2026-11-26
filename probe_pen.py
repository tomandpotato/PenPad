import ctypes

u = ctypes.WinDLL("user32", use_last_error=True)
u.CreateSyntheticPointerDevice.restype = ctypes.c_void_p
u.CreateSyntheticPointerDevice.argtypes = [ctypes.c_int, ctypes.c_uint32, ctypes.c_int]

for ptype, name in ((2, "PT_PEN"), (3, "PT_TOUCH"), (1, "PT_MOUSE")):
    ctypes.set_last_error(0)
    h = u.CreateSyntheticPointerDevice(ptype, 1, 1)
    err = ctypes.get_last_error()
    print("%-8s handle=%s err=%d" % (name, h, err))
    if h:
        u.DestroySyntheticPointerDevice.argtypes = [ctypes.c_void_p]
        u.DestroySyntheticPointerDevice(h)

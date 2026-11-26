import ctypes
from ctypes import wintypes

class DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD),
                ("DeviceName", wintypes.WCHAR*32),
                ("DeviceString", wintypes.WCHAR*128),
                ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR*128),
                ("DeviceKey", wintypes.WCHAR*128)]

class DEVMODE(ctypes.Structure):
    _fields_ = [("dmDeviceName", wintypes.WCHAR*32),
                ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD),
                ("dmFields", wintypes.DWORD),
                ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
                ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
                ("dmColor", wintypes.WORD), ("dmDuplex", wintypes.WORD),
                ("dmYResolution", wintypes.WORD), ("dmTTOption", wintypes.WORD),
                ("dmCollate", wintypes.WORD), ("dmFormName", wintypes.WCHAR*32),
                ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
                ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
                ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]

u32 = ctypes.windll.user32
u32.EnumDisplayDevicesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICE), wintypes.DWORD]
u32.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DEVMODE)]

i = 0
while True:
    dd = DISPLAY_DEVICE(); dd.cb = ctypes.sizeof(dd)
    if not u32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
        break
    if dd.StateFlags & 0x1:
        dm = DEVMODE(); dm.dmSize = ctypes.sizeof(dm)
        ok = u32.EnumDisplaySettingsW(dd.DeviceName, 0xFFFFFFFF, ctypes.byref(dm))
        print("%-16s %5dx%-5d @ %3d Hz   %s" % (
            dd.DeviceName, dm.dmPelsWidth, dm.dmPelsHeight,
            dm.dmDisplayFrequency, dd.DeviceString))
    i += 1

"""抓取游戏窗口画面（Win32 PrintWindow），用于和 get_board 的状态做对照。"""
import ctypes
import ctypes.wintypes as wt
import os

u32 = ctypes.windll.user32
gdi = ctypes.windll.gdi32
EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def find_main_window(pid):
    hits = []

    def cb(hwnd, _):
        pid2 = wt.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid2))
        if pid2.value != pid:
            return True
        buf = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(hwnd, buf, 256)
        if buf.value == "Engine" and u32.IsWindowVisible(hwnd):
            hits.append(hwnd)
            return False
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    return hits[0] if hits else None


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def capture(hwnd, path, crop_bottom=None):
    from PIL import Image
    rect = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        return None

    hdc_screen = u32.GetDC(0)
    hdc_mem = gdi.CreateCompatibleDC(hdc_screen)
    bmp = gdi.CreateCompatibleBitmap(hdc_screen, w, h)
    gdi.SelectObject(hdc_mem, bmp)
    u32.PrintWindow(hwnd, hdc_mem, 2)

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0

    buf = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(hdc_mem, bmp, 0, h, buf, ctypes.byref(bi), 0)

    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    if crop_bottom:
        img = img.crop((0, 0, w, min(h, crop_bottom)))
    img.save(path)

    gdi.DeleteObject(bmp)
    gdi.DeleteDC(hdc_mem)
    u32.ReleaseDC(0, hdc_screen)
    return path


def shot(pid, path, crop_bottom=None):
    hwnd = find_main_window(pid)
    if not hwnd:
        return None
    return capture(hwnd, path, crop_bottom)

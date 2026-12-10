"""App/tray icon drawn in the current theme's accent colour."""
import ctypes
import os

from PIL import Image, ImageDraw

import store

ACCENTS = {"tide": "#19d3b0", "ember": "#ff9442", "glacier": "#2f5f99", "moss": "#b8bb26", "midnight": "#3ad6ff", "rose": "#a04f67", "halflife": "#ff8c1a", "retrowave": "#ff3e9a", "bit": "#33ff66"}
BG = (10, 18, 20, 255)
GREY = (140, 146, 160, 255)


def accent_hex(theme):
    """Theme accent as #rrggbb; custom themes are looked up in the saved settings."""
    return store.custom_accent(theme) or ACCENTS.get(theme, ACCENTS["tide"])


def accent(theme):
    h = accent_hex(theme).lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (255,)


def draw(color, size=256):
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s // 4, fill=BG)
    w, y0, h = s * 0.56, s * 0.18, s * 0.64; x0 = (s - w) / 2
    d.polygon([(x0, y0 + h * .12), (s / 2, y0), (x0 + w, y0 + h * .12), (x0 + w, y0 + h * .5), (s / 2, y0 + h), (x0, y0 + h * .5)], fill=color)
    d.ellipse([s * .36, s * .38, s * .64, s * .66], fill=BG)
    d.ellipse([s * .43, s * .45, s * .57, s * .59], fill=color)
    return im.resize((size, size), Image.LANCZOS)


def tray_pair(theme):
    return {"on": draw(accent(theme), 64), "off": draw(GREY, 64)}


def set_window_icon(hwnd, theme):
    """Swap the window/taskbar icon (WM_SETICON) to the theme colour."""
    path = store.path("cache", f"icon_{accent_hex(theme).lstrip('#')}.ico")  # keyed by colour: custom themes can change
    if not os.path.exists(path):
        draw(accent(theme)).save(path, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    u.LoadImageW.restype = ctypes.c_void_p
    u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    if not hwnd:
        return
    for which, px in ((0, 16), (1, 32)):  # ICON_SMALL, ICON_BIG
        h = u.LoadImageW(None, path, 1, px, px, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        if h:
            u.SendMessageW(hwnd, 0x0080, which, h)

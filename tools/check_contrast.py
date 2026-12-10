"""WCAG contrast check for every theme in web/app.css. Run: python tools/check_contrast.py"""
import re, sys, pathlib

css = (pathlib.Path(__file__).parent.parent / "web" / "app.css").read_text(encoding="utf-8")
blocks = {}
for m in re.finditer(r":root(?:, :root)?\[data-theme=(\w+)\]\s*\{([^}]*)\}", css):
    blocks[m.group(1)] = dict(re.findall(r"--([\w-]+):\s*([^;]+);", m.group(2)))

def rgba(v):
    v = v.strip()
    if v.startswith("#"):
        h = v[1:]; return tuple(int(h[i:i+2], 16) for i in (0, 2, 4)) + (1.0,)
    n = [float(x) for x in re.findall(r"[\d.]+", v)]
    return (n[0], n[1], n[2], n[3] if len(n) > 3 else 1.0)

def over(fg, bg):
    a = fg[3]; return tuple(fg[i] * a + bg[i] * (1 - a) for i in range(3)) + (1.0,)

def lum(c):
    def ch(x):
        x /= 255; return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])

def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True); return (la + 0.05) / (lb + 0.05)

RULES = [("text", "bg", 7), ("text", "s2", 7), ("muted", "bg", 4.5), ("muted", "s2", 4.5),
         ("accent", "bg", 4.5), ("accent", "s1", 4.5), ("on-accent", "accent", 4.5),
         ("accent2", "bg", 4.5), ("accent2", "s1", 4.5), ("ok", "s1", 4.5), ("bad", "s1", 4.5), ("warn", "s1", 4.5), ("line2", "s1", 1.25),
         ("land-has", "land", 1.15), ("land", "bg", 1.15)]
fail = 0
for name, v in blocks.items():
    row = []
    for fg, bg, need in RULES:
        b = rgba(v[bg]); f = over(rgba(v[fg]), b); r = ratio(f, b)
        ok = r >= need; fail += not ok
        row.append(f"{fg}/{bg} {r:4.1f}{'' if ok else ' FAIL(' + str(need) + ')'}")
    print(f"{name:9}", " | ".join(row))
sys.exit(1 if fail else 0)

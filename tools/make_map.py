"""Build the offline world map for Veil.

Downloads Natural Earth 110m countries once (cached next to this script), projects
with Robinson, drops Antarctica, simplifies, and writes:
  web/world.js        window.VEIL_MAP = {w, h, paths:{cc:d}, names:{cc:name}, c:{cc:[x,y]}}
  web/centroids.json  {cc: [x, y]}  (same coordinates as the map)
Run: python tools/make_map.py
"""
import json, math, os, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson"
CACHE = os.path.join(ROOT, "tools", "ne_110m_countries.geojson")
W = 1000.0
EXTRA = {"sg": ("Singapore", 1.35, 103.82), "hk": ("Hong Kong", 22.3, 114.17), "mt": ("Malta", 35.9, 14.45),
         "lu": ("Luxembourg", 49.61, 6.13), "mc": ("Monaco", 43.74, 7.42), "li": ("Liechtenstein", 47.14, 9.52),
         "ad": ("Andorra", 42.5, 1.52), "bh": ("Bahrain", 26.07, 50.55), "mu": ("Mauritius", -20.2, 57.5),
         "mo": ("Macau", 22.2, 113.55), "im": ("Isle of Man", 54.23, -4.55), "je": ("Jersey", 49.21, -2.13),
         "bm": ("Bermuda", 32.3, -64.78), "mv": ("Maldives", 3.2, 73.22), "sc": ("Seychelles", -4.68, 55.49)}

# Robinson table: lat step 5 deg -> (X, Y)
RX = [1.0, .9986, .9954, .99, .9822, .973, .96, .9427, .9216, .8962, .8679, .835, .7986, .7597, .7186, .6732, .6213, .5722, .5322]
RY = [0, .062, .124, .186, .248, .31, .372, .434, .4958, .5571, .6176, .6769, .7346, .7903, .8435, .8936, .9394, .9761, 1.0]


def robinson(lon, lat):
    a = min(abs(lat), 89.999) / 5.0
    i = int(a); f = a - i
    x = RX[i] + (RX[i + 1] - RX[i]) * f
    y = RY[i] + (RY[i + 1] - RY[i]) * f
    return 0.8487 * x * math.radians(lon), 1.3523 * y * (1 if lat >= 0 else -1)


XMAX = 0.8487 * math.pi
YTOP, YBOT = 1.3523 * 1.0, 1.3523 * 0.62   # crop south at ~-60 deg (no Antarctica)
SCALE = W / (2 * XMAX)
H = round((YTOP * 0.97 + YBOT) * SCALE)


def proj(lon, lat):
    x, y = robinson(lon, lat)
    return (x + XMAX) * SCALE, (YTOP * 0.97 - y) * SCALE


def dp(pts, tol):
    if len(pts) < 3:
        return pts
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy) or 1e-9
    best, idx = 0, 0
    for i in range(1, len(pts) - 1):
        d = abs(dy * pts[i][0] - dx * pts[i][1] + x2 * y1 - y2 * x1) / n
        if d > best:
            best, idx = d, i
    if best <= tol:
        return [pts[0], pts[-1]]
    return dp(pts[:idx + 1], tol)[:-1] + dp(pts[idx:], tol)


def ring_d(ring):
    raw = [proj(lo, la) for lo, la in ring]
    m = len(raw) // 2  # closed ring: simplify the two halves separately
    pts = dp(raw[:m + 1], 0.45)[:-1] + dp(raw[m:], 0.45)
    if len(pts) < 4:
        return ""
    out, last = [], None
    for x, y in pts:
        p = (round(x, 1), round(y, 1))
        if p != last:
            out.append(p); last = p
    if len(out) < 3:
        return ""
    s = "M" + " ".join(f"{x:g},{y:g}" for x, y in out) + "Z"
    return s


def main():
    if not os.path.exists(CACHE):
        print("downloading", SRC)
        with urllib.request.urlopen(SRC, timeout=60) as r, open(CACHE, "wb") as f:
            f.write(r.read())
    gj = json.load(open(CACHE, encoding="utf-8"))
    paths, names, cents = {}, {}, {}
    for ft in gj["features"]:
        p = ft["properties"]
        cc = p.get("ISO_A2") or "-99"
        if cc in ("-99", None):
            cc = p.get("ISO_A2_EH") or "-99"
        if cc == "-99":
            cc = {"Kosovo": "XK", "N. Cyprus": "CY", "Somaliland": "SO"}.get(p.get("NAME"), "-99")
        if cc == "-99" or p.get("NAME") == "Antarctica" or cc == "AQ":
            continue
        cc = cc.lower()
        g = ft["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        d = "".join(ring_d(r) for poly in polys for r in poly)
        if not d:
            continue
        paths[cc] = paths.get(cc, "") + d
        if cc not in names:
            names[cc] = p.get("NAME") or cc.upper()
            lx, ly = p.get("LABEL_X"), p.get("LABEL_Y")
            x, y = proj(lx, ly)
            cents[cc] = [round(x, 1), round(y, 1)]
    # small places with VPN servers that 110m has no shape for: pin only
    for cc, (nm, lat, lon) in EXTRA.items():
        if cc not in cents:
            x, y = proj(lon, lat)
            cents[cc] = [round(x, 1), round(y, 1)]
            names[cc] = nm
    data = {"w": W, "h": H, "paths": paths, "names": names, "c": cents}
    js = "window.VEIL_MAP=" + json.dumps(data, separators=(",", ":")) + ";\n"
    with open(os.path.join(ROOT, "web", "world.js"), "w", encoding="utf-8") as f:
        f.write(js)
    with open(os.path.join(ROOT, "web", "centroids.json"), "w", encoding="utf-8") as f:
        json.dump(cents, f, separators=(",", ":"))
    print(f"{len(paths)} countries, {len(js)//1024} KB, {W:g}x{H}")


if __name__ == "__main__":
    main()

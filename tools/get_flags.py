"""Download flag PNGs (flagcdn w80) for all ISO-3166 alpha-2 codes into web/flags/."""
import json, os, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "flags")

def codes():
    with urllib.request.urlopen("https://flagcdn.com/en/codes.json", timeout=20) as r:
        return [c for c in json.load(r) if len(c) == 2]

def get(cc):
    path = os.path.join(OUT, f"{cc}.png")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return cc, True
    try:
        with urllib.request.urlopen(f"https://flagcdn.com/w80/{cc}.png", timeout=20) as r:
            data = r.read()
        with open(path, "wb") as f:
            f.write(data)
        return cc, True
    except Exception as e:
        print(f"skip {cc}: {e}", file=sys.stderr)
        return cc, False

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    with ThreadPoolExecutor(16) as ex:
        ok = sum(1 for _, good in ex.map(get, codes()) if good)
    print(f"{ok} flags in {os.path.normpath(OUT)}")

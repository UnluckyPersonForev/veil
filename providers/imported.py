"""User-imported WireGuard configs (.conf files or .zip archives of them)."""
import hashlib, os, re, zipfile

import store
from . import countries, windscribe


def _dir():
    d = store.path("servers", "imported"); os.makedirs(d, exist_ok=True); return d


def parse_conf(text):
    """Parse WireGuard .conf -> {"interface": {...}, "peers": [{...}]}. Raises ValueError if not a client config."""
    iface, peers, cur = {}, [], None
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.lower() == "[interface]":
            cur = iface; continue
        if line.lower() == "[peer]":
            cur = {}; peers.append(cur); continue
        if "=" in line and cur is not None:
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k in cur and k in ("Address", "DNS", "AllowedIPs"):
                cur[k] += ", " + v
            else:
                cur[k] = v
    if "PrivateKey" not in iface or not peers or "PublicKey" not in peers[0] or "Endpoint" not in peers[0]:
        raise ValueError("not a WireGuard client config")
    return {"interface": iface, "peers": peers}


def split_endpoint(ep):
    """'host:port' / '[v6]:port' -> (host, port)."""
    m = re.match(r"^\[(.+)\]:(\d+)$", ep) or re.match(r"^(.+):(\d+)$", ep)
    return (m.group(1), int(m.group(2))) if m else (ep, 51820)


_CITY = {"nyc": "New York", "lax": "Los Angeles", "chi": "Chicago", "mia": "Miami", "dal": "Dallas",
         "sea": "Seattle", "sfo": "San Francisco", "atl": "Atlanta", "den": "Denver", "phx": "Phoenix",
         "fra": "Frankfurt", "ber": "Berlin", "ams": "Amsterdam", "lon": "London", "par": "Paris",
         "mad": "Madrid", "mil": "Milan", "sto": "Stockholm", "zur": "Zurich", "tok": "Tokyo",
         "sin": "Singapore", "syd": "Sydney", "tor": "Toronto", "van": "Vancouver", "mon": "Montreal",
         "war": "Warsaw", "pra": "Prague", "vie": "Vienna", "osl": "Oslo", "hel": "Helsinki",
         "cph": "Copenhagen"}


def guess_location(filename):
    """Filename -> (country_code, city). Handles 'us-nyc', 'NL-FREE#12', 'Surfshark de-fra', 'AirVPN_Germany'; else ('xx', '')."""
    base = os.path.splitext(os.path.basename(filename))[0].lower()
    words = [w for w in re.split(r"[^a-z]+", base) if w]
    for n in range(3, 0, -1):                      # full country names: "united states", "germany"
        for i in range(len(words) - n + 1):
            cc = countries.code_for_name(" ".join(words[i:i + n]))
            if cc:
                return cc, ""
    toks = [t for t in re.split(r"[\s_\-#.()\[\],+]+", base) if t]
    for i, t in enumerate(toks):                   # cc tokens: us-nyc, nl-free#12, de-fra
        cc = countries.ALIASES.get(t, t)
        if len(cc) == 2 and cc in countries.NAMES:
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            return cc, _CITY.get(nxt[:3], "") if nxt.isalpha() else ""
    return "xx", ""


def _index_file():
    return os.path.join(_dir(), "index.json")


def _load_index():
    return store.read_json(_index_file(), {}) or {}


def _add(name, text, index):
    cfg = parse_conf(text)
    norm = text.replace("\r\n", "\n")
    sid = "imp-" + hashlib.sha1(norm.encode()).hexdigest()[:12]   # stable: same config -> same id
    host, port = split_endpoint(cfg["peers"][0]["Endpoint"])
    if windscribe.is_windscribe(name, host):
        provider = "windscribe"
        cc, city = windscribe.location(name, host)
    else:
        provider = "imported"
        cc, city = guess_location(name)
    p = os.path.join(_dir(), sid + ".conf")
    store.atomic_write(p, norm)
    index[sid] = {"name": os.path.splitext(os.path.basename(name))[0], "country_code": cc, "city": city,
                  "provider": provider, "host": host, "port": port, "config_path": p}
    return sid


def import_files(paths):
    """Import .conf files and .zip archives. Returns {"added": [ids], "errors": [msg]}."""
    index, added, errors = _load_index(), [], []
    for path in paths:
        try:
            if path.lower().endswith(".zip"):
                with zipfile.ZipFile(path) as z:
                    for info in z.infolist():
                        if info.is_dir() or not info.filename.lower().endswith(".conf") or info.file_size > 64_000:
                            continue
                        try:
                            added.append(_add(info.filename, z.read(info).decode("utf-8", "replace"), index))
                        except ValueError as e:
                            errors.append(f"{info.filename}: {e}")
            else:
                with open(path, encoding="utf-8", errors="replace") as f:
                    added.append(_add(path, f.read(), index))
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            errors.append(f"{os.path.basename(path)}: {e}")
    store.write_json(_index_file(), index)
    return {"added": list(dict.fromkeys(added)), "errors": errors}


def list_servers():
    out = []
    for sid, e in sorted(_load_index().items(), key=lambda kv: kv[1]["name"].lower()):
        if not os.path.exists(e["config_path"]):
            continue
        out.append({"id": sid, "provider": e.get("provider", "imported"), "kind": "wireguard", "country_code": e["country_code"],
                    "country": countries.name(e["country_code"]), "city": e.get("city", ""), "name": e["name"],
                    "ping_ms": None, "load": None, "speed_note": "", "favorite": False})
    return out


def details(sid):
    return _load_index().get(sid)


def remove(sid=None, provider=None):
    """Remove one server, all of one provider ("imported"/"windscribe"), or everything."""
    index = _load_index()
    keys = [sid] if sid else [k for k, e in index.items() if provider in (None, e.get("provider", "imported"))]
    for k in keys:
        e = index.pop(k, None)
        if e:
            try: os.remove(e["config_path"])
            except OSError: pass
    store.write_json(_index_file(), index)

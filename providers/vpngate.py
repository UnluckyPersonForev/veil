"""VPN Gate free OpenVPN servers (https://www.vpngate.net/api/iphone/)."""
import base64, csv, io, os, re, time, urllib.request

import store
from . import countries

API_URL = "https://www.vpngate.net/api/iphone/"
CACHE_TTL = 30 * 60
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Veil"


def _cache_file():
    return store.path("cache", "vpngate.csv")


def _ovpn_dir():
    d = store.path("servers", "free"); os.makedirs(d, exist_ok=True); return d


def fetch_csv(force=False, timeout=20):
    """Return CSV text: fresh cache, else network, else stale cache (or raise if nothing)."""
    cf = _cache_file()
    fresh = os.path.exists(cf) and time.time() - os.path.getmtime(cf) < CACHE_TTL
    if fresh and not force:
        with open(cf, encoding="utf-8", errors="replace") as f:
            return f.read()
    try:
        req = urllib.request.Request(API_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read().decode("utf-8", "replace")
        if "#HostName" not in text:
            raise ValueError("unexpected VPN Gate response")
        store.atomic_write(cf, text)
        return text
    except Exception:
        if os.path.exists(cf):
            with open(cf, encoding="utf-8", errors="replace") as f:
                return f.read()
        raise


def parse_csv(text):
    """List of row dicts (HostName, IP, Score, Ping, Speed, CountryLong, CountryShort, ..., OpenVPN_ConfigData_Base64)."""
    lines = [l for l in text.splitlines() if l and not l.startswith("*")]
    if not lines:
        return []
    lines[0] = lines[0].lstrip("#")
    rows = []
    for r in csv.DictReader(io.StringIO("\n".join(lines))):
        if not r.get("OpenVPN_ConfigData_Base64") or not r.get("IP"):
            continue
        try:
            r["Score"] = int(r.get("Score") or 0)
            r["Speed"] = int(r.get("Speed") or 0)
        except ValueError:
            continue
        rows.append(r)
    return rows


def best_per_country(rows):
    best = {}
    for r in rows:
        cc = (r.get("CountryShort") or "xx").lower()
        if cc not in best or r["Score"] > best[cc]["Score"]:
            best[cc] = r
    return best


_DROP = re.compile(r"^\s*(auth-user-pass|block-outside-dns|redirect-gateway|data-ciphers|ncp-ciphers)\b", re.I)


def sanitize_ovpn(text):
    """Strip auth-user-pass / block-outside-dns / old redirect & cipher lines; force full tunnel + modern cipher compat."""
    out = [l for l in text.replace("\r\n", "\n").split("\n") if not _DROP.match(l)]
    body = "\n".join(out).rstrip("\n")
    extra = ["", "# --- added by Veil ---", "redirect-gateway def1",
             "data-ciphers AES-128-CBC:AES-256-GCM:AES-128-GCM", "data-ciphers-fallback AES-128-CBC"]
    # insert before first inline <ca>/<cert> block so directives stay in the option section
    m = re.search(r"^\s*<(ca|cert|key|tls-auth|tls-crypt)>", body, re.M)
    if m:
        return body[:m.start()] + "\n".join(extra) + "\n\n" + body[m.start():] + "\n"
    return body + "\n" + "\n".join(extra) + "\n"


def server_id(row):
    return "free-" + (row.get("CountryShort") or "xx").lower()


def _remote_of(ovpn):
    m = re.search(r"^\s*remote\s+(\S+)\s+(\d+)(?:\s+(\w+))?", ovpn, re.M)
    proto = re.search(r"^\s*proto\s+(\w+)", ovpn, re.M)
    if m:
        return m.group(1), int(m.group(2)), (m.group(3) or (proto.group(1) if proto else "udp"))
    return None, None, None


_details = {}  # id -> {host, port, proto, config_path}


def list_servers(force=False):
    """Best server per country as SPEC server dicts; writes sanitized .ovpn per server into data dir."""
    rows = parse_csv(fetch_csv(force=force))
    out = []
    for cc, r in sorted(best_per_country(rows).items()):
        try:
            ovpn = base64.b64decode(r["OpenVPN_ConfigData_Base64"]).decode("utf-8", "replace")
        except Exception:
            continue
        ovpn = sanitize_ovpn(ovpn)
        sid = server_id(r)
        p = os.path.join(_ovpn_dir(), sid + ".ovpn")
        store.atomic_write(p, ovpn)
        host, port, proto = _remote_of(ovpn)
        _details[sid] = {"host": host or r["IP"], "port": port, "proto": proto, "config_path": p}
        try:
            ping = int(r.get("Ping") or 0) or None
        except ValueError:
            ping = None
        out.append({
            "id": sid, "provider": "free", "kind": "openvpn", "country_code": cc,
            "country": r.get("CountryLong") or countries.name(cc), "city": "",
            "name": f"VPN Gate {cc.upper()} ({r.get('HostName', '')})",
            "ping_ms": ping, "load": None, "speed_note": "slower", "favorite": False,
        })
    return out


def details(sid):
    return _details.get(sid)

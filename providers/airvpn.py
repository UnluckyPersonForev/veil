"""AirVPN: public server status + per-server WireGuard config via the user's API key.

API (https://airvpn.org/apisettings/): GET https://airvpn.org/api/<command>/
  status    - public JSON {"servers": [{public_name, country_code, country_name, location,
              currentload, health, ip_v4_in1..4, ...}]}
  userinfo  - key=<API key>, format=json
  generator - key=<API key>, protocols=wireguard_1_udp_1637, servers=<public_name>,
              device=<device>, download=conf
Errors come back as JSON {"error": "..."} (e.g. "Not authorized").
"""
import json, os, re, time, urllib.parse, urllib.request

import store
from . import countries

BASE = "https://airvpn.org/api/"
STATUS_TTL = 10 * 60
WG_PROTOCOL = "wireguard_1_udp_1637"
WG_PORT = 1637
UA = "Veil/1.0"


class AirVPNError(Exception):
    pass


def _get(command, params=None, timeout=20):
    q = urllib.parse.urlencode(params or {})
    req = urllib.request.Request(BASE + command + "/" + ("?" + q if q else ""), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    if body.lstrip().startswith("{"):
        try:
            js = json.loads(body)
        except ValueError:
            js = None
        if isinstance(js, dict) and js.get("error"):
            raise AirVPNError(js["error"])
    return body


def _conf_dir():
    d = store.path("servers", "airvpn"); os.makedirs(d, exist_ok=True); return d


def fetch_status(force=False):
    """Status JSON: fresh cache, else network, else stale cache."""
    cf = store.path("cache", "airvpn_status.json")
    if not force and os.path.exists(cf) and time.time() - os.path.getmtime(cf) < STATUS_TTL:
        d = store.read_json(cf)
        if d:
            return d
    try:
        d = json.loads(_get("status"))
        store.write_json(cf, d)
        return d
    except Exception:
        d = store.read_json(cf)
        if d:
            return d
        raise


def userinfo(key):
    """Validate a key; returns parsed JSON, raises AirVPNError on a bad key."""
    return json.loads(_get("userinfo", {"key": key, "format": "json"}))


def server_id(public_name):
    return "air-" + re.sub(r"[^a-z0-9]+", "", public_name.lower())


_hosts = {}  # id -> entry IPv4


def parse_status(data):
    out = []
    for s in data.get("servers", []):
        if s.get("health") not in (None, "ok"):
            continue
        sid = server_id(s["public_name"])
        _hosts[sid] = s.get("ip_v4_in1") or s.get("ip_entry")
        cc = (s.get("country_code") or "xx").lower()
        out.append({"id": sid, "provider": "airvpn", "kind": "wireguard",
                    "country_code": cc, "country": s.get("country_name") or countries.name(cc),
                    "city": s.get("location") or "", "name": s["public_name"], "ping_ms": None,
                    "load": s.get("currentload"), "speed_note": "", "favorite": False})
    return out


def list_servers(force=False):
    return parse_status(fetch_status(force))


def conf_path(sid):
    return os.path.join(_conf_dir(), sid + ".conf")


def get_config(sid, key, force=False):
    """WireGuard .conf text for one server: generated on demand via the API, then cached on disk."""
    p = conf_path(sid)
    if not force and os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return f.read()
    if not key:
        raise AirVPNError("AirVPN API key not set")
    name = next((s["name"] for s in parse_status(fetch_status()) if s["id"] == sid), None)
    if not name:
        raise AirVPNError("unknown AirVPN server " + sid)
    text = _get("generator", {"key": key, "protocols": WG_PROTOCOL, "servers": name.lower(),
                              "device": "default", "download": "conf"}).replace("\r\n", "\n")
    if "[Interface]" not in text:
        raise AirVPNError("generator did not return a WireGuard config")
    store.atomic_write(p, text)
    return text


def details(sid):
    p = conf_path(sid)
    return {"host": _hosts.get(sid), "port": WG_PORT, "config_path": p if os.path.exists(p) else None}


def clear_cache():
    """Drop generated confs (e.g. after key change/removal)."""
    d = _conf_dir()
    for f in os.listdir(d):
        try: os.remove(os.path.join(d, f))
        except OSError: pass

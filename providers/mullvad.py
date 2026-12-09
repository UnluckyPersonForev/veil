"""Mullvad: public relay list + one device key registered with the user's account number.

Relays: GET https://api.mullvad.net/www/relays/wireguard/  (public, no auth)
Device: POST /auth/v1/token {"account_number"} -> access_token
        POST /accounts/v1/devices {"pubkey","hijack_dns":false} -> {id, ipv4_address, ipv6_address}
One device is registered per Veil install and reused for every relay (Mullvad allows 5 per account).
"""
import base64, json, os, time, urllib.error, urllib.request

import store
from . import countries

API = "https://api.mullvad.net"
RELAYS_URL = API + "/www/relays/wireguard/"
RELAYS_TTL = 30 * 60
WG_PORT = 51820
DNS = "10.64.0.1"
UA = "Veil/1.0"


class MullvadError(Exception):
    pass


BLOCKED_MSG = ("Can't reach Mullvad from this network (connection blocked or reset). "
               "Connect to any Free server first, then click Link account again. "
               "If an antivirus scans web traffic, allow Veil in it.")


# ---- X25519 (RFC 7748), pure Python so there is no crypto dependency ----
_P = 2 ** 255 - 19
_A24 = 121665


def _x25519(k: bytes, u: bytes) -> bytes:
    k = bytearray(k); k[0] &= 248; k[31] &= 127; k[31] |= 64
    k = int.from_bytes(k, "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in reversed(range(255)):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a, b = (x2 + z2) % _P, (x2 - z2) % _P
        aa, bb = a * a % _P, b * b % _P
        e = (aa - bb) % _P
        c, d = (x3 + z3) % _P, (x3 - z3) % _P
        da, cb = d * a % _P, c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


def keypair():
    priv = os.urandom(32)
    pub = _x25519(priv, (9).to_bytes(32, "little"))
    return base64.b64encode(priv).decode(), base64.b64encode(pub).decode()


# ---- HTTP ----
def _req(method, url, body=None, token=None, timeout=20):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode(); headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        for attempt in range(3):        # resets from flaky networks / web-scanning antivirus
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError:
                raise
            except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                if attempt == 2:
                    raise MullvadError(BLOCKED_MSG)
                time.sleep(1.5 * (attempt + 1))
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read())
            code = err.get("code") or err.get("error") or ""
            detail = err.get("detail") or code
        except Exception:
            code, detail = "", str(e)
        if code == "MAX_DEVICES_REACHED":
            raise MullvadError("This Mullvad account already has 5 devices. Remove one at mullvad.net → Account → Devices.")
        if e.code in (401, 403) or "ACCOUNT" in code.upper():
            raise MullvadError("Mullvad didn't accept that account number.")
        raise MullvadError(f"Mullvad: {detail}")


# ---- device ----
def _device_file():
    return store.path("servers", "mullvad_device.json")


def device():
    return store.read_json(_device_file(), None)


def login(account):
    """Register this install's key with the account. Returns device dict."""
    account = "".join(ch for ch in account if ch.isdigit())
    if len(account) != 16:
        raise MullvadError("A Mullvad account number has 16 digits.")
    old = device()
    if old and old.get("account") == account:
        return old
    tok = _req("POST", API + "/auth/v1/token", {"account_number": account})["access_token"]
    priv, pub = keypair()
    d = _req("POST", API + "/accounts/v1/devices", {"pubkey": pub, "hijack_dns": False}, token=tok)
    dev = {"account": account, "id": d.get("id"), "name": d.get("name"), "private_key": priv, "public_key": pub,
           "ipv4": d.get("ipv4_address"), "ipv6": d.get("ipv6_address")}
    store.write_json(_device_file(), dev)
    return dev


def logout():
    dev = device()
    if dev:
        try:
            tok = _req("POST", API + "/auth/v1/token", {"account_number": dev["account"]})["access_token"]
            _req("DELETE", f"{API}/accounts/v1/devices/{dev['id']}", token=tok)
        except Exception:
            pass
    try:
        os.remove(_device_file())
    except OSError:
        pass


# ---- relays ----
_relays = {}


def _fetch_relays(force=False):
    cache = store.path("cache", "mullvad_relays.json")
    c = store.read_json(cache, None)
    if c and not force and time.time() - c.get("t", 0) < RELAYS_TTL:
        return c["relays"]
    try:
        relays = _req("GET", RELAYS_URL)
        store.write_json(cache, {"t": time.time(), "relays": relays})
        return relays
    except Exception:
        if c:
            return c["relays"]
        seed = os.path.join(getattr(__import__("sys"), "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "assets", "mullvad_relays_seed.json")
        if os.path.exists(seed):
            with open(seed, encoding="utf-8") as f:
                return json.load(f)
        raise


def list_servers(force=False):
    out = []
    _relays.clear()
    for r in _fetch_relays(force):
        if not r.get("active") or r.get("type", "wireguard") != "wireguard":
            continue
        sid = "mv-" + r["hostname"]
        _relays[sid] = r
        cc = (r.get("country_code") or "xx").lower()
        out.append({"id": sid, "provider": "mullvad", "kind": "wireguard", "country_code": cc,
                    "country": r.get("country_name") or countries.name(cc), "city": r.get("city_name") or "",
                    "name": r["hostname"], "ping_ms": None, "load": None, "speed_note": "", "favorite": False})
    return out


def details(sid):
    r = _relays.get(sid)
    return {"host": r["ipv4_addr_in"], "port": WG_PORT} if r else None


def get_config(sid):
    dev = device()
    if not dev:
        raise MullvadError("Add your Mullvad account number in Settings → Providers.")
    r = _relays.get(sid)
    if not r:
        list_servers()
        r = _relays.get(sid)
    if not r:
        raise MullvadError("That Mullvad server is no longer listed.")
    addrs = ", ".join(a for a in (dev.get("ipv4"), dev.get("ipv6")) if a)
    return (f"[Interface]\nPrivateKey = {dev['private_key']}\nAddress = {addrs}\nDNS = {DNS}\n\n"
            f"[Peer]\nPublicKey = {r['pubkey']}\nAllowedIPs = 0.0.0.0/0, ::/0\n"
            f"Endpoint = {r['ipv4_addr_in']}:{WG_PORT}\n")

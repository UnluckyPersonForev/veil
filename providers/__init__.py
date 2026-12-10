"""Server providers: free (VPN Gate), Windscribe (imported confs), AirVPN, imported. One server dict shape per SPEC."""
import logging
from concurrent.futures import ThreadPoolExecutor

from . import mullvad, vpngate, airvpn, imported, windscribe, latency, countries
from .windscribe import WINDSCRIBE_CONFIG_URL

log = logging.getLogger("veil.providers")
_last = {}  # id -> server dict from the last merge


def all_servers(settings, favorites=(), force=False):
    """Merge every enabled provider. A failing provider is logged and skipped."""
    jobs = {"imported": imported.list_servers}
    if settings.get("free_enabled", True):
        jobs["free"] = lambda: vpngate.list_servers(force)
    if mullvad.device():
        jobs["mullvad"] = lambda: mullvad.list_servers(force)
    if settings.get("airvpn_key"):
        jobs["airvpn"] = lambda: airvpn.list_servers(force)
    out = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {k: ex.submit(f) for k, f in jobs.items()}
        for k, f in futs.items():
            try:
                out.extend(f.result())
            except Exception as e:
                log.warning("provider %s failed: %s", k, e)
    favs = set(favorites)
    for s in out:
        s["favorite"] = s["id"] in favs
        prev = _last.get(s["id"])
        if prev and s["ping_ms"] is None:
            s["ping_ms"] = prev.get("ping_ms")
    _last.clear(); _last.update({s["id"]: s for s in out})
    return out


def details(sid):
    """Private per-server info: {host, port, config_path, ...} or None."""
    if sid.startswith("free-"):
        return vpngate.details(sid)
    if sid.startswith("mv-"):
        return mullvad.details(sid)
    if sid.startswith("air-"):
        return airvpn.details(sid)
    if sid.startswith("imp-"):
        return imported.details(sid)
    return None


def get_server(sid):
    return _last.get(sid)


def measure_pings(servers):
    """Fill ping_ms in place for all servers (parallel); returns the list."""
    hosts = {s["id"]: (details(s["id"]) or {}).get("host") for s in servers}
    res = latency.ping_many([h for h in hosts.values() if h], use_cache=False)
    for s in servers:
        h = hosts.get(s["id"])
        if h:
            s["ping_ms"] = res.get(h)
    return servers


def fastest(servers):
    """Lowest-ping WireGuard server; free OpenVPN only if no WireGuard server answered."""
    wg = [s for s in servers if s["kind"] == "wireguard" and s.get("ping_ms") is not None]
    pool = wg or [s for s in servers if s.get("ping_ms") is not None]
    return min(pool, key=lambda s: s["ping_ms"]) if pool else None


def get_config(sid, settings):
    """(kind, config_text) to hand to the engine."""
    if sid.startswith("mv-"):
        return "wireguard", mullvad.get_config(sid)
    if sid.startswith("air-"):
        return "wireguard", airvpn.get_config(sid, settings.get("airvpn_key", ""))
    d = details(sid)
    if not d or not d.get("config_path"):
        raise KeyError(sid)   # bridge.friendly_error turns this into "no longer available"
    with open(d["config_path"], encoding="utf-8") as f:
        return ("openvpn" if sid.startswith("free-") else "wireguard"), f.read()


def remove_provider(name):
    if name in ("imported", "windscribe"):
        imported.remove(provider=name)
    elif name == "mullvad":
        mullvad.logout()
    elif name == "airvpn":
        airvpn.clear_cache()

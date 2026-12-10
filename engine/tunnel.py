"""One door to the engine: connect(server) / disconnect() / status().

server dict: {'kind': 'wireguard', 'config': <.conf text>}
          or {'kind': 'openvpn', 'ovpn': <path>} (or 'config' holding ovpn text).
Options (keyword args): kill_switch, allow_lan, dns (list overriding config DNS), mtu.
"""
import atexit
import os
import tempfile
import threading
import time

from . import firewall, netcfg, wg_nt
from .openvpn import OpenVPN, remote_of

_lock = threading.RLock()
_s = {"state": "disconnected", "kind": None, "since": None, "error": None,
      "adapter": None, "ovpn": None, "ovpn_tmp": None, "server": None}


def _kind(server):
    k = server.get("kind")
    if k:
        return k
    if server.get("ovpn"):
        return "openvpn"
    txt = server.get("config", "")
    return "wireguard" if "[Interface]" in txt else "openvpn"


def connect(server, kill_switch=False, allow_lan=False, dns=None, mtu=netcfg.DEFAULT_MTU, timeout=45):
    """Blocking bring-up. Raises on failure (and leaves everything torn down)."""
    with _lock:
        disconnect()
        _s.update(state="connecting", error=None, server=server, kind=_kind(server))
        try:
            if _s["kind"] == "wireguard":
                _connect_wg(server, kill_switch, allow_lan, dns, mtu)
            else:
                _connect_ovpn(server, kill_switch, allow_lan, timeout, dns)
            _s.update(state="connected", since=time.time())
        except Exception as e:
            _teardown()
            _s.update(state="error", error=str(e))
            raise


def _connect_wg(server, kill_switch, allow_lan, dns, mtu):
    conf = wg_nt.parse_conf(server["config"])
    buf, endpoints = wg_nt.build_config(conf)
    ad = wg_nt.Adapter()
    _s["adapter"] = ad
    ad.set_config(buf)
    ad.set_up(True)
    luid = ad.luid
    if kill_switch:
        ep_ip, ep_port = endpoints[0] if endpoints else (None, None)
        firewall.enable(luid, ep_ip, ep_port, allow_lan)
    iface = conf["interface"]
    netcfg.configure(luid, iface["addresses"], dns or iface["dns"], iface["dns_search"],
                     mtu or iface["mtu"] or netcfg.DEFAULT_MTU)


def _connect_ovpn(server, kill_switch, allow_lan, timeout, dns=None):
    path = server.get("ovpn")
    if not path:
        fd, path = tempfile.mkstemp(suffix=".ovpn", prefix="veil-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(server["config"])
        _s["ovpn_tmp"] = path
    before = set(netcfg.list_luids())
    vpn = OpenVPN(path)
    _s["ovpn"] = vpn
    vpn.start()
    vpn.wait(timeout)
    luid = netcfg.alias_to_luid(vpn_dev_node()) or next(iter(set(netcfg.list_luids()) - before), None)
    if dns and luid:   # e.g. the ad-blocking resolver; overrides what the server pushed
        try:
            netcfg.set_dns(luid, dns)
            netcfg.flush_dns()
        except Exception:
            pass
    if kill_switch:  # armed after connect: DNS for the remote runs in svchost, not openvpn.exe
        firewall.enable(luid, None, None, allow_lan, app_paths=[_ovpn_exe()])


def _ovpn_exe():
    from .openvpn import exe_path
    return exe_path()


def vpn_dev_node():
    from .openvpn import DEV_NODE
    return DEV_NODE


def _teardown():
    firewall.disable()
    if _s["ovpn"]:
        _s["ovpn"].stop()
    if _s["adapter"]:
        _s["adapter"].close()  # removes adapter, its routes and addresses
        netcfg.flush_dns()
    if _s["ovpn_tmp"]:
        try:
            os.remove(_s["ovpn_tmp"])
        except OSError:
            pass
    _s.update(adapter=None, ovpn=None, ovpn_tmp=None, since=None)


def disconnect():
    with _lock:
        if _s["state"] in ("disconnected",) and not (_s["adapter"] or _s["ovpn"]):
            return
        _s["state"] = "disconnecting"
        _teardown()
        _s.update(state="disconnected", server=None)


def status():
    """{state, rx, tx, since, handshake, error, kind}. Cheap: one ioctl or one small file read."""
    st = {"state": _s["state"], "rx": 0, "tx": 0, "since": _s["since"], "handshake": None,
          "error": _s["error"], "kind": _s["kind"]}
    try:
        if _s["adapter"]:
            st.update(_s["adapter"].stats())
        elif _s["ovpn"]:
            if _s["state"] == "connected" and not _s["ovpn"].alive():
                st["state"] = "error"
                st["error"] = "OpenVPN process exited"
            st.update(_s["ovpn"].stats())
    except OSError as e:
        st["error"] = str(e)
    return st


atexit.register(disconnect)

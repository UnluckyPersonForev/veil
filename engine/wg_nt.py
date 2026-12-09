"""ctypes binding for wireguard-nt 1.1 (bin/wireguard.dll) + .conf parsing.

The data plane runs entirely in the kernel driver; Python only configures it
and polls counters (one WireGuardGetConfiguration call per poll).
"""
import base64
import ctypes
import os
import socket
import struct
import sys
from ctypes import wintypes as wt

KEY_LEN = 32
AF_INET, AF_INET6 = 2, 23

# flags (wireguard.h)
PEER_HAS_PUBLIC_KEY = 1 << 0
PEER_HAS_PRESHARED_KEY = 1 << 1
PEER_HAS_PERSISTENT_KEEPALIVE = 1 << 2
PEER_HAS_ENDPOINT = 1 << 3
PEER_REPLACE_ALLOWED_IPS = 1 << 5
IF_HAS_PUBLIC_KEY = 1 << 0
IF_HAS_PRIVATE_KEY = 1 << 1
IF_HAS_LISTEN_PORT = 1 << 2
IF_REPLACE_PEERS = 1 << 3
ADAPTER_STATE_DOWN, ADAPTER_STATE_UP = 0, 1
ERROR_MORE_DATA = 234

ADAPTER_NAME = "Veil"
TUNNEL_TYPE = "Veil"
ADAPTER_GUID = "{6B1F3A52-5E0C-4C1B-9D7A-56E11C0FAE01}"


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def from_str(cls, s):
        import uuid
        u = uuid.UUID(s.strip("{}"))
        g = cls()
        ctypes.memmove(ctypes.byref(g), u.bytes_le, 16)
        return g


class SOCKADDR_INET(ctypes.Union):
    """SOCKADDR_IN / SOCKADDR_IN6 / si_family; 28 bytes, 4-aligned."""
    _fields_ = [("raw", ctypes.c_ubyte * 28), ("_align", ctypes.c_uint32 * 7), ("si_family", ctypes.c_ushort)]


def make_sockaddr(ip, port=0):
    """Fill SOCKADDR_INET; port goes in network byte order."""
    sa = SOCKADDR_INET()
    if ":" in ip:
        data = struct.pack("<H", AF_INET6) + struct.pack("!H", port) + b"\0" * 4 + socket.inet_pton(socket.AF_INET6, ip) + b"\0" * 4
    else:
        data = struct.pack("<H", AF_INET) + struct.pack("!H", port) + socket.inet_aton(ip) + b"\0" * 8
    ctypes.memmove(sa.raw, data, len(data))
    return sa


def parse_sockaddr(sa):
    b = bytes(sa.raw)
    fam = struct.unpack_from("<H", b)[0]
    port = struct.unpack_from("!H", b, 2)[0]
    if fam == AF_INET:
        return socket.inet_ntoa(b[4:8]), port
    if fam == AF_INET6:
        return socket.inet_ntop(socket.AF_INET6, b[8:24]), port
    return None, 0


class _Addr(ctypes.Union):
    _fields_ = [("V4", ctypes.c_ubyte * 4), ("V6", ctypes.c_ubyte * 16), ("_a", ctypes.c_uint32 * 4)]


class WIREGUARD_ALLOWED_IP(ctypes.Structure):
    _fields_ = [("Address", _Addr), ("AddressFamily", ctypes.c_ushort), ("Cidr", ctypes.c_ubyte),
                ("Flags", ctypes.c_uint32)]


class WIREGUARD_PEER(ctypes.Structure):
    _fields_ = [("Flags", ctypes.c_uint32), ("Reserved", wt.DWORD),
                ("PublicKey", ctypes.c_ubyte * KEY_LEN), ("PresharedKey", ctypes.c_ubyte * KEY_LEN),
                ("PersistentKeepalive", wt.WORD), ("Endpoint", SOCKADDR_INET),
                ("TxBytes", ctypes.c_uint64), ("RxBytes", ctypes.c_uint64), ("LastHandshake", ctypes.c_uint64),
                ("AllowedIPsCount", wt.DWORD)]


class WIREGUARD_INTERFACE(ctypes.Structure):
    _fields_ = [("Flags", ctypes.c_uint32), ("ListenPort", wt.WORD),
                ("PrivateKey", ctypes.c_ubyte * KEY_LEN), ("PublicKey", ctypes.c_ubyte * KEY_LEN),
                ("PeersCount", wt.DWORD), ("_pad", ctypes.c_uint32)]  # ALIGNED(8) tail padding


# ALIGNED(8) layouts on x64, checked against wireguard.h
assert ctypes.sizeof(SOCKADDR_INET) == 28
assert ctypes.sizeof(WIREGUARD_ALLOWED_IP) == 24
assert WIREGUARD_ALLOWED_IP.AddressFamily.offset == 16 and WIREGUARD_ALLOWED_IP.Flags.offset == 20
assert ctypes.sizeof(WIREGUARD_PEER) == 136
assert WIREGUARD_PEER.Endpoint.offset == 76 and WIREGUARD_PEER.TxBytes.offset == 104
assert WIREGUARD_PEER.AllowedIPsCount.offset == 128
assert ctypes.sizeof(WIREGUARD_INTERFACE) == 80
assert WIREGUARD_INTERFACE.PrivateKey.offset == 6 and WIREGUARD_INTERFACE.PeersCount.offset == 72


# ---------------------------------------------------------------- conf parsing
def decode_key(b64):
    raw = base64.b64decode(b64.strip(), validate=True)
    if len(raw) != KEY_LEN:
        raise ValueError("WireGuard key must be 32 bytes")
    return raw


def _split(v):
    return [x.strip() for x in v.split(",") if x.strip()]


def split_endpoint(ep):
    ep = ep.strip()
    if ep.startswith("["):
        host, _, port = ep[1:].partition("]:")
    else:
        host, _, port = ep.rpartition(":")
    return host, int(port)


def parse_conf(text):
    """Standard wg-quick .conf -> {'interface': {...}, 'peers': [...]}."""
    iface = {"private_key": None, "addresses": [], "dns": [], "dns_search": [], "mtu": None, "listen_port": 0}
    peers, cur = [], None
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            sec = line.strip("[]").strip().lower()
            if sec == "peer":
                cur = {"public_key": None, "preshared_key": None, "allowed_ips": [], "endpoint": None, "keepalive": 0}
                peers.append(cur)
            else:
                cur = None if sec == "interface" else "skip"
            continue
        if "=" not in line:
            continue
        k, v = (s.strip() for s in line.split("=", 1))
        k = k.lower()
        if cur is None:
            if k == "privatekey":
                iface["private_key"] = v
            elif k == "address":
                iface["addresses"] += _split(v)
            elif k == "dns":
                for x in _split(v):
                    try:
                        socket.inet_pton(socket.AF_INET6 if ":" in x else socket.AF_INET, x)
                        iface["dns"].append(x)
                    except OSError:
                        iface["dns_search"].append(x)
            elif k == "mtu":
                iface["mtu"] = int(v)
            elif k == "listenport":
                iface["listen_port"] = int(v)
        elif cur != "skip":
            if k == "publickey":
                cur["public_key"] = v
            elif k == "presharedkey":
                cur["preshared_key"] = v
            elif k == "allowedips":
                cur["allowed_ips"] += _split(v)
            elif k == "endpoint":
                cur["endpoint"] = split_endpoint(v)
            elif k == "persistentkeepalive":
                cur["keepalive"] = 0 if v.lower() == "off" else int(v)
    if not iface["private_key"]:
        raise ValueError("config has no PrivateKey")
    if not peers or not all(p["public_key"] for p in peers):
        raise ValueError("config has no valid [Peer]")
    decode_key(iface["private_key"])
    return {"interface": iface, "peers": peers}


def resolve_host(host, port):
    """Endpoint host -> IP literal (IPv4 preferred)."""
    try:
        socket.inet_pton(socket.AF_INET6 if ":" in host else socket.AF_INET, host)
        return host
    except OSError:
        pass
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_DGRAM)
    infos.sort(key=lambda i: i[0] != socket.AF_INET)
    return infos[0][4][0]


def _allowed_ip(cidr):
    addr, _, bits = cidr.partition("/")
    a = WIREGUARD_ALLOWED_IP()
    if ":" in addr:
        raw = socket.inet_pton(socket.AF_INET6, addr)
        a.AddressFamily, a.Cidr = AF_INET6, int(bits or 128)
        ctypes.memmove(a.Address.V6, raw, 16)
    else:
        raw = socket.inet_aton(addr)
        a.AddressFamily, a.Cidr = AF_INET, int(bits or 32)
        ctypes.memmove(a.Address.V4, raw, 4)
    return a


def build_config(conf, resolve=resolve_host):
    """Kernel config buffer: INTERFACE, then per peer PEER + its ALLOWED_IPs.
    Returns (bytes, endpoints[(ip, port)])."""
    iface = conf["interface"]
    hdr = WIREGUARD_INTERFACE()
    hdr.Flags = IF_HAS_PRIVATE_KEY | IF_REPLACE_PEERS
    ctypes.memmove(hdr.PrivateKey, decode_key(iface["private_key"]), KEY_LEN)
    if iface.get("listen_port"):
        hdr.Flags |= IF_HAS_LISTEN_PORT
        hdr.ListenPort = iface["listen_port"]
    hdr.PeersCount = len(conf["peers"])
    parts, endpoints = [bytes(hdr)], []
    for p in conf["peers"]:
        peer = WIREGUARD_PEER()
        peer.Flags = PEER_HAS_PUBLIC_KEY | PEER_REPLACE_ALLOWED_IPS
        ctypes.memmove(peer.PublicKey, decode_key(p["public_key"]), KEY_LEN)
        if p.get("preshared_key"):
            peer.Flags |= PEER_HAS_PRESHARED_KEY
            ctypes.memmove(peer.PresharedKey, decode_key(p["preshared_key"]), KEY_LEN)
        if p.get("keepalive"):
            peer.Flags |= PEER_HAS_PERSISTENT_KEEPALIVE
            peer.PersistentKeepalive = p["keepalive"]
        if p.get("endpoint"):
            host, port = p["endpoint"]
            ip = resolve(host, port)
            peer.Flags |= PEER_HAS_ENDPOINT
            peer.Endpoint = make_sockaddr(ip, port)
            endpoints.append((ip, port))
        peer.AllowedIPsCount = len(p["allowed_ips"])
        parts.append(bytes(peer))
        parts += [bytes(_allowed_ip(c)) for c in p["allowed_ips"]]
    return b"".join(parts), endpoints


# ---------------------------------------------------------------- dll
def resource_dir():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


_dll = None


def dll():
    global _dll
    if _dll is None:
        d = ctypes.WinDLL(os.path.join(resource_dir(), "bin", "wireguard.dll"), use_last_error=True)
        H, B = ctypes.c_void_p, wt.BOOL
        d.WireGuardCreateAdapter.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.POINTER(GUID)]
        d.WireGuardCreateAdapter.restype = H
        d.WireGuardOpenAdapter.argtypes = [wt.LPCWSTR]
        d.WireGuardOpenAdapter.restype = H
        d.WireGuardCloseAdapter.argtypes = [H]
        d.WireGuardCloseAdapter.restype = None
        d.WireGuardGetAdapterLUID.argtypes = [H, ctypes.POINTER(ctypes.c_uint64)]
        d.WireGuardGetAdapterLUID.restype = None
        d.WireGuardGetRunningDriverVersion.argtypes = []
        d.WireGuardGetRunningDriverVersion.restype = wt.DWORD
        d.WireGuardSetAdapterState.argtypes = [H, ctypes.c_int]
        d.WireGuardSetAdapterState.restype = B
        d.WireGuardSetAdapterLogging.argtypes = [H, ctypes.c_int]
        d.WireGuardSetAdapterLogging.restype = B
        d.WireGuardSetConfiguration.argtypes = [H, ctypes.c_void_p, wt.DWORD]
        d.WireGuardSetConfiguration.restype = B
        d.WireGuardGetConfiguration.argtypes = [H, ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
        d.WireGuardGetConfiguration.restype = B
        _dll = d
    return _dll


def _err(what):
    e = ctypes.get_last_error()
    return OSError(e, f"{what} failed: {ctypes.FormatError(e).strip()}")


class Adapter:
    """One wireguard-nt adapter. close() removes it."""

    def __init__(self, name=ADAPTER_NAME):
        d = dll()
        g = GUID.from_str(ADAPTER_GUID)
        self.handle = d.WireGuardCreateAdapter(name, TUNNEL_TYPE, ctypes.byref(g))
        if not self.handle:
            raise _err("WireGuardCreateAdapter")
        d.WireGuardSetAdapterLogging(self.handle, 1)

    @property
    def luid(self):
        v = ctypes.c_uint64()
        dll().WireGuardGetAdapterLUID(self.handle, ctypes.byref(v))
        return v.value

    def set_config(self, buf):
        b = ctypes.create_string_buffer(buf, len(buf))
        if not dll().WireGuardSetConfiguration(self.handle, b, len(buf)):
            raise _err("WireGuardSetConfiguration")

    def set_up(self, up=True):
        if not dll().WireGuardSetAdapterState(self.handle, ADAPTER_STATE_UP if up else ADAPTER_STATE_DOWN):
            raise _err("WireGuardSetAdapterState")

    def stats(self):
        """{'rx','tx','handshake' (unix seconds or None)} summed over peers."""
        size = wt.DWORD(4096)
        while True:
            buf = ctypes.create_string_buffer(size.value)
            if dll().WireGuardGetConfiguration(self.handle, buf, ctypes.byref(size)):
                break
            if ctypes.get_last_error() != ERROR_MORE_DATA:
                raise _err("WireGuardGetConfiguration")
        return parse_config_stats(buf.raw[:size.value])

    def close(self):
        if self.handle:
            dll().WireGuardCloseAdapter(self.handle)
            self.handle = None


def parse_config_stats(raw):
    iface = WIREGUARD_INTERFACE.from_buffer_copy(raw, 0)
    off, rx, tx, hs = ctypes.sizeof(WIREGUARD_INTERFACE), 0, 0, 0
    for _ in range(iface.PeersCount):
        p = WIREGUARD_PEER.from_buffer_copy(raw, off)
        rx += p.RxBytes
        tx += p.TxBytes
        hs = max(hs, p.LastHandshake)
        off += ctypes.sizeof(WIREGUARD_PEER) + p.AllowedIPsCount * ctypes.sizeof(WIREGUARD_ALLOWED_IP)
    handshake = (hs / 1e7 - 11644473600) if hs else None
    return {"rx": rx, "tx": tx, "handshake": handshake}


def delete_driver():
    """Remove the WireGuard driver from Windows (only when uninstalling; no adapters may exist)."""
    f = dll().WireGuardDeleteDriver
    f.restype = ctypes.c_bool
    return bool(f())

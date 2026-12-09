"""Parallel latency measurement: ICMP (IcmpSendEcho) with TCP:443 connect fallback."""
import ctypes, socket, struct, time
from concurrent.futures import ThreadPoolExecutor

TIMEOUT_MS = 800
_cache = {}  # host -> (ms|None, t)
CACHE_TTL = 120


class _IPOPT(ctypes.Structure):
    _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]


class _ECHO_REPLY(ctypes.Structure):
    _fields_ = [("Address", ctypes.c_ulong), ("Status", ctypes.c_ulong), ("RoundTripTime", ctypes.c_ulong),
                ("DataSize", ctypes.c_ushort), ("Reserved", ctypes.c_ushort), ("Data", ctypes.c_void_p),
                ("Options", _IPOPT)]


try:
    _ip = ctypes.WinDLL("iphlpapi")
    _ip.IcmpCreateFile.restype = ctypes.c_void_p
    _ip.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
    _ip.IcmpSendEcho.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ushort,
                                 ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    _ip.IcmpSendEcho.restype = ctypes.c_ulong
except (OSError, AttributeError):
    _ip = None


def resolve(host):
    """DNS name or IPv4 literal -> IPv4 string, or None."""
    try:
        return socket.gethostbyname(host)
    except OSError:
        return None


def icmp_ping(ip, timeout_ms=TIMEOUT_MS):
    if not _ip:
        return None
    h = _ip.IcmpCreateFile()
    if not h or h == ctypes.c_void_p(-1).value:
        return None
    try:
        payload = b"veil-ping-veil-ping-veil-ping-12"
        buf = ctypes.create_string_buffer(ctypes.sizeof(_ECHO_REPLY) + len(payload) + 8)
        addr = struct.unpack("<L", socket.inet_aton(ip))[0]
        n = _ip.IcmpSendEcho(h, addr, payload, len(payload), None, buf, len(buf), timeout_ms)
        if n:
            rep = _ECHO_REPLY.from_buffer(buf)
            if rep.Status == 0:
                return max(1, int(rep.RoundTripTime))
        return None
    finally:
        _ip.IcmpCloseHandle(h)


def tcp_ping(ip, port=443, timeout_ms=TIMEOUT_MS):
    t = time.perf_counter()
    try:
        with socket.create_connection((ip, port), timeout=timeout_ms / 1000):
            return max(1, int((time.perf_counter() - t) * 1000))
    except OSError:
        return None


def ping(host, timeout_ms=TIMEOUT_MS, use_cache=True):
    """Return round-trip ms or None. host may be DNS name or IP."""
    now = time.time()
    c = _cache.get(host)
    if use_cache and c and now - c[1] < CACHE_TTL:
        return c[0]
    ip = resolve(host)
    ms = None
    if ip:
        ms = icmp_ping(ip, timeout_ms)
        if ms is None:
            ms = tcp_ping(ip, 443, timeout_ms)
    _cache[host] = (ms, now)
    return ms


def ping_many(hosts, timeout_ms=TIMEOUT_MS, workers=64, use_cache=True):
    """{host: ms|None} for every unique host, measured in parallel."""
    uniq = list(dict.fromkeys(h for h in hosts if h))
    if not uniq:
        return {}
    with ThreadPoolExecutor(max_workers=min(workers, len(uniq))) as ex:
        res = ex.map(lambda h: ping(h, timeout_ms, use_cache), uniq)
        return dict(zip(uniq, res))

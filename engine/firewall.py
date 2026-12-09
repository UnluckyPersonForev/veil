"""WFP kill switch (fwpuclnt.dll). Dynamic session: every object vanishes
when the engine handle closes, including when the process crashes."""
import ctypes
import ipaddress
import socket
import uuid
from ctypes import wintypes as wt

from .wg_nt import GUID

# ---------------------------------------------------------------- constants
SESSION_FLAG_DYNAMIC = 0x1
RPC_C_AUTHN_DEFAULT = 0xFFFFFFFF
FWP_EMPTY, FWP_UINT8, FWP_UINT16, FWP_UINT32, FWP_UINT64 = 0, 1, 2, 3, 4
FWP_BYTE_ARRAY16_TYPE, FWP_BYTE_BLOB_TYPE = 11, 12
FWP_V4_ADDR_MASK, FWP_V6_ADDR_MASK = 0x100, 0x101
FWP_MATCH_EQUAL, FWP_MATCH_FLAGS_ALL_SET = 0, 6
FWP_ACTION_BLOCK, FWP_ACTION_PERMIT = 0x1001, 0x1002
FWP_CONDITION_FLAG_IS_LOOPBACK = 0x1
IPPROTO_ICMPV6, IPPROTO_TCP, IPPROTO_UDP = 58, 6, 17


def G(s):
    return GUID.from_str(s)


LAYER_CONNECT_V4 = "c38d57d1-05a7-4c33-904f-7fbceee60e82"
LAYER_CONNECT_V6 = "4a72393b-319f-44bc-84c3-ba54dcb3b6b4"
LAYER_RECV_V4 = "e1cd9fe7-f4b5-4273-96c0-592e487b8650"
LAYER_RECV_V6 = "a3b42c97-9f04-4672-b87e-cee9c483257f"
COND_LOCAL_INTERFACE = "4cd62a49-59c3-4969-b7f3-bda5d32890a4"
COND_REMOTE_ADDRESS = "b235ae9a-1d64-49b8-a44c-5ff3d9095045"
COND_REMOTE_PORT = "c35a604d-d22b-4e1a-91b4-68f674ee674b"
COND_LOCAL_PORT = "0c1ba1af-5765-453f-af22-a8f791ac775b"  # = ICMP type at ALE
COND_PROTOCOL = "3971ef2b-623e-4f9a-8cb1-6e79b806b9a7"
COND_FLAGS = "632ce23b-5167-435c-86d7-e903684aa80c"
COND_APP_ID = "d78e1e87-8644-4ea5-9437-d809ecefc971"

PROVIDER_KEY = "5c1e4b0e-3f0b-4f36-9a5e-7e11a0c0f001"
SUBLAYER_KEY = "5c1e4b0e-3f0b-4f36-9a5e-7e11a0c0f002"

# weights inside our sublayer (higher evaluated first)
W_TUNNEL, W_BLOCK_DNS, W_PERMIT, W_BLOCK = 15, 13, 12, 0

LAN_V4 = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "224.0.0.0/4", "255.255.255.255/32"]
LAN_V6 = ["fe80::/10", "fc00::/7", "ff00::/8"]


# ---------------------------------------------------------------- structs
class FWPM_DISPLAY_DATA0(ctypes.Structure):
    _fields_ = [("name", wt.LPWSTR), ("description", wt.LPWSTR)]


class FWP_BYTE_BLOB(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class FWP_V4_ADDR_AND_MASK(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint32), ("mask", ctypes.c_uint32)]  # host byte order


class FWP_V6_ADDR_AND_MASK(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_ubyte * 16), ("prefixLength", ctypes.c_ubyte)]


class _ValueUnion(ctypes.Union):
    _fields_ = [("uint8", ctypes.c_uint8), ("uint16", ctypes.c_uint16), ("uint32", ctypes.c_uint32),
                ("uint64", ctypes.POINTER(ctypes.c_uint64)), ("ptr", ctypes.c_void_p)]


class FWP_VALUE0(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("u", _ValueUnion)]


FWP_CONDITION_VALUE0 = FWP_VALUE0  # same layout


class FWPM_FILTER_CONDITION0(ctypes.Structure):
    _fields_ = [("fieldKey", GUID), ("matchType", ctypes.c_int), ("conditionValue", FWP_CONDITION_VALUE0)]


class FWPM_ACTION0(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("filterType", GUID)]


class _CtxUnion(ctypes.Union):
    _fields_ = [("rawContext", ctypes.c_uint64), ("providerContextKey", GUID)]


class FWPM_FILTER0(ctypes.Structure):
    _fields_ = [("filterKey", GUID), ("displayData", FWPM_DISPLAY_DATA0), ("flags", ctypes.c_uint32),
                ("providerKey", ctypes.POINTER(GUID)), ("providerData", FWP_BYTE_BLOB), ("layerKey", GUID),
                ("subLayerKey", GUID), ("weight", FWP_VALUE0), ("numFilterConditions", ctypes.c_uint32),
                ("filterCondition", ctypes.POINTER(FWPM_FILTER_CONDITION0)), ("action", FWPM_ACTION0),
                ("ctx", _CtxUnion), ("reserved", ctypes.POINTER(GUID)), ("filterId", ctypes.c_uint64),
                ("effectiveWeight", FWP_VALUE0)]


class FWPM_SESSION0(ctypes.Structure):
    _fields_ = [("sessionKey", GUID), ("displayData", FWPM_DISPLAY_DATA0), ("flags", ctypes.c_uint32),
                ("txnWaitTimeoutInMSec", ctypes.c_uint32), ("processId", wt.DWORD), ("sid", ctypes.c_void_p),
                ("username", wt.LPWSTR), ("kernelMode", wt.BOOL)]


class FWPM_PROVIDER0(ctypes.Structure):
    _fields_ = [("providerKey", GUID), ("displayData", FWPM_DISPLAY_DATA0), ("flags", ctypes.c_uint32),
                ("providerData", FWP_BYTE_BLOB), ("serviceName", wt.LPWSTR)]


class FWPM_SUBLAYER0(ctypes.Structure):
    _fields_ = [("subLayerKey", GUID), ("displayData", FWPM_DISPLAY_DATA0), ("flags", ctypes.c_uint32),
                ("providerKey", ctypes.POINTER(GUID)), ("providerData", FWP_BYTE_BLOB), ("weight", ctypes.c_uint16)]


# x64 sizes from fwpmtypes.h / fwptypes.h
assert ctypes.sizeof(FWP_VALUE0) == 16
assert ctypes.sizeof(FWPM_FILTER_CONDITION0) == 40
assert ctypes.sizeof(FWPM_ACTION0) == 20
assert ctypes.sizeof(FWPM_FILTER0) == 200
assert FWPM_FILTER0.weight.offset == 96 and FWPM_FILTER0.action.offset == 128
assert FWPM_FILTER0.filterId.offset == 176
assert ctypes.sizeof(FWPM_SESSION0) == 72
assert ctypes.sizeof(FWPM_PROVIDER0) == 64
assert ctypes.sizeof(FWPM_SUBLAYER0) == 72
assert ctypes.sizeof(FWP_V6_ADDR_AND_MASK) == 17


# ---------------------------------------------------------------- condition builders
class _Keep:
    """Holds ctypes objects alive until the filter is added."""

    def __init__(self):
        self.objs = []

    def __call__(self, o):
        self.objs.append(o)
        return o


def cond(field, value_type, value, keep, match=FWP_MATCH_EQUAL):
    c = FWPM_FILTER_CONDITION0(fieldKey=G(field), matchType=match)
    c.conditionValue.type = value_type
    if value_type == FWP_UINT8:
        c.conditionValue.u.uint8 = value
    elif value_type == FWP_UINT16:
        c.conditionValue.u.uint16 = value
    elif value_type == FWP_UINT32:
        c.conditionValue.u.uint32 = value
    elif value_type == FWP_UINT64:
        c.conditionValue.u.uint64 = ctypes.pointer(keep(ctypes.c_uint64(value)))
    else:
        c.conditionValue.u.ptr = ctypes.cast(ctypes.pointer(keep(value)), ctypes.c_void_p)
    return c


def addr_cond(cidr, keep):
    net = ipaddress.ip_network(cidr, strict=False)
    if net.version == 4:
        v = FWP_V4_ADDR_AND_MASK(int(net.network_address), int(net.netmask))
        return cond(COND_REMOTE_ADDRESS, FWP_V4_ADDR_MASK, v, keep)
    v = FWP_V6_ADDR_AND_MASK(prefixLength=net.prefixlen)
    ctypes.memmove(v.addr, net.network_address.packed, 16)
    return cond(COND_REMOTE_ADDRESS, FWP_V6_ADDR_MASK, v, keep)


def plan(tunnel_luids, endpoint_ip=None, endpoint_port=None, allow_lan=False, app_ids=()):
    """Pure description of the rule set: list of (name, layers, weight, action, [cond-spec]).
    cond-spec = (kind, args) so it can be unit tested without WFP."""
    v4 = [LAYER_CONNECT_V4, LAYER_RECV_V4]
    v6 = [LAYER_CONNECT_V6, LAYER_RECV_V6]
    rules = []
    for luid in tunnel_luids:
        rules.append(("tunnel interface", v4 + v6, W_TUNNEL, FWP_ACTION_PERMIT, [("luid", luid)]))
    for app in app_ids:
        rules.append(("tunnel app", v4 + v6, W_TUNNEL, FWP_ACTION_PERMIT, [("app", app)]))
    rules.append(("block dns", v4 + v6, W_BLOCK_DNS, FWP_ACTION_BLOCK, [("rport", 53)]))
    rules.append(("loopback", v4 + v6, W_PERMIT, FWP_ACTION_PERMIT, [("loopback", None)]))
    if endpoint_ip:
        fam = v6 if ":" in endpoint_ip else v4
        rules.append(("endpoint", fam, W_PERMIT, FWP_ACTION_PERMIT,
                      [("addr", endpoint_ip), ("proto", IPPROTO_UDP), ("rport", endpoint_port)]))
    rules.append(("dhcp", v4, W_PERMIT, FWP_ACTION_PERMIT, [("proto", IPPROTO_UDP), ("lport", 68), ("rport", 67)]))
    rules.append(("dhcpv6", v6, W_PERMIT, FWP_ACTION_PERMIT, [("proto", IPPROTO_UDP), ("lport", 546), ("rport", 547)]))
    for t in (133, 134, 135, 136, 137):  # RS, RA, NS, NA, Redirect
        rules.append((f"ndp {t}", v6, W_PERMIT, FWP_ACTION_PERMIT, [("proto", IPPROTO_ICMPV6), ("lport", t)]))
    if allow_lan:
        for c in LAN_V4:
            rules.append((f"lan {c}", v4, W_PERMIT, FWP_ACTION_PERMIT, [("addr", c)]))
        for c in LAN_V6:
            rules.append((f"lan {c}", v6, W_PERMIT, FWP_ACTION_PERMIT, [("addr", c)]))
    rules.append(("block all", v4 + v6, W_BLOCK, FWP_ACTION_BLOCK, []))
    return rules


def _conds(specs, keep):
    out = []
    for kind, arg in specs:
        if kind == "luid":
            out.append(cond(COND_LOCAL_INTERFACE, FWP_UINT64, arg, keep))
        elif kind == "app":
            out.append(cond(COND_APP_ID, FWP_BYTE_BLOB_TYPE, arg, keep))
        elif kind == "rport":
            out.append(cond(COND_REMOTE_PORT, FWP_UINT16, arg, keep))
        elif kind == "lport":
            out.append(cond(COND_LOCAL_PORT, FWP_UINT16, arg, keep))
        elif kind == "proto":
            out.append(cond(COND_PROTOCOL, FWP_UINT8, arg, keep))
        elif kind == "addr":
            out.append(addr_cond(arg if "/" in arg else arg + ("/128" if ":" in arg else "/32"), keep))
        elif kind == "loopback":
            out.append(cond(COND_FLAGS, FWP_UINT32, FWP_CONDITION_FLAG_IS_LOOPBACK, keep, FWP_MATCH_FLAGS_ALL_SET))
    return out


def build_filter(name, layer, weight, action, specs, keep):
    conds = _conds(specs, keep)
    f = FWPM_FILTER0()
    ctypes.memmove(ctypes.byref(f.filterKey), uuid.uuid4().bytes_le, 16)
    f.displayData.name = keep(ctypes.create_unicode_buffer("Veil " + name)).value
    f.providerKey = ctypes.pointer(keep(G(PROVIDER_KEY)))
    f.layerKey = G(layer)
    f.subLayerKey = G(SUBLAYER_KEY)
    f.weight.type = FWP_UINT8
    f.weight.u.uint8 = weight
    f.numFilterConditions = len(conds)
    if conds:
        arr = keep((FWPM_FILTER_CONDITION0 * len(conds))(*conds))
        f.filterCondition = ctypes.cast(arr, ctypes.POINTER(FWPM_FILTER_CONDITION0))
    f.action.type = action
    return f


# ---------------------------------------------------------------- engine
_fw = None


def fwp():
    global _fw
    if _fw is None:
        d = ctypes.WinDLL("fwpuclnt.dll", use_last_error=True)
        H, P = wt.HANDLE, ctypes.POINTER
        sig = {
            "FwpmEngineOpen0": [wt.LPCWSTR, ctypes.c_uint32, ctypes.c_void_p, P(FWPM_SESSION0), P(H)],
            "FwpmEngineClose0": [H],
            "FwpmTransactionBegin0": [H, ctypes.c_uint32],
            "FwpmTransactionCommit0": [H],
            "FwpmTransactionAbort0": [H],
            "FwpmProviderAdd0": [H, P(FWPM_PROVIDER0), ctypes.c_void_p],
            "FwpmSubLayerAdd0": [H, P(FWPM_SUBLAYER0), ctypes.c_void_p],
            "FwpmFilterAdd0": [H, P(FWPM_FILTER0), ctypes.c_void_p, P(ctypes.c_uint64)],
            "FwpmGetAppIdFromFileName0": [wt.LPCWSTR, P(P(FWP_BYTE_BLOB))],
            "FwpmFreeMemory0": [P(ctypes.c_void_p)],
        }
        for n, a in sig.items():
            getattr(d, n).argtypes = a
            getattr(d, n).restype = wt.DWORD
        d.FwpmFreeMemory0.restype = None
        _fw = d
    return _fw


def _ok(rc, what):
    if rc:
        raise OSError(rc, f"{what} failed: 0x{rc:08x}")


def app_id(path):
    """FWP_BYTE_BLOB copy of the app id for an executable path."""
    p = ctypes.POINTER(FWP_BYTE_BLOB)()
    _ok(fwp().FwpmGetAppIdFromFileName0(path, ctypes.byref(p)), "FwpmGetAppIdFromFileName0")
    data = ctypes.string_at(p.contents.data, p.contents.size)
    fwp().FwpmFreeMemory0(ctypes.byref(ctypes.cast(p, ctypes.c_void_p)))
    buf = ctypes.create_string_buffer(data, len(data))
    blob = FWP_BYTE_BLOB(len(data), ctypes.cast(buf, ctypes.c_void_p))
    blob._buf = buf
    return blob


_engine = None


def enable(tunnel_luid, endpoint_ip=None, endpoint_port=None, allow_lan=False, app_paths=(), extra_luids=()):
    """Turn the kill switch on (replacing any previous rule set)."""
    global _engine
    disable()
    keep = _Keep()
    sess = FWPM_SESSION0(flags=SESSION_FLAG_DYNAMIC)
    sess.displayData.name = "Veil kill switch"
    h = wt.HANDLE()
    _ok(fwp().FwpmEngineOpen0(None, RPC_C_AUTHN_DEFAULT, None, ctypes.byref(sess), ctypes.byref(h)), "FwpmEngineOpen0")
    try:
        _ok(fwp().FwpmTransactionBegin0(h, 0), "FwpmTransactionBegin0")
        prov = FWPM_PROVIDER0(providerKey=G(PROVIDER_KEY))
        prov.displayData.name = "Veil"
        _ok(fwp().FwpmProviderAdd0(h, ctypes.byref(prov), None), "FwpmProviderAdd0")
        sub = FWPM_SUBLAYER0(subLayerKey=G(SUBLAYER_KEY), weight=0xFFFF)
        sub.displayData.name = "Veil kill switch"
        sub.providerKey = ctypes.pointer(keep(G(PROVIDER_KEY)))
        _ok(fwp().FwpmSubLayerAdd0(h, ctypes.byref(sub), None), "FwpmSubLayerAdd0")
        apps = [keep(app_id(p)) for p in app_paths]
        luids = [l for l in [tunnel_luid, *extra_luids] if l]
        for name, layers, weight, action, specs in plan(luids, endpoint_ip, endpoint_port, allow_lan, apps):
            for layer in layers:
                f = build_filter(name, layer, weight, action, specs, keep)
                fid = ctypes.c_uint64()
                _ok(fwp().FwpmFilterAdd0(h, ctypes.byref(f), None, ctypes.byref(fid)), f"FwpmFilterAdd0({name})")
        _ok(fwp().FwpmTransactionCommit0(h), "FwpmTransactionCommit0")
    except Exception:
        fwp().FwpmTransactionAbort0(h)
        fwp().FwpmEngineClose0(h)
        raise
    _engine = h


def disable():
    """Closing the dynamic session deletes every filter we added."""
    global _engine
    if _engine:
        fwp().FwpmEngineClose0(_engine)
        _engine = None


def is_enabled():
    return _engine is not None

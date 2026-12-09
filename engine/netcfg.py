"""IP Helper (iphlpapi) configuration of the tunnel interface: addresses,
split-default routes, metric, MTU, DNS."""
import ctypes
import ipaddress
import subprocess
from ctypes import wintypes as wt

from .wg_nt import SOCKADDR_INET, GUID, make_sockaddr, AF_INET, AF_INET6

DEFAULT_MTU = 1420
ERROR_OBJECT_ALREADY_EXISTS = 5010
NO_WINDOW = 0x08000000


class MIB_UNICASTIPADDRESS_ROW(ctypes.Structure):
    _fields_ = [("Address", SOCKADDR_INET), ("InterfaceLuid", ctypes.c_uint64), ("InterfaceIndex", wt.ULONG),
                ("PrefixOrigin", ctypes.c_int), ("SuffixOrigin", ctypes.c_int), ("ValidLifetime", wt.ULONG),
                ("PreferredLifetime", wt.ULONG), ("OnLinkPrefixLength", ctypes.c_ubyte),
                ("SkipAsSource", ctypes.c_ubyte), ("DadState", ctypes.c_int), ("ScopeId", wt.ULONG),
                ("CreationTimeStamp", ctypes.c_int64)]


class IP_ADDRESS_PREFIX(ctypes.Structure):
    _fields_ = [("Prefix", SOCKADDR_INET), ("PrefixLength", ctypes.c_ubyte)]


class MIB_IPFORWARD_ROW2(ctypes.Structure):
    _fields_ = [("InterfaceLuid", ctypes.c_uint64), ("InterfaceIndex", wt.ULONG),
                ("DestinationPrefix", IP_ADDRESS_PREFIX), ("NextHop", SOCKADDR_INET),
                ("SitePrefixLength", ctypes.c_ubyte), ("ValidLifetime", wt.ULONG), ("PreferredLifetime", wt.ULONG),
                ("Metric", wt.ULONG), ("Protocol", ctypes.c_int), ("Loopback", ctypes.c_ubyte),
                ("AutoconfigureAddress", ctypes.c_ubyte), ("Publish", ctypes.c_ubyte), ("Immortal", ctypes.c_ubyte),
                ("Age", wt.ULONG), ("Origin", ctypes.c_int)]


class MIB_IPINTERFACE_ROW(ctypes.Structure):
    _fields_ = [("Family", ctypes.c_ushort), ("InterfaceLuid", ctypes.c_uint64), ("InterfaceIndex", wt.ULONG),
                ("MaxReassemblySize", wt.ULONG), ("InterfaceIdentifier", ctypes.c_uint64),
                ("MinRouterAdvertisementInterval", wt.ULONG), ("MaxRouterAdvertisementInterval", wt.ULONG),
                ("AdvertisingEnabled", ctypes.c_ubyte), ("ForwardingEnabled", ctypes.c_ubyte),
                ("WeakHostSend", ctypes.c_ubyte), ("WeakHostReceive", ctypes.c_ubyte),
                ("UseAutomaticMetric", ctypes.c_ubyte), ("UseNeighborUnreachabilityDetection", ctypes.c_ubyte),
                ("ManagedAddressConfigurationSupported", ctypes.c_ubyte),
                ("OtherStatefulConfigurationSupported", ctypes.c_ubyte), ("AdvertiseDefaultRoute", ctypes.c_ubyte),
                ("RouterDiscoveryBehavior", ctypes.c_int), ("DadTransmits", wt.ULONG),
                ("BaseReachableTime", wt.ULONG), ("RetransmitTime", wt.ULONG), ("PathMtuDiscoveryTimeout", wt.ULONG),
                ("LinkLocalAddressBehavior", ctypes.c_int), ("LinkLocalAddressTimeout", wt.ULONG),
                ("ZoneIndices", wt.ULONG * 16), ("SitePrefixLength", wt.ULONG), ("Metric", wt.ULONG),
                ("NlMtu", wt.ULONG), ("Connected", ctypes.c_ubyte), ("SupportsWakeUpPatterns", ctypes.c_ubyte),
                ("SupportsNeighborDiscovery", ctypes.c_ubyte), ("SupportsRouterDiscovery", ctypes.c_ubyte),
                ("ReachableTime", wt.ULONG), ("TransmitOffload", ctypes.c_ubyte), ("ReceiveOffload", ctypes.c_ubyte),
                ("DisableDefaultRoutes", ctypes.c_ubyte)]


class DNS_INTERFACE_SETTINGS(ctypes.Structure):
    _fields_ = [("Version", wt.ULONG), ("Flags", ctypes.c_uint64), ("Domain", wt.LPWSTR),
                ("NameServer", wt.LPWSTR), ("SearchList", wt.LPWSTR), ("RegistrationEnabled", wt.ULONG),
                ("RegisterAdapterName", wt.ULONG), ("EnableLLMNR", wt.ULONG), ("QueryAdapterName", wt.ULONG),
                ("ProfileNameServer", wt.LPWSTR)]


assert ctypes.sizeof(MIB_UNICASTIPADDRESS_ROW) == 80
assert ctypes.sizeof(MIB_IPFORWARD_ROW2) == 104
assert ctypes.sizeof(MIB_IPINTERFACE_ROW) == 168 and MIB_IPINTERFACE_ROW.NlMtu.offset == 152
assert ctypes.sizeof(DNS_INTERFACE_SETTINGS) == 64

DNS_SETTING_IPV6, DNS_SETTING_NAMESERVER, DNS_SETTING_SEARCHLIST = 0x1, 0x2, 0x4

_ip = None


def iphlp():
    global _ip
    if _ip is None:
        d = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
        P = ctypes.POINTER
        for name, args in [
            ("InitializeUnicastIpAddressEntry", [P(MIB_UNICASTIPADDRESS_ROW)]),
            ("CreateUnicastIpAddressEntry", [P(MIB_UNICASTIPADDRESS_ROW)]),
            ("InitializeIpForwardEntry", [P(MIB_IPFORWARD_ROW2)]),
            ("CreateIpForwardEntry2", [P(MIB_IPFORWARD_ROW2)]),
            ("DeleteIpForwardEntry2", [P(MIB_IPFORWARD_ROW2)]),
            ("InitializeIpInterfaceEntry", [P(MIB_IPINTERFACE_ROW)]),
            ("GetIpInterfaceEntry", [P(MIB_IPINTERFACE_ROW)]),
            ("SetIpInterfaceEntry", [P(MIB_IPINTERFACE_ROW)]),
            ("ConvertInterfaceLuidToGuid", [P(ctypes.c_uint64), P(GUID)]),
            ("ConvertInterfaceLuidToIndex", [P(ctypes.c_uint64), P(wt.ULONG)]),
            ("ConvertInterfaceIndexToLuid", [wt.ULONG, P(ctypes.c_uint64)]),
            ("ConvertInterfaceLuidToAlias", [P(ctypes.c_uint64), wt.LPWSTR, ctypes.c_size_t]),
            ("ConvertInterfaceAliasToLuid", [wt.LPCWSTR, P(ctypes.c_uint64)]),
        ]:
            f = getattr(d, name)
            f.argtypes, f.restype = args, wt.DWORD
        d.InitializeUnicastIpAddressEntry.restype = None
        d.InitializeIpForwardEntry.restype = None
        d.InitializeIpInterfaceEntry.restype = None
        _ip = d
    return _ip


def _check(rc, what, ok=(0,)):
    if rc not in ok:
        raise OSError(rc, f"{what} failed: {ctypes.FormatError(rc).strip()}")


def add_address(luid, cidr):
    net = ipaddress.ip_interface(cidr)
    row = MIB_UNICASTIPADDRESS_ROW()
    iphlp().InitializeUnicastIpAddressEntry(ctypes.byref(row))
    row.InterfaceLuid = luid
    row.Address = make_sockaddr(str(net.ip))
    row.OnLinkPrefixLength = net.network.prefixlen
    row.DadState = 4  # IpDadStatePreferred
    _check(iphlp().CreateUnicastIpAddressEntry(ctypes.byref(row)), "CreateUnicastIpAddressEntry",
           (0, ERROR_OBJECT_ALREADY_EXISTS))


def add_route(luid, prefix, metric=0):
    net = ipaddress.ip_network(prefix)
    row = MIB_IPFORWARD_ROW2()
    iphlp().InitializeIpForwardEntry(ctypes.byref(row))
    row.InterfaceLuid = luid
    row.DestinationPrefix.Prefix = make_sockaddr(str(net.network_address))
    row.DestinationPrefix.PrefixLength = net.prefixlen
    row.NextHop = make_sockaddr("::" if net.version == 6 else "0.0.0.0")
    row.Metric = metric
    _check(iphlp().CreateIpForwardEntry2(ctypes.byref(row)), "CreateIpForwardEntry2",
           (0, ERROR_OBJECT_ALREADY_EXISTS))


# IPv6 halves are always routed into the tunnel: if the server gives no v6,
# the tunnel drops them (blackhole) so v6 cannot leak around it.
DEFAULT_ROUTES = ["0.0.0.0/1", "128.0.0.0/1", "::/1", "8000::/1"]


def set_interface(luid, family, mtu=DEFAULT_MTU, metric=0):
    row = MIB_IPINTERFACE_ROW()
    iphlp().InitializeIpInterfaceEntry(ctypes.byref(row))
    row.Family, row.InterfaceLuid = family, luid
    rc = iphlp().GetIpInterfaceEntry(ctypes.byref(row))
    if rc:
        return rc  # e.g. family not bound
    row.UseAutomaticMetric = 0
    row.Metric = metric
    row.NlMtu = mtu
    if family == AF_INET:
        row.SitePrefixLength = 0  # must be 0 for IPv4 or Set fails
    return iphlp().SetIpInterfaceEntry(ctypes.byref(row))


def luid_to_guid(luid):
    g = GUID()
    _check(iphlp().ConvertInterfaceLuidToGuid(ctypes.byref(ctypes.c_uint64(luid)), ctypes.byref(g)),
           "ConvertInterfaceLuidToGuid")
    return g


def luid_to_alias(luid):
    buf = ctypes.create_unicode_buffer(257)
    _check(iphlp().ConvertInterfaceLuidToAlias(ctypes.byref(ctypes.c_uint64(luid)), buf, 257),
           "ConvertInterfaceLuidToAlias")
    return buf.value


def alias_to_luid(alias):
    v = ctypes.c_uint64()
    rc = iphlp().ConvertInterfaceAliasToLuid(alias, ctypes.byref(v))
    return v.value if rc == 0 else None


def list_luids():
    """{luid: alias} of all interfaces (socket.if_nameindex gives indices)."""
    import socket
    out = {}
    for idx, _ in socket.if_nameindex():
        v = ctypes.c_uint64()
        if iphlp().ConvertInterfaceIndexToLuid(idx, ctypes.byref(v)) == 0:
            try:
                out[v.value] = luid_to_alias(v.value)
            except OSError:
                out[v.value] = ""
    return out


def set_dns(luid, servers, search=()):
    if not servers:
        return
    v4 = [s for s in servers if ":" not in s]
    v6 = [s for s in servers if ":" in s]
    try:
        f = ctypes.WinDLL("iphlpapi.dll", use_last_error=True).SetInterfaceDnsSettings
        f.argtypes, f.restype = [GUID, ctypes.POINTER(DNS_INTERFACE_SETTINGS)], wt.DWORD
        g = luid_to_guid(luid)
        for fam_flag, lst in ((0, v4), (DNS_SETTING_IPV6, v6)):
            s = DNS_INTERFACE_SETTINGS(Version=1, Flags=DNS_SETTING_NAMESERVER | fam_flag,
                                       NameServer=",".join(lst))
            if search and not fam_flag:
                s.Flags |= DNS_SETTING_SEARCHLIST
                s.SearchList = ",".join(search)
            _check(f(g, ctypes.byref(s)), "SetInterfaceDnsSettings")
    except (AttributeError, OSError):
        _netsh_dns(luid_to_alias(luid), v4, v6)


def _netsh_dns(alias, v4, v6):
    for fam, lst in (("ipv4", v4), ("ipv6", v6)):
        for i, s in enumerate(lst):
            cmd = (["netsh", "interface", fam, "set", "dnsservers", alias, "static", s, "validate=no"] if i == 0 else
                   ["netsh", "interface", fam, "add", "dnsservers", alias, s, f"index={i + 1}", "validate=no"])
            subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)


def flush_dns():
    try:
        ctypes.WinDLL("dnsapi.dll").DnsFlushResolverCache()
    except Exception:
        pass


def configure(luid, addresses, dns=(), dns_search=(), mtu=DEFAULT_MTU):
    """Full bring-up of an interface that is already created and up."""
    for a in addresses:
        add_address(luid, a)
    for fam in (AF_INET, AF_INET6):
        set_interface(luid, fam, mtu=mtu, metric=0)
    for r in DEFAULT_ROUTES:
        try:
            add_route(luid, r)
        except OSError:
            if ":" not in r:
                raise  # IPv6 stack can be disabled; v4 routes are mandatory
    set_dns(luid, list(dns), dns_search)
    flush_dns()

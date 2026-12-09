"""Offline engine checks: no adapters, no routes, no WFP sessions.
Run: python tests/test_engine_offline.py  (or pytest)."""
import base64
import ctypes
import os
import socket
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import firewall as fw, netcfg, openvpn, wg_nt as wg  # noqa: E402

PRIV = base64.b64encode(bytes(range(32))).decode()
PUB = base64.b64encode(bytes(range(32, 64))).decode()
PSK = base64.b64encode(b"\x07" * 32).decode()

CONF = f"""
[Interface]
PrivateKey = {PRIV}
Address = 10.2.0.2/32, fd00::2/128
DNS = 10.2.0.1, 2001:db8::1, corp.example
MTU = 1380
# comment
[Peer]
PublicKey = {PUB}
PresharedKey = {PSK}
AllowedIPs = 0.0.0.0/0, ::/0
Endpoint = 198.51.100.7:51820
PersistentKeepalive = 25
"""


def test_struct_sizes():
    assert ctypes.sizeof(wg.WIREGUARD_INTERFACE) == 80
    assert ctypes.sizeof(wg.WIREGUARD_PEER) == 136
    assert ctypes.sizeof(wg.WIREGUARD_ALLOWED_IP) == 24
    assert ctypes.sizeof(wg.SOCKADDR_INET) == 28
    assert ctypes.sizeof(netcfg.MIB_IPINTERFACE_ROW) == 168
    assert ctypes.sizeof(netcfg.MIB_IPFORWARD_ROW2) == 104
    assert ctypes.sizeof(netcfg.MIB_UNICASTIPADDRESS_ROW) == 80


def test_wfp_struct_sizes():
    assert ctypes.sizeof(fw.FWPM_FILTER0) == 200
    assert ctypes.sizeof(fw.FWPM_FILTER_CONDITION0) == 40
    assert ctypes.sizeof(fw.FWP_VALUE0) == 16
    assert ctypes.sizeof(fw.FWPM_SESSION0) == 72
    assert ctypes.sizeof(fw.FWPM_PROVIDER0) == 64
    assert ctypes.sizeof(fw.FWPM_SUBLAYER0) == 72


def test_parse_conf():
    c = wg.parse_conf(CONF)
    i = c["interface"]
    assert i["addresses"] == ["10.2.0.2/32", "fd00::2/128"]
    assert i["dns"] == ["10.2.0.1", "2001:db8::1"] and i["dns_search"] == ["corp.example"]
    assert i["mtu"] == 1380
    p = c["peers"][0]
    assert p["endpoint"] == ("198.51.100.7", 51820) and p["keepalive"] == 25
    assert wg.split_endpoint("[2001:db8::5]:443") == ("2001:db8::5", 443)
    for bad in ("[Interface]\nAddress=1.2.3.4/32", f"[Interface]\nPrivateKey={PRIV}"):
        try:
            wg.parse_conf(bad)
            raise AssertionError("should fail")
        except ValueError:
            pass


def test_config_buffer():
    buf, eps = wg.build_config(wg.parse_conf(CONF), resolve=lambda h, p: h)
    assert len(buf) == 80 + 136 + 2 * 24
    assert eps == [("198.51.100.7", 51820)]
    hdr = wg.WIREGUARD_INTERFACE.from_buffer_copy(buf)
    assert hdr.PeersCount == 1 and bytes(hdr.PrivateKey) == bytes(range(32))
    assert hdr.Flags == wg.IF_HAS_PRIVATE_KEY | wg.IF_REPLACE_PEERS
    peer = wg.WIREGUARD_PEER.from_buffer_copy(buf, 80)
    assert bytes(peer.PublicKey) == bytes(range(32, 64)) and bytes(peer.PresharedKey) == b"\x07" * 32
    assert peer.AllowedIPsCount == 2 and peer.PersistentKeepalive == 25
    assert peer.Flags & wg.PEER_HAS_ENDPOINT and peer.Flags & wg.PEER_HAS_PRESHARED_KEY
    raw = bytes(peer.Endpoint.raw)
    assert struct.unpack_from("<H", raw)[0] == wg.AF_INET
    assert raw[2:4] == struct.pack("!H", 51820)  # network byte order
    assert raw[4:8] == socket.inet_aton("198.51.100.7")
    a0 = wg.WIREGUARD_ALLOWED_IP.from_buffer_copy(buf, 216)
    a1 = wg.WIREGUARD_ALLOWED_IP.from_buffer_copy(buf, 240)
    assert (a0.AddressFamily, a0.Cidr) == (wg.AF_INET, 0)
    assert (a1.AddressFamily, a1.Cidr) == (wg.AF_INET6, 0)
    # stats parser round-trip on the same layout
    peer.RxBytes, peer.TxBytes, peer.LastHandshake = 1000, 500, 133_000_000_000_000_000
    st = wg.parse_config_stats(buf[:80] + bytes(peer) + buf[216:])
    assert st["rx"] == 1000 and st["tx"] == 500 and abs(st["handshake"] - 1655526400) < 1


def test_sockaddr_v6():
    sa = wg.make_sockaddr("2001:db8::9", 443)
    assert wg.parse_sockaddr(sa) == ("2001:db8::9", 443)


def test_firewall_plan_and_filters():
    rules = fw.plan([0x1234], "198.51.100.7", 51820, allow_lan=True)
    names = [r[0] for r in rules]
    assert names[0] == "tunnel interface" and names[-1] == "block all"
    assert "block dns" in names and "loopback" in names and "dhcp" in names and "dhcpv6" in names
    assert any(n.startswith("ndp") for n in names) and any(n.startswith("lan") for n in names)
    assert all(len(r[1]) in (2, 4) for r in rules)  # connect + recv-accept per family
    keep = fw._Keep()
    for name, layers, weight, action, specs in rules:
        f = fw.build_filter(name, layers[0], weight, action, specs, keep)
        assert f.numFilterConditions == len(specs) and f.action.type == action and f.weight.u.uint8 == weight
    f = fw.build_filter("endpoint", fw.LAYER_CONNECT_V4, 12, fw.FWP_ACTION_PERMIT,
                        [("addr", "198.51.100.7"), ("proto", 17), ("rport", 51820)], keep)
    c0 = f.filterCondition[0]
    am = ctypes.cast(c0.conditionValue.u.ptr, ctypes.POINTER(fw.FWP_V4_ADDR_AND_MASK)).contents
    assert c0.conditionValue.type == fw.FWP_V4_ADDR_MASK and am.mask == 0xFFFFFFFF and am.addr == 0xC6336407
    assert f.filterCondition[2].conditionValue.u.uint16 == 51820
    lu = fw.build_filter("t", fw.LAYER_CONNECT_V4, 15, fw.FWP_ACTION_PERMIT, [("luid", 0xABCDEF)], keep)
    assert lu.filterCondition[0].conditionValue.u.uint64.contents.value == 0xABCDEF
    assert "lan" not in " ".join(r[0] for r in fw.plan([1], allow_lan=False))


def test_openvpn_helpers(tmp=None):
    assert openvpn.remote_of("client\nremote vpn.example.com 443 tcp\n") == ("vpn.example.com", 443)
    p = os.path.join(os.environ.get("TEMP", "."), "veil_status_test.txt")
    with open(p, "w") as f:
        f.write("OpenVPN STATISTICS\nTUN/TAP read bytes,300\nTUN/TAP write bytes,900\nEND\n")
    assert openvpn.parse_status(p) == {"rx": 900, "tx": 300, "handshake": None}
    os.remove(p)
    assert os.path.isfile(openvpn.exe_path())


def test_dll_loads_without_touching_network():
    d = wg.dll()  # loading only; no adapter created
    assert d.WireGuardCreateAdapter and os.path.isfile(os.path.join(wg.resource_dir(), "bin", "wireguard.dll"))


def test_routes_cover_v6():
    assert set(netcfg.DEFAULT_ROUTES) == {"0.0.0.0/1", "128.0.0.0/1", "::/1", "8000::/1"}


if __name__ == "__main__":
    fails = 0
    for n, fn in list(globals().items()):
        if n.startswith("test_"):
            try:
                fn()
                print("ok  ", n)
            except Exception as e:
                fails += 1
                print("FAIL", n, repr(e))
    sys.exit(1 if fails else 0)

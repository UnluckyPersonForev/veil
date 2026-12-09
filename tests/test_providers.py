"""Offline tests for providers + store. Run: python -m unittest tests.test_providers -v"""
import base64, os, shutil, sys, tempfile, unittest, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="veil-test-")
os.environ["VEIL_DATA_DIR"] = TMP

import store, providers  # noqa: E402
from providers import vpngate, imported, airvpn, windscribe, latency  # noqa: E402

OVPN = """client
dev tun
proto udp
remote 1.2.3.4 1194
cipher AES-128-CBC
auth-user-pass
block-outside-dns
redirect-gateway def1 bypass-dhcp
<ca>
-----BEGIN CERTIFICATE-----
X
-----END CERTIFICATE-----
</ca>
"""
B64 = base64.b64encode(OVPN.encode()).decode()
CSV = ("*vpn_servers\r\n#HostName,IP,Score,Ping,Speed,CountryLong,CountryShort,NumVpnSessions,Uptime,TotalUsers,"
       "TotalTraffic,LogType,Operator,Message,OpenVPN_ConfigData_Base64\r\n"
       f"vpn1,1.2.3.4,100,10,5000,Japan,JP,1,1,1,1,2weeks,op,,{B64}\r\n"
       f"vpn2,1.2.3.5,900,12,5000,Japan,JP,1,1,1,1,2weeks,op,,{B64}\r\n"
       f"vpn3,5.6.7.8,50,30,5000,Korea Republic of,KR,1,1,1,1,2weeks,op,,{B64}\r\n*\r\n")
CONF = """[Interface]
PrivateKey = aGVsbG8=
Address = 10.0.0.2/32
DNS = 10.0.0.1
[Peer]
PublicKey = d29ybGQ=
AllowedIPs = 0.0.0.0/0
Endpoint = {host}:51820
"""
KEYS = {"id", "provider", "kind", "country_code", "country", "city", "name", "ping_ms", "load", "speed_note",
        "favorite"}


class T(unittest.TestCase):
    def test_vpngate_parse_best_sanitize(self):
        rows = vpngate.parse_csv(CSV)
        self.assertEqual(len(rows), 3)
        best = vpngate.best_per_country(rows)
        self.assertEqual(best["jp"]["HostName"], "vpn2")
        s = vpngate.sanitize_ovpn(OVPN)
        self.assertNotIn("auth-user-pass", s)
        self.assertNotIn("block-outside-dns", s)
        self.assertNotIn("bypass-dhcp", s)
        self.assertIn("redirect-gateway def1\n", s)
        self.assertIn("data-ciphers AES-128-CBC:AES-256-GCM:AES-128-GCM", s)
        self.assertLess(s.index("data-ciphers"), s.index("<ca>"))

    def test_vpngate_list_from_cache(self):
        store.atomic_write(vpngate._cache_file(), CSV)
        servers = vpngate.list_servers()
        self.assertEqual([s["id"] for s in servers], ["free-jp", "free-kr"])
        for s in servers:
            self.assertEqual(set(s), KEYS)
            self.assertEqual(s["speed_note"], "slower")
        self.assertTrue(os.path.exists(vpngate.details("free-jp")["config_path"]))

    def test_parse_conf(self):
        c = imported.parse_conf(CONF.format(host="x.example.com"))
        self.assertEqual(c["interface"]["Address"], "10.0.0.2/32")
        self.assertEqual(imported.split_endpoint(c["peers"][0]["Endpoint"]), ("x.example.com", 51820))
        self.assertEqual(imported.split_endpoint("[2001:db8::1]:443"), ("2001:db8::1", 443))
        with self.assertRaises(ValueError):
            imported.parse_conf("[Interface]\nAddress=1.2.3.4\n")

    def test_guess_location(self):
        g = imported.guess_location
        self.assertEqual(g("us-nyc.conf"), ("us", "New York"))
        self.assertEqual(g("NL-FREE#12.conf")[0], "nl")
        self.assertEqual(g("Surfshark de-fra.conf"), ("de", "Frankfurt"))
        self.assertEqual(g("AirVPN_Germany_UDP-1637.conf")[0], "de")
        self.assertEqual(g("United States - Texas.conf")[0], "us")
        self.assertEqual(g("mytunnel.conf"), ("xx", ""))

    def test_windscribe(self):
        self.assertTrue(windscribe.is_windscribe("Windscribe-Toronto-Comfort Zone.conf"))
        self.assertTrue(windscribe.is_windscribe("x.conf", "ca-021.whiskergalaxy.com"))
        self.assertFalse(windscribe.is_windscribe("us-nyc.conf", "1.2.3.4"))
        self.assertEqual(windscribe.location("Windscribe-Toronto-Comfort Zone.conf"), ("ca", "Toronto"))
        self.assertEqual(windscribe.location("wg_x.conf", "us-central-005.windscribe.com"), ("us", ""))
        self.assertTrue(providers.WINDSCRIBE_CONFIG_URL.startswith("https://windscribe.com"))

    def test_import_conf_and_zip(self):
        d = tempfile.mkdtemp(dir=TMP)
        p = os.path.join(d, "us-nyc.conf")
        with open(p, "w") as fh:
            fh.write(CONF.format(host="1.1.1.1"))
        z = os.path.join(d, "bundle.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("Windscribe-Toronto-Comfort Zone.conf", CONF.format(host="ca-021.whiskergalaxy.com"))
            zf.writestr("AirVPN_Germany.conf", CONF.format(host="2.2.2.2"))
            zf.writestr("readme.txt", "x")
            zf.writestr("bad.conf", "garbage")
        r = imported.import_files([p, z])
        self.assertEqual(len(r["added"]), 3)
        self.assertEqual(len(r["errors"]), 1)
        again = imported.import_files([p])            # stable id, no duplicate
        self.assertEqual(again["added"][0], r["added"][0])
        servers = {s["name"]: s for s in imported.list_servers()}
        self.assertEqual(servers["us-nyc"]["country_code"], "us")
        ws = servers["Windscribe-Toronto-Comfort Zone"]
        self.assertEqual((ws["provider"], ws["country_code"], ws["city"]), ("windscribe", "ca", "Toronto"))
        self.assertEqual(servers["AirVPN_Germany"]["country_code"], "de")
        for s in servers.values():
            self.assertEqual(set(s), KEYS)
        kind, text = providers.get_config(servers["us-nyc"]["id"], {})
        self.assertEqual(kind, "wireguard"); self.assertIn("[Peer]", text)
        imported.remove(provider="windscribe")
        self.assertNotIn("Windscribe-Toronto-Comfort Zone", {s["name"] for s in imported.list_servers()})

    def test_airvpn_parse_status(self):
        data = {"servers": [
            {"public_name": "Achernar", "country_code": "ch", "country_name": "Switzerland", "location": "Zurich",
             "currentload": 96, "health": "ok", "ip_v4_in1": "185.156.175.170"},
            {"public_name": "Down", "country_code": "nl", "health": "error"}]}
        s = airvpn.parse_status(data)
        self.assertEqual(len(s), 1)
        self.assertEqual(set(s[0]), KEYS)
        self.assertEqual((s[0]["id"], s[0]["load"], s[0]["city"]), ("air-achernar", 96, "Zurich"))
        self.assertEqual(airvpn.details("air-achernar")["host"], "185.156.175.170")

    def test_store_roundtrip(self):
        f = os.path.join(TMP, "s.json")
        st = store.Store(f)
        self.assertEqual(st.get("mtu"), 1420)
        st.set("kill_switch", False)
        st.toggle_favorite("free-jp")
        for i in range(5):
            st.note_connected(f"s{i}")
        st.note_connected("s3")
        st2 = store.Store(f)
        self.assertFalse(st2.get("kill_switch"))
        self.assertEqual(st2.favorites, ["free-jp"])
        self.assertEqual(st2.recents, ["s3", "s4", "s2"])
        self.assertEqual(st2.last_server, "s3")
        self.assertFalse(st2.toggle_favorite("free-jp"))
        with self.assertRaises(KeyError):
            st2.set("nope", 1)

    def test_fastest(self):
        sv = [{"id": "a", "kind": "openvpn", "ping_ms": 5}, {"id": "b", "kind": "wireguard", "ping_ms": 50},
              {"id": "c", "kind": "wireguard", "ping_ms": None}]
        self.assertEqual(providers.fastest(sv)["id"], "b")
        self.assertEqual(providers.fastest(sv[:1])["id"], "a")

    def test_latency_loopback(self):
        r = latency.ping_many(["127.0.0.1", "nonexistent.invalid"])
        self.assertIsNotNone(r["127.0.0.1"])
        self.assertIsNone(r["nonexistent.invalid"])


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

# Veil VPN

A clean, fast WireGuard VPN client for Windows. Nothing else to install: the WireGuard driver and OpenVPN are bundled.

![Veil](shots/glass-1280,760.png)

## Features
- **World map home screen** with glass panels; arc from you to the server.
- **WireGuard in the Windows kernel driver** (wireguard-nt) for near-native speed.
- **Kill switch + DNS/IPv6 leak protection** via Windows Filtering Platform (rules vanish if the app crashes).
- **Providers:** Mullvad (paste account number, all locations appear), Windscribe / Proton / any WireGuard `.conf` import, AirVPN API key, free VPN Gate servers.
- **Fastest** = lowest ping; favorites, recents, search.
- **Built-in speed test** (Cloudflare) with history.
- **Themes:** Tide, Ember, Glacier, Moss, Midnight, Rose.
- Tray menu, start with Windows, auto-connect, auto-update from GitHub Releases, one-click uninstall.

## Download
Get `VeilInstaller.exe` from [Releases](../../releases/latest). Windows may show SmartScreen because the app is not code-signed yet: **More info → Run anyway**.

## Build from source
Python 3.12, then:
```
pip install pywebview pystray pillow pyinstaller
python main.py                      # run (as administrator for tunnels)
powershell -File release.ps1        # exe + installer (Inno Setup 6) + portable zip
python -m pytest -q tests
```

## Layout
`engine/` tunnel (wireguard-nt via ctypes, routes/DNS, WFP firewall, OpenVPN) · `providers/` server sources · `bridge.py` JS API · `web/` UI (plain HTML/CSS/JS) · `SPEC.md` contract.

## License
MIT. Bundled third-party binaries keep their own licenses — see [THIRD_PARTY.md](THIRD_PARTY.md).

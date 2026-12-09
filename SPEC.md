# Veil VPN — build spec (Windows first; UI must port to mobile later)

Stack: Python 3.12 + pywebview (WebView2) + plain HTML/CSS/JS in web/ (no build step, no frameworks, no CDN).
Packaged by PyInstaller onefile `--uac-admin` → Veil.exe. Nothing for the user to install.
Bundled: bin/wireguard.dll (wireguard-nt 1.1, used only via wireguard.h API — license OK), bin/openvpn/* (openvpn.exe + dlls + wintun.dll).
Data dir: %LOCALAPPDATA%\Veil (settings.json, servers/, cache/). Resource dir: sys._MEIPASS or source dir.

## Modules
- engine/wg_nt.py   — ctypes wireguard.dll: create adapter "Veil" (TunnelType "Veil", fixed GUID), set config, up, stats (rx/tx/handshake), close. Parse standard .conf text.
- engine/netcfg.py  — iphlpapi ctypes: add address, routes 0.0.0.0/1+128.0.0.0/1 (+ ::/1, 8000::/1 when v6 or to blackhole), interface metric, DNS via SetInterfaceDnsSettings (fallback netsh), flush DNS. MTU 1420 default.
- engine/firewall.py — WFP kill switch with FWPM_SESSION_FLAG_DYNAMIC (auto-cleans on crash): permit loopback, tunnel LUID, endpoint UDP, DHCP/NDP, optional LAN; block DNS 53 outside tunnel; block all else. enable(tunnel_luid, endpoint_ip, endpoint_port, allow_lan) / disable().
- engine/openvpn.py — run bundled openvpn.exe with --windows-driver wintun, management or log parse for "Initialization Sequence Completed", --status for bytes; kill on exit.
- engine/tunnel.py  — one-door: connect(server) / disconnect() / status() -> {state, rx, tx, since, handshake}. Single active tunnel.
- providers/vpngate.py — free list from https://www.vpngate.net/api/iphone/ (CSV, base64 ovpn), best per country, cache 30 min, sanitize ovpn.
- providers/airvpn.py  — user pastes AirVPN API key; list servers (status API) + generate WireGuard config via user API; cache.
- providers/imported.py — import .conf files / .zip of confs (Surfshark, Proton, Windscribe, AirVPN, any), guess country from filename/endpoint.
- providers/latency.py — parallel ping (ICMP via IcmpSendEcho ctypes, or UDP/TCP fallback), cache; "Fastest" = lowest ping among WireGuard servers, free OpenVPN only if none.
- bridge.py — js_api for pywebview (underscore ALL attributes! pywebview recurses into public non-callables). Commands return fast, work on threads; push events via window.evaluate_js("veil.on(kind, payload)").
- main.py — entry, single-instance, tray (pystray), window 1100x720 min 360x600.

## Server model (dict to JS)
{id, provider: "free"|"windscribe"|"airvpn"|"imported", kind: "wireguard"|"openvpn", country_code, country, city, name, ping_ms|null, load|null, speed_note: ""|"slower", favorite: bool}

## JS API (window.pywebview.api.*), all return promises
bootstrap() -> {settings, servers[], state, recents[], favorites[], version}
connect(server_id) ; connect_fastest() ; disconnect()
toggle_favorite(server_id)
refresh_servers() ; measure_pings()
import_configs()   (opens native file dialog, multi .conf/.zip)
set_airvpn_key(key) ; remove_provider(name)
set_setting(key, value)   keys: kill_switch(bool), allow_lan(bool), auto_connect("off"|"last"|"fastest"), start_with_windows(bool), close_to_tray(bool), theme("system"|"dark"|"light"), dns("vpn"|"cloudflare"|"quad9"|"custom"), custom_dns(str), mtu(int)
get_public_ip()
open_logs() ; open_url(url)
## Push events veil.on(kind,payload)
state {state:"disconnected"|"connecting"|"connected"|"disconnecting"|"error", server, ip, since, error}
stats {rx, tx, rx_rate, tx_rate, handshake_age}
servers [..]  ; toast {text, level}

## UI (Proton-like, minimal not bare)
Wide >=720px: 64px icon rail (Home, Locations, Settings; Account/Providers at bottom) | connection card column ~380px | locations pane.
Connection card: status pill (Unprotected red / Connecting amber / Protected green), flag+country/city, IP, protocol, timer, live ↓↑ rates + mini sparkline, one big full-width Connect/Disconnect button, kill-switch chip visible.
Under card: Fastest + Last used quick buttons, Recents (3), Favorites.
Locations pane: search (country/city/name), filter chips (All, Favorites, Paid, Free), sort (ping/name), country rows expand to servers; row = flag, name, ping badge colored, load bar, star, "slower" tag for free.
Narrow <720px: single column, bottom tab bar, locations becomes its own screen.
Settings groups: Connection, Protection, Providers (free on/off, AirVPN key, import configs), App, Advanced.
Dark default, light theme too, CSS vars on :root. Flags: render inline SVG-free as CSS emoji fallback is ugly on Windows → use bundled PNGs web/flags/<cc>.png (downloaded from flagcdn w80).

"""js_api for pywebview. ALL state is underscore-prefixed: pywebview walks public
non-callable attributes recursively and chokes on the Window object."""
import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import engine
import providers
import speedtest
import updater
import store

log = logging.getLogger("veil.bridge")
VERSION = "1.9.0"
DNS_PRESETS = {"cloudflare": ["1.1.1.1", "1.0.0.1"], "quad9": ["9.9.9.9", "149.112.112.112"]}
# DNS-level blocking. Mullvad runs filtering resolvers inside its tunnel: 100.64.0.N where
# N is a bitmask (1 ads, 2 trackers, 4 malware). Elsewhere: AdGuard public DNS
# (default = ads + trackers; the "family"-free security set is the same pair for malware-only).
ADGUARD_ADS = ["94.140.14.14", "94.140.15.15"]
QUAD9_MALWARE = ["9.9.9.9", "149.112.112.112"]


GONE_MSG = "That server is no longer available. Pick another location."


class ServerGone(Exception):
    def __str__(self):
        return GONE_MSG


def friendly_error(e):
    """One plain sentence for the connect error line; the raw exception stays in the log."""
    if isinstance(e, (ServerGone, KeyError)):
        return GONE_MSG
    if isinstance(e, providers.mullvad.MullvadError):
        return str(e)
    if isinstance(e, providers.airvpn.AirVPNError):
        t = str(e)
        if "key not set" in t:
            return "Add your AirVPN API key in Settings → Providers."
        if "unknown AirVPN server" in t:
            return GONE_MSG
        return f"AirVPN refused the connection: {t}." if t else "AirVPN refused the connection."
    if isinstance(e, TimeoutError):
        return "The server didn't answer in time. Try another location."
    if isinstance(e, (ConnectionError, urllib.error.URLError)):
        return "Couldn't reach the server. Check your internet and try again."
    if isinstance(e, ValueError):
        return "This server's config is broken. Re-import it or pick another location."
    return "Couldn't connect. Try another location."


def blocking_dns(server_id, ads, malware):
    if server_id.startswith("mv-"):
        return [f"100.64.0.{(3 if ads else 0) | (4 if malware else 0)}"]
    return ADGUARD_ADS if ads else QUAD9_MALWARE


RUN_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"


class Api:
    def __init__(self):
        self._store = store.Store()
        self._window = None
        self._servers = []
        self._state = {"state": "disconnected", "server": None, "ip": None, "since": None, "error": None}
        self._lock = threading.Lock()
        self._last_bytes = None
        self._on_state = None
        self._on_theme = None
        self._update = None
        self._loc = None            # last location answer (real or VPN exit)
        self._loc_t = 0
        self._home_loc = None       # user's real location, learned while unprotected
        self._speed_cancel = None

    # ---- wiring -------------------------------------------------------
    def attach(self, window, on_state=None):
        self._window = window
        self._on_state = on_state
        threading.Thread(target=self._poll_loop, daemon=True).start()
        self._refresh_location()

    def _push(self, kind, payload):
        if self._window:
            try:
                self._window.evaluate_js(f"window.veil && veil.on({json.dumps(kind)}, {json.dumps(payload)})")
            except Exception as e:
                log.debug("push failed: %s", e)

    def _set_state(self, **kw):
        self._state.update(kw)
        self._push("state", self._state)
        if self._on_state:
            self._on_state(self._state["state"])

    def _toast(self, text, level="info"):
        self._push("toast", {"text": text, "level": level})

    # ---- read ---------------------------------------------------------
    def bootstrap(self):
        if not self._servers:
            threading.Thread(target=self._load_servers, daemon=True).start()
        return {"settings": self._store.settings, "servers": self._servers, "state": self._state,
                "recents": self._store.recents, "favorites": self._store.favorites, "version": VERSION, "update": self._update,
                "mullvad": self.mullvad_status(), "location": self._loc_payload(),
                "speed_history": self.speed_history()}

    def _load_servers(self, force=False):
        try:
            self._servers = providers.all_servers(self._store.settings, self._store.favorites, force)
            self._push("servers", self._servers)
            providers.measure_pings(self._servers)
            self._push("servers", self._servers)
        except Exception as e:
            log.exception("load servers")
            self._toast(f"Couldn't load servers: {e}", "error")

    def refresh_servers(self):
        threading.Thread(target=self._load_servers, args=(True,), daemon=True).start()

    def measure_pings(self):
        def run():
            providers.measure_pings(self._servers)
            self._push("servers", self._servers)
        threading.Thread(target=run, daemon=True).start()

    def get_public_ip(self):
        try:
            with urllib.request.urlopen("https://api.ipify.org", timeout=6) as r:
                return r.read().decode().strip()
        except Exception:
            return None

    # ---- location -----------------------------------------------------
    _LOC_URLS = ("https://ipinfo.io/json", "https://ipapi.co/json/")

    def _fetch_location(self):
        for url in self._LOC_URLS:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Veil", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=6) as r:
                    d = json.loads(r.read().decode("utf-8", "replace"))
                cc = (d.get("country") or d.get("country_code") or "").lower()
                if len(cc) == 2:
                    return {"ip": d.get("ip"), "country_code": cc, "city": d.get("city") or ""}
            except Exception as e:
                log.debug("location %s: %s", url, e)
        return None

    def _loc_payload(self):
        return {"current": self._loc, "home": self._home_loc,
                "vpn": self._state["state"] == "connected"}

    def get_location(self):
        """{ip, country_code, city} of the current public address (cached 5 min)."""
        if self._loc and time.time() - self._loc_t < 300:
            return self._loc
        loc = self._fetch_location()
        if loc:
            self._loc, self._loc_t = loc, time.time()
            if self._state["state"] != "connected":
                self._home_loc = loc
        return self._loc

    def _refresh_location(self, force=False):
        def run():
            if force:
                self._loc_t = 0
            self.get_location()
            self._push("location", self._loc_payload())
        threading.Thread(target=run, daemon=True).start()

    # ---- speed test ---------------------------------------------------
    def _speed_file(self):
        return store.path("speed_history.json")

    def speed_history(self):
        return store.read_json(self._speed_file(), []) or []

    def speedtest_start(self):
        if self._speed_cancel and not self._speed_cancel.is_set():
            return False
        cancel = self._speed_cancel = threading.Event()

        def run():
            srv = self._state.get("server") or {}
            vpn = self._state["state"] == "connected"
            try:
                res = speedtest.run(lambda ev: self._push("speed", ev), cancel)
            except InterruptedError:
                self._push("speed", {"phase": "cancelled", "done": True})
                return
            except Exception as e:
                log.warning("speed test: %s", e)
                self._push("speed", {"phase": "error", "done": True,
                                     "error": "Couldn't reach the test server. Check your connection and try again."})
                return
            finally:
                cancel.set()
            rec = {"ts": time.time(), **res, "vpn": vpn,
                   "server": ", ".join(x for x in (srv.get("city"), srv.get("country")) if x) if vpn else ""}
            hist = ([rec] + self.speed_history())[:10]
            try:
                store.write_json(self._speed_file(), hist)
            except OSError:
                log.exception("save speed history")
            self._push("speed", {"phase": "done", "done": True, "progress": 1, "value_mbps": res["up"],
                                 "ping": res["ping"], "jitter": res["jitter"], "download": res["down"],
                                 "upload": res["up"], "result": rec, "history": hist})

        threading.Thread(target=run, daemon=True).start()
        return True

    def speedtest_cancel(self):
        if self._speed_cancel:
            self._speed_cancel.set()

    def clear_speed_history(self):
        store.write_json(self._speed_file(), [])
        return []

    # ---- connect ------------------------------------------------------
    def connect(self, server_id):
        threading.Thread(target=self._connect_worker, args=(server_id,), daemon=True).start()

    def connect_fastest(self):
        def run():
            if not self._servers:
                self._load_servers()
            providers.measure_pings(self._servers)
            best = providers.fastest(self._servers)
            if not best:
                self._toast("No server answered. Check your internet or add a provider.", "error")
                return
            self._connect_worker(best["id"])
        threading.Thread(target=run, daemon=True).start()

    def _connect_worker(self, sid):
        if not self._lock.acquire(blocking=False):
            return
        try:
            server = providers.get_server(sid)
            if not server:                     # connect before the list loaded (auto-connect, tray Recent)
                self._load_servers()
                server = providers.get_server(sid)
            if not server:
                raise ServerGone()
            if engine.status().get("state") == "connected":
                self._set_state(state="disconnecting")
                engine.disconnect()
            self._set_state(state="connecting", server=server, error=None, ip=None, since=None)
            kind, text = providers.get_config(sid, self._store.settings)
            cfg = {"kind": kind, "config": text}
            if kind == "openvpn":
                path = (providers.details(sid) or {}).get("config_path")
                if path:
                    cfg = {"kind": kind, "ovpn": path}
            s = self._store.settings
            dns = DNS_PRESETS.get(s["dns"])
            if s["dns"] == "custom" and s.get("custom_dns"):
                dns = [x.strip() for x in s["custom_dns"].split(",") if x.strip()]
            if s.get("block_ads") or s.get("block_malware"):
                dns = blocking_dns(sid, bool(s.get("block_ads")), bool(s.get("block_malware")))
            engine.connect(cfg, kill_switch=bool(s["kill_switch"]), allow_lan=bool(s["allow_lan"]),
                           dns=dns, mtu=int(s.get("mtu") or 1420))
            self._store.note_connected(sid)
            self._last_bytes = None
            self._set_state(state="connected", since=time.time())
            self._push("recents", self._store.recents)
            ip = self.get_public_ip()
            if self._state["state"] == "connected":
                self._set_state(ip=ip)
            self._refresh_location(force=True)
        except Exception as e:  # catch everything: never strand the UI on "connecting"
            log.exception("connect failed")
            try:
                engine.disconnect()
            except Exception:
                pass
            self._set_state(state="error", error=friendly_error(e), since=None)
        finally:
            self._lock.release()

    def disconnect(self):
        def run():
            self._set_state(state="disconnecting")
            try:
                engine.disconnect()
            finally:
                self._set_state(state="disconnected", since=None, ip=None)
                self._set_state(ip=self.get_public_ip())
                self._refresh_location(force=True)
        threading.Thread(target=run, daemon=True).start()

    def _poll_loop(self):
        while True:
            time.sleep(1.0 if self._state["state"] == "connected" else 3.0)
            if self._state["state"] != "connected":
                continue
            try:
                st = engine.status()
            except Exception:
                continue
            if st.get("state") != "connected":
                self._set_state(state="error", error=st.get("error") or "Connection lost", since=None)
                continue
            now = time.time()
            rx, tx = st.get("rx", 0), st.get("tx", 0)
            rr = tr = 0
            if self._last_bytes:
                t0, r0, x0 = self._last_bytes
                dt = max(now - t0, 0.001)
                rr, tr = max(rx - r0, 0) / dt, max(tx - x0, 0) / dt
            self._last_bytes = (now, rx, tx)
            hs = st.get("handshake")
            self._push("stats", {"rx": rx, "tx": tx, "rx_rate": rr, "tx_rate": tr,
                                 "handshake_age": (now - hs) if hs else None})

    # ---- favorites / settings ----------------------------------------
    def toggle_favorite(self, server_id):
        fav = self._store.toggle_favorite(server_id)
        for s in self._servers:
            if s["id"] == server_id:
                s["favorite"] = fav
        return fav

    def set_setting(self, key, value):
        self._store.set(key, value)
        if key in ("theme", "custom_themes") and getattr(self, "_on_theme", None):
            try:
                self._on_theme(self._store.get("theme"))   # store may have fallen back to tide
            except Exception:
                log.exception("theme icon")
        if key == "start_with_windows":
            self._set_autostart(bool(value))
        if key in ("free_enabled", "airvpn_key"):
            self.refresh_servers()
        self._push("settings", self._store.settings)   # keep the page in step with tray changes
        return self._store.settings

    def _set_autostart(self, on):
        exe = sys.executable if getattr(sys, "frozen", False) else None
        if not exe:
            return
        args = ["reg", "add" if on else "delete", RUN_KEY, "/v", "Veil", "/f"]
        if on:
            args += ["/d", f'"{exe}" --minimized']
        subprocess.run(args, capture_output=True, creationflags=0x08000000)

    def set_mullvad_account(self, account):
        try:
            dev = providers.mullvad.login(account or "")
        except Exception as e:
            return {"ok": False, "error": str(e)}
        self.refresh_servers()
        return {"ok": True, "device": dev.get("name") or None}

    def mullvad_status(self):
        d = providers.mullvad.device()
        return {"linked": bool(d), "device": d and d.get("name")}

    def set_airvpn_key(self, key):
        return self.set_setting("airvpn_key", (key or "").strip())

    def remove_provider(self, name):
        providers.remove_provider(name)
        if name == "airvpn":
            self._store.set("airvpn_key", "")
        self.refresh_servers()

    def import_configs(self):
        import webview
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=True,
            file_types=("WireGuard configs (*.conf;*.zip)", "All files (*.*)"))
        if not paths:
            return {"added": [], "errors": []}
        res = providers.imported.import_files(list(paths))
        self.refresh_servers()
        n = res["count"] = len(res["added"])
        return res

    def open_url(self, url):
        if url.startswith("https://"):
            webbrowser.open(url)

    # ---- updates ------------------------------------------------------
    def check_update(self, silent=False):
        def run():
            try:
                info = updater.check(VERSION)
            except Exception as e:
                log.info("update check failed: %s", e)
                self._push("update_none", {"version": VERSION, "error": True})
                if not silent:
                    self._toast("Couldn't check for updates. Try again later.", "error")
                return
            self._update = info
            if info:
                self._push("update", info)
            else:
                self._push("update_none", {"version": VERSION})
                if not silent:
                    self._toast(f"Veil {VERSION} is the latest version.", "success")
        threading.Thread(target=run, daemon=True).start()

    def install_update(self):
        info = getattr(self, "_update", None)
        if not info:
            return False
        self._upd_cancel = False
        last = [-1.0]

        def progress(done, total):
            f = done / total
            if f - last[0] >= 0.005 or done >= total:      # ~200 pushes max
                last[0] = f
                self._push("update_progress", {"stage": "download", "progress": f, "done": done, "total": total})

        def run():
            try:
                path = updater.download(info, progress, lambda: self._upd_cancel)
                self._push("update_progress", {"stage": "install"})
                try:
                    engine.disconnect()
                except Exception:
                    pass
                updater.run_installer(path)
                threading.Timer(1.5, lambda: os._exit(0)).start()   # let the screen show "Installing"
            except updater.Cancelled:
                self._push("update_progress", {"stage": "cancelled"})
            except Exception as e:
                log.exception("update failed")
                self._push("update_progress", {"stage": "error", "error": str(e)})
        threading.Thread(target=run, daemon=True).start()
        return True

    def cancel_update(self):
        self._upd_cancel = True

    def open_logs(self):
        os.startfile(store.data_dir())

    def uninstall(self):
        """Remove Veil from this PC. Installed copy -> run its uninstaller; portable -> clean up and delete own folder."""
        try:
            engine.disconnect()
        except Exception:
            pass
        try:
            providers.mullvad.logout()      # frees the Mullvad device slot
        except Exception:
            pass
        self._set_autostart(False)
        try:
            from engine import wg_nt
            wg_nt.delete_driver()
        except Exception:
            pass
        flags = 0x08000000 | 0x00000008     # no window, detached
        data = store.data_dir()
        app_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else None
        unins = app_dir and os.path.join(app_dir, "unins000.exe")
        script = os.path.join(os.environ.get("TEMP", data), "veil_uninstall.cmd")
        lines = ["@echo off", "ping -n 3 127.0.0.1 >nul", f'rmdir /s /q "{data}"']
        if unins and os.path.exists(unins):
            lines.append(f'"{unins}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART')
        elif app_dir:
            lines.append(f'rmdir /s /q "{app_dir}"' if os.path.basename(app_dir).lower() == "veil" and
                         os.path.exists(os.path.join(app_dir, "_internal")) else f'del /f /q "{sys.executable}"')
        lines.append('del "%~f0"')
        with open(script, "w") as f:
            f.write("\r\n".join(lines) + "\r\n")
        subprocess.Popen(["cmd", "/c", script], creationflags=flags, close_fds=True)
        threading.Timer(0.5, lambda: os._exit(0)).start()
        return True

    # ---- custom title bar (frameless window) --------------------------
    def _hwnd(self):
        # our own window handle, never a title lookup (other windows can share the title)
        try:
            return int(self._window.native.Handle.ToInt64())
        except Exception:
            return None

    def _work_area(self, hwnd):
        import ctypes, ctypes.wintypes as W
        class MI(ctypes.Structure):
            _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]
        u = ctypes.windll.user32
        u.MonitorFromWindow.restype = ctypes.c_void_p
        u.MonitorFromWindow.argtypes = [ctypes.c_void_p, W.DWORD]
        u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        mi = MI(); mi.cbSize = ctypes.sizeof(MI)
        u.GetMonitorInfoW(u.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))
        r = mi.rcWork
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def _get_rect(self, hwnd):
        import ctypes, ctypes.wintypes as W
        r = W.RECT()
        ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def _set_rect(self, hwnd, x, y, w, h):
        import ctypes
        u = ctypes.windll.user32
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SetWindowPos(hwnd, None, int(x), int(y), int(w), int(h), 0x0004 | 0x0010)  # NOZORDER | NOACTIVATE

    def win_minimize(self):
        self._window.minimize()

    def win_toggle_max(self):
        hwnd = self._hwnd()
        if not hwnd:
            return False
        if getattr(self, "_restore_rect", None):
            self._set_rect(hwnd, *self._restore_rect); self._restore_rect = None
            return False
        self._restore_rect = self._get_rect(hwnd)
        self._set_rect(hwnd, *self._work_area(hwnd))
        return True

    def win_close(self):
        handler = getattr(self, "_on_close", None)   # set by main.py: hide to tray or quit
        if handler:
            handler()
        else:
            self._window.destroy()

    def win_rect(self):
        hwnd = self._hwnd()
        return list(self._get_rect(hwnd)) if hwnd else None

    def win_set_rect(self, x, y, w, h):
        hwnd = self._hwnd()
        if hwnd:
            self._restore_rect = None
            self._set_rect(hwnd, x, y, max(int(w), 360), max(int(h), 600))

    # ---- for tray -----------------------------------------------------
    def conn_state(self):
        return self._state["state"]

    def last_server_id(self):
        return self._store.last_server

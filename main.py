"""Veil VPN entry point: window (WebView2), tray, single instance."""
import ctypes
import logging
import os
import sys
import threading

import webview

import store
from bridge import Api

ROOT = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
TITLE = "Veil VPN"


def single_instance():
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False, "Global\\VeilVPN_single")
    # 183 = already exists; 5 = exists but owned by a copy running as admin - both mean "running"
    if not h or k32.GetLastError() in (183, 5):
        hwnd = ctypes.windll.user32.FindWindowW(None, TITLE)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        sys.exit(0)


def clear_stale_web_cache():
    """WebView2 caches app.js/app.css over the local HTTP server; after an update it can keep
    serving the old UI. Drop the HTTP + code caches whenever the app version changes."""
    import shutil
    from bridge import VERSION
    marker = store.path("webview_version.txt")
    try:
        with open(marker, encoding="utf-8") as f:
            if f.read().strip() == VERSION:
                return
    except OSError:
        pass
    base = store.path("webview", "EBWebView", "Default")
    for sub in ("Cache", "Code Cache", "GPUCache", "Service Worker"):
        shutil.rmtree(os.path.join(base, sub), ignore_errors=True)
    try:
        with open(marker, "w", encoding="utf-8") as f:
            f.write(VERSION)
    except OSError:
        pass


def make_tray(api, window, quit_app):
    try:
        import pystray
        from PIL import Image
        import providers
    except ImportError:
        logging.exception("tray unavailable")
        return None
    import icons as icon_art
    icons = icon_art.tray_pair(api._store.get("theme"))

    def show(*_):
        window.show(); window.restore()

    def label(sid):
        s = providers.get_server(sid) or {}
        return ", ".join(x for x in (s.get("city"), s.get("country")) if x) or sid

    def recent_item(sid):
        return pystray.MenuItem(label(sid), lambda *_: api.connect(sid))

    def toggle_ks(*_):
        api.set_setting("kill_switch", not api._store.get("kill_switch"))
        tray.menu = menu()

    def menu():
        st = api.conn_state()
        connected = st == "connected"
        srv = (api._state.get("server") or {}) if connected else {}
        status = f"Protected · {srv.get('country', '')}" if connected else st.capitalize() if st != "disconnected" else "Not protected"
        recents = [r for r in api._store.recents if r][:3]
        return pystray.Menu(
            pystray.MenuItem(status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Veil", show, default=True),
            pystray.MenuItem("Quick connect", lambda *_: api.connect_fastest(), visible=not connected),
            pystray.MenuItem("Recent", pystray.Menu(*[recent_item(r) for r in recents]), visible=bool(recents)),
            pystray.MenuItem("Disconnect", lambda *_: api.disconnect(), visible=connected),
            pystray.MenuItem("Kill switch", toggle_ks, checked=lambda _: bool(api._store.get("kill_switch"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Veil", lambda *_: quit_app()),
        )

    tray = pystray.Icon("Veil", icons["off"], TITLE, menu())

    def on_theme(theme):
        icons.update(icon_art.tray_pair(theme))
        tray.icon = icons["on" if api.conn_state() == "connected" else "off"]
        icon_art.set_window_icon(api._hwnd(), theme)
    api._on_theme = on_theme
    threading.Timer(1.5, lambda: icon_art.set_window_icon(api._hwnd(), api._store.get("theme"))).start()

    def on_state(state):
        tray.icon = icons["on" if state == "connected" else "off"]
        tray.title = f"{TITLE} — {'Protected' if state == 'connected' else state.capitalize()}"
        tray.menu = menu()
    threading.Thread(target=tray.run, daemon=True).start()
    return tray, on_state


def main():
    single_instance()
    logging.basicConfig(filename=store.path("veil.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    clear_stale_web_cache()
    api = Api()
    minimized = "--minimized" in sys.argv
    window = webview.create_window(TITLE, os.path.join(ROOT, "web", "index.html"), js_api=api,
                                   width=1280, height=780, min_size=(360, 600),
                                   background_color="#0a1214", hidden=minimized,
                                   frameless=True, easy_drag=False)
    state = {"quitting": False, "tray": None}

    def quit_app():
        state["quitting"] = True
        try:
            import engine
            engine.disconnect()
        except Exception:
            pass
        if state["tray"]:
            state["tray"].stop()
        window.destroy()

    def on_closing():
        if state["quitting"] or not api._store.get("close_to_tray") or not state["tray"]:
            try:
                import engine
                engine.disconnect()
            except Exception:
                pass
            return True
        window.hide()
        return False

    def started():
        t = make_tray(api, window, quit_app)
        on_state = None
        if t:
            state["tray"], on_state = t
        api.attach(window, on_state)
        if api._store.get("check_updates"):
            threading.Timer(4, lambda: api.check_update(silent=True)).start()
        mode = api._store.get("auto_connect")
        if mode == "fastest":
            api.connect_fastest()
        elif mode == "last" and api.last_server_id():
            api.connect(api.last_server_id())

    def close_button():
        if api._store.get("close_to_tray") and state["tray"]:
            window.hide()
        else:
            quit_app()
    api._on_close = close_button
    window.events.closing += on_closing
    webview.start(started, gui="edgechromium", private_mode=False,
                  storage_path=store.path("webview"))


if __name__ == "__main__":
    main()

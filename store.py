r"""Persistent state for Veil: settings, favorites, recents, last server.

Data dir: %LOCALAPPDATA%\Veil (override with VEIL_DATA_DIR for tests).
All writes are atomic (temp file + os.replace).
"""
import json, os, tempfile, threading

DEFAULTS = {
    "kill_switch": True,
    "allow_lan": True,
    "auto_connect": "off",          # off | last | fastest
    "check_updates": True,
    "start_with_windows": False,
    "close_to_tray": True,
    "theme": "tide",                # system | tide | ember | glacier | moss | midnight | rose
    "dns": "vpn",                   # vpn | cloudflare | quad9 | custom
    "custom_dns": "",
    "mtu": 1420,
    "block_ads": True,              # DNS-level ad + tracker blocking while connected
    "block_malware": False,
    "free_enabled": True,
    "airvpn_key": "",
}
THEMES = ("system", "tide", "ember", "glacier", "moss", "midnight", "rose", "halflife", "retrowave", "bit")
THEME_MIGRATE = {"dark": "tide", "light": "glacier"}
RECENTS_MAX = 3
_lock = threading.RLock()


def data_dir():
    d = os.environ.get("VEIL_DATA_DIR") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Veil")
    for sub in ("", "servers", "cache"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d


def path(*parts):
    return os.path.join(data_dir(), *parts)


def atomic_write(file_path, data):
    """Write str/bytes atomically."""
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(file_path), prefix=".tmp-")
    try:
        with os.fdopen(fd, mode, **({} if mode == "wb" else {"encoding": "utf-8", "newline": "\n"})) as f:
            f.write(data)
        os.replace(tmp, file_path)
    except BaseException:
        try: os.remove(tmp)
        except OSError: pass
        raise


def read_json(file_path, default=None):
    try:
        with open(file_path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(file_path, obj):
    atomic_write(file_path, json.dumps(obj, indent=2, ensure_ascii=False))


class Store:
    """settings.json = {"settings": {...}, "favorites": [...], "recents": [...], "last_server": id|None}"""

    def __init__(self, file_path=None):
        self.file = file_path or path("settings.json")
        raw = read_json(self.file, {}) or {}
        s = dict(DEFAULTS); s.update({k: v for k, v in (raw.get("settings") or {}).items()})
        s["theme"] = THEME_MIGRATE.get(s.get("theme"), s.get("theme")) or "tide"
        self.settings = s
        self.favorites = list(raw.get("favorites") or [])
        self.recents = list(raw.get("recents") or [])[:RECENTS_MAX]
        self.last_server = raw.get("last_server")

    def save(self):
        with _lock:
            write_json(self.file, {"settings": self.settings, "favorites": self.favorites,
                                   "recents": self.recents, "last_server": self.last_server})

    def get(self, key):
        return self.settings.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        if key not in DEFAULTS:
            raise KeyError(key)
        if key == "theme":
            value = THEME_MIGRATE.get(value, value)
            if value not in THEMES:
                raise ValueError(f"Unknown theme: {value}")
        self.settings[key] = value; self.save()

    def toggle_favorite(self, server_id):
        if server_id in self.favorites:
            self.favorites.remove(server_id); fav = False
        else:
            self.favorites.append(server_id); fav = True
        self.save(); return fav

    def note_connected(self, server_id):
        self.last_server = server_id
        self.recents = [server_id] + [r for r in self.recents if r != server_id]
        self.recents = self.recents[:RECENTS_MAX]
        self.save()

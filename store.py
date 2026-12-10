r"""Persistent state for Veil: settings, favorites, recents, last server.

Data dir: %LOCALAPPDATA%\Veil (override with VEIL_DATA_DIR for tests).
All writes are atomic (temp file + os.replace).
"""
import json, os, re, tempfile, threading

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
    "custom_themes": [],            # [{id, name, mode, bg, surface, text, accent, accent2, font, radius, glow, scanlines}]
}
THEMES = ("system", "tide", "ember", "glacier", "moss", "midnight", "rose", "halflife", "retrowave", "bit")
THEME_MIGRATE = {"dark": "tide", "light": "glacier"}
CUSTOM_MAX = 40
CUSTOM_FONTS = ("system", "rounded", "serif", "mono", "retro")
_CUSTOM_ID = re.compile(r"^custom-[a-z0-9-]{1,40}$")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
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


def clean_custom_theme(t):
    """Validate one custom theme dict; returns a clean copy or raises ValueError (plain English)."""
    if not isinstance(t, dict):
        raise ValueError("A custom theme is malformed.")
    tid = str(t.get("id") or "")
    if not _CUSTOM_ID.match(tid):
        raise ValueError("A custom theme has an invalid id.")
    name = str(t.get("name") or "").strip()
    if not name or len(name) > 24:
        raise ValueError("Theme name must be 1 to 24 characters.")
    out = {"id": tid, "name": name, "mode": "light" if t.get("mode") == "light" else "dark"}
    for k in ("bg", "surface", "text", "accent", "accent2"):
        v = str(t.get(k) or "")
        if not _HEX.match(v):
            raise ValueError(f"Theme colour '{k}' must look like #12ab34.")
        out[k] = v.lower()
    out["font"] = t.get("font") if t.get("font") in CUSTOM_FONTS else "system"
    try:
        out["radius"] = max(0, min(20, int(t.get("radius", 16))))
    except (TypeError, ValueError):
        out["radius"] = 16
    out["glow"] = bool(t.get("glow")); out["scanlines"] = bool(t.get("scanlines"))
    return out


def clean_custom_themes(lst, strict=True):
    """Clean a list of custom themes. strict=False silently drops broken entries (used on load)."""
    if not isinstance(lst, list):
        if strict:
            raise ValueError("Custom themes must be a list.")
        return []
    out, seen = [], set()
    for t in lst:
        try:
            c = clean_custom_theme(t)
        except ValueError:
            if strict:
                raise
            continue
        if c["id"] in seen:
            if strict:
                raise ValueError("Two custom themes share the same id.")
            continue
        seen.add(c["id"]); out.append(c)
    if len(out) > CUSTOM_MAX:
        if strict:
            raise ValueError(f"You can keep up to {CUSTOM_MAX} custom themes.")
        out = out[:CUSTOM_MAX]
    return out


def custom_accent(theme, file_path=None):
    """Accent hex of a custom theme as saved on disk, or None (used by icons.py)."""
    if not str(theme or "").startswith("custom-"):
        return None
    raw = read_json(file_path or path("settings.json"), {}) or {}
    for t in clean_custom_themes((raw.get("settings") or {}).get("custom_themes") or [], strict=False):
        if t["id"] == theme:
            return t["accent"]
    return None


class Store:
    """settings.json = {"settings": {...}, "favorites": [...], "recents": [...], "last_server": id|None}"""

    def __init__(self, file_path=None):
        self.file = file_path or path("settings.json")
        raw = read_json(self.file, {}) or {}
        s = dict(DEFAULTS); s.update({k: v for k, v in (raw.get("settings") or {}).items()})
        s["theme"] = THEME_MIGRATE.get(s.get("theme"), s.get("theme")) or "tide"
        s["custom_themes"] = clean_custom_themes(s.get("custom_themes"), strict=False)
        self.settings = s
        if not self._theme_ok(s["theme"]):
            s["theme"] = "tide"
        self.favorites = list(raw.get("favorites") or [])
        self.recents = list(raw.get("recents") or [])[:RECENTS_MAX]
        self.last_server = raw.get("last_server")

    def save(self):
        with _lock:
            write_json(self.file, {"settings": self.settings, "favorites": self.favorites,
                                   "recents": self.recents, "last_server": self.last_server})

    def _theme_ok(self, theme):
        if theme in THEMES:
            return True
        return str(theme).startswith("custom-") and any(t["id"] == theme for t in self.settings.get("custom_themes") or [])

    def get(self, key):
        return self.settings.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        if key not in DEFAULTS:
            raise KeyError(key)
        if key == "theme":
            value = THEME_MIGRATE.get(value, value)
            if str(value).startswith("custom-"):
                if not self._theme_ok(value):
                    value = "tide"          # a deleted/unknown custom theme quietly falls back
            elif value not in THEMES:
                raise ValueError(f"Unknown theme: {value}")
        if key == "custom_themes":
            value = clean_custom_themes(value)
            self.settings[key] = value
            if not self._theme_ok(self.settings.get("theme")):
                self.settings["theme"] = "tide"   # the active custom theme was deleted
            self.save(); return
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

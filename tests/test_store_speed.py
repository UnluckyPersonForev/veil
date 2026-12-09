"""Theme migration, speed-test math and the map data file (offline)."""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import store  # noqa: E402
import speedtest  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_theme_default_and_migration(tmp_path):
    f = tmp_path / "settings.json"
    assert store.Store(str(f)).settings["theme"] == "tide"
    f.write_text(json.dumps({"settings": {"theme": "light"}}))
    s = store.Store(str(f))
    assert s.settings["theme"] == "glacier"
    s.set("theme", "dark")
    assert s.settings["theme"] == "tide"
    s.set("theme", "ember")
    try:
        s.set("theme", "neon")
        assert False, "unknown theme accepted"
    except ValueError:
        pass


def test_meter_rate():
    m = speedtest._Meter()
    m.rate_mbps()
    m.add(1_000_000)
    assert m.rate_mbps() >= 0


def test_map_data():
    js = open(os.path.join(ROOT, "web", "world.js"), encoding="utf-8").read()
    data = json.loads(js[js.index("=") + 1:].rstrip().rstrip(";"))
    assert len(data["paths"]) > 150
    for cc in ("fr", "no", "de", "us", "ua"):
        assert cc in data["paths"] and cc in data["c"]
    assert "aq" not in data["paths"]
    assert len(js) < 300_000


def test_api_attrs_private():
    import bridge
    a = bridge.Api()
    assert all(k.startswith("_") for k in vars(a))

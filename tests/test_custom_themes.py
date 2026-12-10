"""Custom themes: validation, persistence, fallback to Tide, icon accent lookup."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import store  # noqa: E402

SAMPLE = {"id": "custom-sunset", "name": "Sunset", "mode": "dark", "bg": "#1A1020", "surface": "#241830",
          "text": "#fff4e8", "accent": "#ff7a45", "accent2": "#6ad1ff", "font": "rounded", "radius": 10,
          "glow": True, "scanlines": False}


def test_default_is_empty_list(tmp_path):
    assert store.Store(str(tmp_path / "s.json")).settings["custom_themes"] == []


def test_save_select_and_roundtrip(tmp_path):
    f = str(tmp_path / "s.json")
    s = store.Store(f)
    s.set("custom_themes", [SAMPLE])
    s.set("theme", "custom-sunset")
    again = store.Store(f)
    assert again.settings["theme"] == "custom-sunset"
    t = again.settings["custom_themes"][0]
    assert t["bg"] == "#1a1020" and t["font"] == "rounded" and t["radius"] == 10 and t["glow"] is True


def test_unknown_custom_falls_back_to_tide(tmp_path):
    s = store.Store(str(tmp_path / "s.json"))
    s.set("theme", "custom-nope")          # never raises "Unknown theme"
    assert s.settings["theme"] == "tide"


def test_deleting_active_custom_switches_to_tide(tmp_path):
    f = str(tmp_path / "s.json")
    s = store.Store(f)
    s.set("custom_themes", [SAMPLE]); s.set("theme", "custom-sunset")
    s.set("custom_themes", [])
    assert s.settings["theme"] == "tide"
    assert store.Store(f).settings["theme"] == "tide"


def test_broken_file_loads_quietly(tmp_path):
    f = tmp_path / "s.json"
    bad = dict(SAMPLE, id="custom-bad", bg="red")
    f.write_text(json.dumps({"settings": {"theme": "custom-bad", "custom_themes": [bad, SAMPLE, "junk"]}}))
    s = store.Store(str(f))
    assert [t["id"] for t in s.settings["custom_themes"]] == ["custom-sunset"]
    assert s.settings["theme"] == "tide"


@pytest.mark.parametrize("patch", [
    {"name": ""}, {"name": "x" * 25}, {"id": "sunset"}, {"id": "custom-Bad Id"},
    {"accent": "#fff"}, {"text": "white"},
])
def test_invalid_entries_rejected(tmp_path, patch):
    s = store.Store(str(tmp_path / "s.json"))
    with pytest.raises(ValueError):
        s.set("custom_themes", [dict(SAMPLE, **patch)])
    assert s.settings["custom_themes"] == []


def test_duplicates_and_clamping(tmp_path):
    s = store.Store(str(tmp_path / "s.json"))
    with pytest.raises(ValueError):
        s.set("custom_themes", [SAMPLE, SAMPLE])
    s.set("custom_themes", [dict(SAMPLE, radius=99, font="comic", mode="weird")])
    t = s.settings["custom_themes"][0]
    assert t["radius"] == 20 and t["font"] == "system" and t["mode"] == "dark"


def test_custom_accent_lookup(tmp_path):
    f = str(tmp_path / "s.json")
    s = store.Store(f); s.set("custom_themes", [SAMPLE])
    assert store.custom_accent("custom-sunset", f) == "#ff7a45"
    assert store.custom_accent("custom-gone", f) is None
    assert store.custom_accent("tide", f) is None

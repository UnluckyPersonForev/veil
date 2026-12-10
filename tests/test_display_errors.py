"""Connect errors read as sentences; settings changes reach the page (offline)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge  # noqa: E402
import providers  # noqa: E402


def test_friendly_error_never_shows_raw_text():
    gone = bridge.GONE_MSG
    assert bridge.friendly_error(KeyError("free-jp-12345")) == gone
    assert bridge.friendly_error(bridge.ServerGone()) == gone
    assert bridge.friendly_error(providers.airvpn.AirVPNError("unknown AirVPN server air-x")) == gone
    assert "API key" in bridge.friendly_error(providers.airvpn.AirVPNError("AirVPN API key not set"))
    assert "didn't answer" in bridge.friendly_error(TimeoutError())
    assert bridge.friendly_error(RuntimeError()) == "Couldn't connect. Try another location."
    msg = "Mullvad didn't accept that account number."
    assert bridge.friendly_error(providers.mullvad.MullvadError(msg)) == msg


def test_set_setting_pushes_settings():
    class FakeStore:
        settings = {"kill_switch": False}

        def set(self, k, v):
            self.settings[k] = v

        def get(self, k):
            return self.settings.get(k)

    a = bridge.Api.__new__(bridge.Api)
    a._store, pushed = FakeStore(), []
    a._push = lambda kind, payload: pushed.append((kind, dict(payload)))
    a.set_setting("kill_switch", True)
    assert pushed == [("settings", {"kill_switch": True})]

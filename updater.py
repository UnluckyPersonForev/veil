"""Update check + install from GitHub Releases (repo set in UPDATE_REPO)."""
import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request

UPDATE_REPO = "UnluckyPersonForev/veil"          # filled in by release tooling
ASSET = "VeilInstaller.exe"
UA = "Veil-updater"


def _ver(v):
    return tuple(int(x) for x in v.lstrip("vV").split(".")[:3] if x.isdigit())


def _latest_via_redirect():
    """No-API fallback: /releases/latest redirects to /releases/tag/vX.Y.Z. Not rate limited, so it
    works on VPN exit IPs whose shared GitHub API quota (60/h) is used up."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(f"https://github.com/{UPDATE_REPO}/releases/latest", headers={"User-Agent": UA}, method="HEAD")
    try:
        opener.open(req, timeout=12)
        return None
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location", "")
    tag = loc.rstrip("/").rsplit("/", 1)[-1]
    if not tag.startswith("v"):
        return None
    return {"version": tag.lstrip("vV"), "notes": "",
            "url": f"https://github.com/{UPDATE_REPO}/releases/download/{tag}/{ASSET}", "size": 0}


def latest():
    """{version, notes, url, size} of the newest release, or None."""
    try:
        return _latest_api()
    except Exception:
        return _latest_via_redirect()


def _latest_api():
    req = urllib.request.Request(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",
                                 headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=12) as r:
        rel = json.load(r)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == ASSET), None)
    if not asset:
        return None
    return {"version": rel["tag_name"].lstrip("vV"), "notes": (rel.get("body") or "").strip()[:600],
            "url": asset["browser_download_url"], "size": asset.get("size", 0)}


def check(current):
    """Newer release info, or None when up to date."""
    info = latest()
    return info if info and _ver(info["version"]) > _ver(current) else None


class Cancelled(Exception):
    pass


def download(info, progress=None, cancelled=None):
    """progress(done_bytes, total_bytes); cancelled() -> True stops the download (raises Cancelled)."""
    path = os.path.join(tempfile.gettempdir(), f"VeilInstaller-{info['version']}.exe")
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r, open(path + ".part", "wb") as f:
        total, done = int(r.headers.get("Content-Length") or info.get("size") or 0), 0
        while True:
            if cancelled and cancelled():
                raise Cancelled()
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk); done += len(chunk)
            if progress and total:
                progress(done, total)
    os.replace(path + ".part", path)
    return path


def run_installer(path):
    """Silent install over the current copy; the installer relaunches Veil when done."""
    subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     creationflags=0x00000008, close_fds=True)

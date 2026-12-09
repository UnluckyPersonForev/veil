"""Run bundled openvpn.exe (wintun driver) and follow its progress."""
import os
import re
import socket
import subprocess
import tempfile
import threading
import time

from .wg_nt import resource_dir

NO_WINDOW = 0x08000000
DEV_NODE = "Veil OpenVPN"


def exe_path():
    return os.path.join(resource_dir(), "bin", "openvpn", "openvpn.exe")


class OpenVPN:
    def __init__(self, ovpn_path, log_path=None):
        self.ovpn_path = ovpn_path
        self.workdir = tempfile.mkdtemp(prefix="veil-ovpn-")
        self.status_path = os.path.join(self.workdir, "status.txt")
        self.log_path = log_path or os.path.join(self.workdir, "openvpn.log")
        self.proc = None
        self.connected = threading.Event()
        self.failed = None
        self.lines = []
        with socket.socket() as t:
            t.bind(("127.0.0.1", 0))
            self.mgmt_port = t.getsockname()[1]

    def start(self):
        args = [exe_path(), "--config", self.ovpn_path, "--windows-driver", "wintun", "--dev-node", DEV_NODE,
                "--status", self.status_path, "1", "--block-outside-dns", "--verb", "3",
                "--connect-retry-max", "2", "--auth-nocache",
                "--management", "127.0.0.1", str(self.mgmt_port)]
        self.proc = subprocess.Popen(args, cwd=os.path.dirname(os.path.abspath(self.ovpn_path)),
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW, text=True, errors="replace")
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        with open(self.log_path, "a", encoding="utf-8") as log:
            for line in self.proc.stdout:
                log.write(line)
                log.flush()
                self.lines = (self.lines + [line.rstrip()])[-200:]
                if "Initialization Sequence Completed" in line:
                    self.connected.set()
                elif re.search(r"AUTH_FAILED|Exiting due to fatal error|All connections have been connect-retry",
                               line):
                    self.failed = line.strip()
        if not self.connected.is_set() and not self.failed:
            self.failed = "openvpn exited"

    def wait(self, timeout=45):
        end = time.time() + timeout
        while time.time() < end:
            if self.connected.is_set():
                return True
            if self.failed or (self.proc and self.proc.poll() is not None):
                raise RuntimeError(self.failed or "openvpn exited")
            time.sleep(0.1)
        raise TimeoutError("OpenVPN did not connect in time")

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stats(self):
        """Bytes from the --status file (rewritten every second)."""
        return parse_status(self.status_path)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:  # graceful: lets openvpn remove its routes and DNS
                with socket.create_connection(("127.0.0.1", self.mgmt_port), 2) as m:
                    m.sendall(b"signal SIGTERM\n")
                self.proc.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


def parse_status(path):
    rx = tx = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("TUN/TAP read bytes,"):
                    tx = int(line.split(",")[1])  # read from tun = sent to server
                elif line.startswith("TUN/TAP write bytes,"):
                    rx = int(line.split(",")[1])
    except (OSError, ValueError):
        pass
    return {"rx": rx, "tx": tx, "handshake": None}


def remote_of(ovpn_text):
    """First 'remote host port [proto]' of an ovpn file."""
    m = re.search(r"^\s*remote\s+(\S+)(?:\s+(\d+))?", ovpn_text, re.M)
    return (m.group(1), int(m.group(2) or 1194)) if m else (None, None)

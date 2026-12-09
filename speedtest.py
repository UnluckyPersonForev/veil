"""Speed test against Cloudflare (speed.cloudflare.com), stdlib only.

run(emit, cancel) measures ping/jitter (TTFB of tiny requests), then download and
upload with parallel keep-alive streams and ramping request sizes. emit(dict) gets
progress events: {phase, value_mbps, progress, ping, jitter, done, ...}.
"""
import http.client
import re
import ssl
import statistics
import threading
import time

HOST = "speed.cloudflare.com"
STREAMS = 5
PHASE_SEC = 8.0
PING_N = 10
CHUNK = 64 * 1024
_ctx = ssl.create_default_context()


def _conn():
    return http.client.HTTPSConnection(HOST, timeout=10, context=_ctx)


def measure_ping(cancel, n=PING_N):
    c = _conn()
    samples = []
    try:
        c.request("GET", "/__down?bytes=0")  # warm-up: TLS handshake
        c.getresponse().read()
        for _ in range(n):
            if cancel.is_set():
                break
            t0 = time.perf_counter()
            c.request("GET", "/__down?bytes=0", headers={"Cache-Control": "no-cache"})
            r = c.getresponse()
            t1 = time.perf_counter()
            r.read()
            ms = (t1 - t0) * 1000
            # Cloudflare reports its own processing time; subtract it to get network RTT
            m = re.search(r"dur=([\d.]+)", r.getheader("Server-Timing") or "")
            if m:
                ms = max(ms - float(m.group(1)), 0.1)
            samples.append(ms)
    finally:
        c.close()
    if not samples:
        raise RuntimeError("No answer from the test server")
    med = statistics.median(samples)
    kept = [s for s in samples if s <= med * 3] or samples  # one stalled packet shouldn't own the jitter
    jit = statistics.mean(abs(a - b) for a, b in zip(kept, kept[1:])) if len(kept) > 1 else 0.0
    return med, jit


class _Meter:
    def __init__(self):
        self.lock = threading.Lock()
        self.total = 0
        self.log = []  # (t, total)

    def add(self, n):
        with self.lock:
            self.total += n

    def rate_mbps(self, window=2.0):
        now = time.perf_counter()
        with self.lock:
            self.log.append((now, self.total))
            while len(self.log) > 2 and now - self.log[0][0] > window:
                self.log.pop(0)
            (t0, b0), (t1, b1) = self.log[0], self.log[-1]
        return (b1 - b0) * 8 / 1e6 / (t1 - t0) if t1 > t0 else 0.0


def _down_worker(meter, stop, errors):
    size = 1_000_000
    c = _conn()
    try:
        while not stop.is_set():
            t0 = time.perf_counter()
            c.request("GET", f"/__down?bytes={size}")
            r = c.getresponse()
            while not stop.is_set():
                b = r.read(CHUNK)
                if not b:
                    break
                meter.add(len(b))
            if stop.is_set():
                break
            if time.perf_counter() - t0 < 1.0:
                size = min(size * 2, 50_000_000)
    except Exception as e:
        errors.append(e)
    finally:
        c.close()


_PAYLOAD = b"\0" * CHUNK


def _up_worker(meter, stop, errors):
    size = 500_000
    c = _conn()
    try:
        while not stop.is_set():
            t0 = time.perf_counter()
            c.putrequest("POST", "/__up")
            c.putheader("Content-Type", "application/octet-stream")
            c.putheader("Content-Length", str(size))
            c.endheaders()
            sent = 0
            while sent < size:
                n = min(CHUNK, size - sent)
                c.send(_PAYLOAD[:n])
                sent += n
                meter.add(n)
                if stop.is_set():
                    break
            if stop.is_set():
                break
            c.getresponse().read()
            if time.perf_counter() - t0 < 1.0:
                size = min(size * 2, 25_000_000)
    except Exception as e:
        errors.append(e)
    finally:
        c.close()


def _transfer(worker, phase, base, emit, cancel, extra):
    meter, stop, errors = _Meter(), threading.Event(), []
    ts = [threading.Thread(target=worker, args=(meter, stop, errors), daemon=True) for _ in range(STREAMS)]
    for t in ts:
        t.start()
    start = time.perf_counter()
    warm = None
    rate = 0.0
    while True:
        time.sleep(0.25)
        el = time.perf_counter() - start
        rate = meter.rate_mbps()
        if warm is None and el >= 1.0:
            warm = (time.perf_counter(), meter.total)
        emit({"phase": phase, "value_mbps": round(rate, 2), "progress": round(base + min(el / PHASE_SEC, 1) * 0.45, 3),
              "done": False, **extra})
        if el >= PHASE_SEC or cancel.is_set() or (errors and len(errors) == STREAMS):
            break
    stop.set()
    if errors and len(errors) == STREAMS:
        raise RuntimeError("The test server stopped answering")
    if warm:
        t0, b0 = warm
        dt = time.perf_counter() - t0
        if dt > 0.5:
            rate = (meter.total - b0) * 8 / 1e6 / dt
    return round(rate, 2)


def run(emit, cancel):
    """Full test. Returns {ping, jitter, down, up} or raises."""
    emit({"phase": "ping", "value_mbps": 0, "progress": 0.02, "done": False})
    ping, jitter = measure_ping(cancel)
    ping, jitter = round(ping, 1), round(jitter, 1)
    extra = {"ping": ping, "jitter": jitter}
    emit({"phase": "ping", "value_mbps": 0, "progress": 0.08, "done": False, **extra})
    if cancel.is_set():
        raise InterruptedError
    down = _transfer(_down_worker, "download", 0.08, emit, cancel, extra)
    extra["download"] = down
    if cancel.is_set():
        raise InterruptedError
    up = _transfer(_up_worker, "upload", 0.53, emit, cancel, extra)
    if cancel.is_set():
        raise InterruptedError
    return {"ping": ping, "jitter": jitter, "down": down, "up": up}

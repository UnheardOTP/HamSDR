"""48 kHz mono audio output through sounddevice, with a small jitter buffer."""
from __future__ import annotations
import threading
from collections import deque
import numpy as np

try:
    import sounddevice as sd
except Exception:                       # pragma: no cover
    sd = None

FS = 48000


def list_output_devices():
    if sd is None:
        return []
    out = []
    try:
        apis = sd.query_hostapis()
        devs = [(i, d) for i, d in enumerate(sd.query_devices()) if d["max_output_channels"] > 0]
        # Windows lists every device once per host API (MME, DirectSound, WASAPI, WDM-KS).  Show a
        # single API - DirectSound resamples to 48 kHz for us - falling back to MME / whatever exists.
        names = {a["name"] for a in apis}
        pref = next((p for p in ("Windows DirectSound", "MME") if p in names), None)
        for i, d in devs:
            api = apis[d["hostapi"]]["name"]
            if pref and api != pref:
                continue
            if d["name"].startswith("Primary Sound"):
                continue
            out.append((i, d["name"] if pref else "%s  (%s)" % (d["name"], api)))
    except Exception:
        pass
    return out


class AudioOutput:
    def __init__(self):
        self.stream = None
        self.q = deque()
        self.buffered = 0
        self.cur = np.zeros(0, np.float32)
        self.lock = threading.Lock()
        self.max_buffer = FS // 3
        self.underruns = 0
        self.error = ""

    def start(self, device=None):
        self.stop()
        if sd is None:
            self.error = "sounddevice not installed"
            return False
        try:
            self.stream = sd.OutputStream(samplerate=FS, channels=1, dtype="float32",
                                          device=device, callback=self._cb, blocksize=480,
                                          latency="low")
            self.stream.start()
            self.error = ""
            return True
        except Exception as e:
            self.stream = None
            self.error = str(e)
            return False

    def stop(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        with self.lock:
            self.q.clear()
            self.buffered = 0
            self.cur = np.zeros(0, np.float32)

    def push(self, a):
        with self.lock:
            self.q.append(a)
            self.buffered += len(a)
            while self.buffered > self.max_buffer and len(self.q) > 1:
                self.buffered -= len(self.q.popleft())

    def _cb(self, outdata, frames, time_info, status):
        out = outdata[:, 0]
        n = 0
        with self.lock:
            while n < frames:
                if len(self.cur) == 0:
                    if not self.q:
                        break
                    self.cur = self.q.popleft()
                    self.buffered -= len(self.cur)
                k = min(frames - n, len(self.cur))
                out[n:n + k] = self.cur[:k]
                self.cur = self.cur[k:]
                n += k
        if n < frames:
            out[n:] = 0
            self.underruns += 1

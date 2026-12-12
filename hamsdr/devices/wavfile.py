"""Play back an IQ recording (2-channel 16-bit PCM WAV, SDR# style)."""
from __future__ import annotations
import re, threading, time, wave
import numpy as np
from .base import SDRDevice, DeviceInfo, DeviceError


class WavIQDevice(SDRDevice):
    backend = "file"
    realtime = False

    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.label = "File: " + path.replace("\\", "/").split("/")[-1]
        self.run = False
        self.thread = None
        self.loop = True

    @staticmethod
    def enumerate(): return []

    def open(self):
        w = wave.open(self.path, "rb")
        if w.getnchannels() != 2 or w.getsampwidth() != 2:
            raise DeviceError("IQ file must be 2-channel 16-bit PCM WAV")
        self.file_fs = w.getframerate()
        w.close()
        self.fs = self.file_fs
        m = re.search(r"(\d+(?:\.\d+)?)\s*kHz", self.path, re.I)
        if m:
            self.center = float(m.group(1)) * 1e3

    def set_center(self, hz): pass                      # fixed content
    def set_sample_rate(self, fs): pass

    def start(self, sink):
        self.sink = sink
        self.run = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.run = False
        if self.thread:
            self.thread.join(1)
            self.thread = None

    def close(self): self.stop()

    def _loop(self):
        w = wave.open(self.path, "rb")
        n = (self.fs // 40) // 48 * 48 or 4800
        nxt = time.perf_counter()
        while self.run:
            raw = w.readframes(n)
            if len(raw) < n * 4:
                if not self.loop:
                    break
                w.rewind()
                continue
            a = np.frombuffer(raw, np.int16).astype(np.float32).reshape(-1, 2) / 32768.0
            self.sink((a[:, 0] + 1j * a[:, 1]).astype(np.complex64))
            nxt += n / self.fs
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
        w.close()

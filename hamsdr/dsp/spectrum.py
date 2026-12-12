"""Panadapter spectrum: full-rate FFT or zoomed (mix + decimate + FFT)."""
from __future__ import annotations
import numpy as np
from .decimator import Decimator, Mixer


def valid_spans(fs: int) -> list[int]:
    n = fs // 48000
    return [48000 * k for k in range(1, n + 1) if n % k == 0]


class SpectrumAnalyzer:
    def __init__(self, fs: int):
        self.configure(fs)
        self.fft_size = 16384
        self.avg_mode = "video"           # off | video (average of dB) | power (average of linear power)
        self.avg_n = 4                    # time constant, in spectrum frames
        self.window_cache = {}
        self.acc = None

    def configure(self, fs, span=None, view_offset=0.0):
        self.fs = fs
        self.span = span or fs
        self.view_offset = view_offset
        self.mixer = Mixer()
        self.dec = None if self.span >= fs else Decimator(fs, self.span, pass_frac=0.45)
        self.buf = np.zeros(0, np.complex64)
        self.acc = None
        self.residual = np.zeros(0, np.complex64)

    def set_averaging(self, mode: str, n: int):
        if mode != self.avg_mode:
            self.acc = None                 # video and power accumulators are not interchangeable
        self.avg_mode, self.avg_n = mode, max(1, int(n))

    def reset_average(self):
        self.acc = None

    def _win(self, n):
        w = self.window_cache.get(n)
        if w is None:
            k = np.arange(n)
            a = (0.35875, 0.48829, 0.14128, 0.01168)       # Blackman-Harris
            w = (a[0] - a[1] * np.cos(2 * np.pi * k / n) + a[2] * np.cos(4 * np.pi * k / n)
                 - a[3] * np.cos(6 * np.pi * k / n)).astype(np.float32)
            self.window_cache = {n: w}
        return w

    def feed(self, x):
        """Append raw IQ (any length) to the working buffer."""
        if self.dec is not None:
            x = np.concatenate([self.residual, x])
            r = self.dec.ratio
            usable = len(x) // r * r
            self.residual = x[usable:]
            x = self.dec.process(self.mixer.process(x[:usable], self.view_offset, self.fs))
        self.buf = np.concatenate([self.buf, x])[-self.fft_size * 2:]

    def compute(self):
        """Returns (dB array fftshifted, bin_hz, center_offset_hz) or None."""
        n = self.fft_size
        if len(self.buf) < n:
            return None
        seg = self.buf[-n:]
        w = self._win(n)
        X = np.fft.fftshift(np.fft.fft(seg * w))
        p = (X.real ** 2 + X.imag ** 2) / (w.sum() ** 2)
        a = 0.0 if self.avg_mode == "off" or self.avg_n <= 1 else 1.0 - 1.0 / self.avg_n
        if self.avg_mode == "power":
            if self.acc is None or len(self.acc) != n:
                self.acc = p.astype(np.float32)
            else:
                self.acc = a * self.acc + (1 - a) * p
            out = 10 * np.log10(self.acc + 1e-15).astype(np.float32)
        else:
            db = 10 * np.log10(p + 1e-15).astype(np.float32)
            if self.acc is None or len(self.acc) != n:
                self.acc = db
            else:
                self.acc = a * self.acc + (1 - a) * db
            out = self.acc
        rate = self.span if self.dec is not None else self.fs
        return out.copy(), rate / n

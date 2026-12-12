"""Stateful polyphase FIR decimation cascade + NCO mixer for complex IQ."""
from __future__ import annotations
import math
import numpy as np
from scipy.signal import upfirdn, firwin, kaiserord


def _factor_stages(d: int, max_stage: int = 8) -> list[int]:
    primes, n, p = [], d, 2
    while n > 1:
        while n % p == 0:
            primes.append(p)
            n //= p
        p += 1
    primes.sort(reverse=True)
    stages, cur = [], 1
    for pr in primes:
        if cur * pr <= max_stage:
            cur *= pr
        else:
            stages.append(cur)
            cur = pr
    if cur > 1:
        stages.append(cur)
    return stages or [1]


class _Stage:
    def __init__(self, fs_in, d, pass_hz, stop_hz):
        self.d = d
        width = max((stop_hz - pass_hz) / (fs_in / 2), 0.002)
        n, beta = kaiserord(70, width)
        n = max(n, 3 * d)
        h = firwin(n | 1, (pass_hz + stop_hz) / 2, window=("kaiser", beta), fs=fs_in)
        q = math.ceil((len(h) - 1) / d)
        h = np.concatenate([h, np.zeros(q * d + 1 - len(h))]).astype(np.float32)
        self.h, self.q = h, q
        self.hist = np.zeros(q * d, np.complex64)

    def process(self, x):
        buf = np.concatenate([self.hist, x])
        self.hist = buf[len(buf) - len(self.hist):] if len(self.hist) else buf[:0]
        z = upfirdn(self.h, buf, 1, self.d)
        return z[self.q:self.q + len(x) // self.d].astype(np.complex64)


class Decimator:
    """Decimate fs_in -> fs_out (integer ratio).  Passband +/-pass_frac*fs_out."""

    def __init__(self, fs_in: int, fs_out: int, pass_frac: float = 0.42):
        if fs_in % fs_out:
            raise ValueError("non-integer decimation %d/%d" % (fs_in, fs_out))
        self.ratio = fs_in // fs_out
        self.stages = []
        r = fs_in
        pass_hz = pass_frac * fs_out
        stop_hz = fs_out - pass_hz
        for d in _factor_stages(self.ratio):
            if d == 1:
                continue
            self.stages.append(_Stage(r, d, pass_hz, min(stop_hz + (r / d - fs_out), r / d - pass_hz)))
            r //= d

    def process(self, x):
        for s in self.stages:
            x = s.process(x)
        return x


class Mixer:
    """Frequency shift by -offset (moves a signal at +offset to DC)."""

    def __init__(self):
        self.phase = 0.0
        self._key = None
        self._vec = None

    def process(self, x, offset_hz, fs):
        if offset_hz == 0:
            return x
        n = len(x)
        w = -2 * math.pi * offset_hz / fs
        if self._key != (w, n):
            self._vec = np.exp(1j * w * np.arange(n)).astype(np.complex64)
            self._key = (w, n)
        out = x * (self._vec * np.complex64(np.exp(1j * self.phase)))
        self.phase = (self.phase + w * n) % (2 * math.pi)
        return out

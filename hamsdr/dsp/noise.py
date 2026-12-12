"""Noise blanker, spectral noise reduction, auto-notch and manual notch."""
import numpy as np
from scipy.signal import iirnotch, lfilter, medfilt


class NoiseBlanker:
    def __init__(self):
        self.ref = 0.05
        self.enabled = False
        self.level = 5.0            # threshold multiple of mean magnitude (lower = more aggressive)
        self.width = 6              # samples blanked each side

    def process(self, z):
        m = np.abs(z)
        self.ref = 0.9 * self.ref + 0.1 * float(np.median(m))
        if not self.enabled:
            return z
        mask = m > self.level * 1.5 * max(self.ref, 1e-9)
        if not mask.any():
            return z
        k = np.ones(2 * self.width + 1, np.float32)
        mask = np.convolve(mask.astype(np.float32), k, "same") > 0
        out = z.copy()
        out[mask] = 0
        return out


class SpectralNR:
    """STFT spectral-subtraction noise reduction with tonal auto-notch."""
    N = 480
    HOP = 240

    def __init__(self):
        self.nr = False
        self.anf = False
        self.strength = 0.5             # 0..1
        n = self.N
        self.win = np.sqrt(np.hanning(n + 1)[:n]).astype(np.float32)
        self.inbuf = np.zeros(n - self.HOP, np.float32)
        self.ola = np.zeros(n, np.float32)
        nb = n // 2 + 1
        self.noise = np.full(nb, 1e-6, np.float32)
        self.gprev = np.ones(nb, np.float32)
        self.pavg = np.full(nb, 1e-6, np.float32)
        self.tail = np.zeros(self.HOP, np.float32)

    @property
    def active(self):
        return self.nr or self.anf

    def process(self, x):
        """x: float32 block, length multiple of HOP."""
        n, hop = self.N, self.HOP
        buf = np.concatenate([self.inbuf, x])
        self.inbuf = buf[len(buf) - (n - hop):]
        out = np.empty(len(x), np.float32)
        a = 1.0 + 3.0 * self.strength
        floor = 0.35 - 0.3 * self.strength
        for i in range(len(x) // hop):
            fr = buf[i * hop:i * hop + n] * self.win
            X = np.fft.rfft(fr)
            P = (X.real ** 2 + X.imag ** 2).astype(np.float32)
            G = np.ones_like(P)
            if self.nr:
                nz = self.noise
                nz = np.where(P < nz, 0.8 * nz + 0.2 * P, nz * 1.004)
                self.noise = nz
                G = np.maximum(1 - a * nz / np.maximum(P, 1e-12), floor)
                G = 0.5 * self.gprev + 0.5 * G
                self.gprev = G
            if self.anf:
                self.pavg = 0.97 * self.pavg + 0.03 * P
                med = medfilt(self.pavg, 29)
                tone = self.pavg > 12 * np.maximum(med, 1e-12)
                if tone.any():
                    tone = np.convolve(tone.astype(np.float32), [1, 1, 1], "same") > 0
                    G = np.where(tone, G * 0.03, G)
            y = np.fft.irfft(X * G, n).astype(np.float32) * self.win
            self.ola[:] += y
            out[i * hop:(i + 1) * hop] = self.ola[:hop]
            self.ola[:-hop] = self.ola[hop:]
            self.ola[-hop:] = 0
        return out


class ManualNotch:
    def __init__(self, fs=48000):
        self.fs = fs
        self.enabled = False
        self.freq = 1000.0
        self._set(1000.0)

    def _set(self, f, q=25.0):
        self.b, self.a = iirnotch(f / (self.fs / 2), q)
        self.zi = np.zeros(2)
        self._f = f

    def process(self, x):
        if not self.enabled:
            return x
        if abs(self.freq - self._f) > 0.5:
            self._set(self.freq)
        y, self.zi = lfilter(self.b, self.a, x, zi=self.zi)
        return y.astype(np.float32)

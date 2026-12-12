"""Overlap-save FFT FIR filter with complex taps (asymmetric passbands)."""
import numpy as np
from scipy.signal import firwin


class FFTFilter:
    def __init__(self, block=1024, nfft=4096):
        self.block, self.nfft = block, nfft
        self.hist = np.zeros(nfft - block, np.complex64)
        self.H = np.ones(nfft, np.complex64)
        self.ntaps = 1
        self.set_passband(-3000, 3000, 48000)

    def set_passband(self, lo, hi, fs, atten=75.0):
        """Band-pass lo..hi Hz (may be negative / asymmetric)."""
        bw = max(hi - lo, 50.0)
        trans = max(0.12 * bw, 60.0)
        from scipy.signal import kaiserord
        n, beta = kaiserord(atten, trans / (fs / 2))
        n = int(min(max(n, 63), self.nfft - self.block)) | 1
        lp = firwin(n, bw / 2, window=("kaiser", beta), fs=fs)
        t = (np.arange(n) - (n - 1) / 2) / fs
        h = (lp * np.exp(2j * np.pi * (lo + hi) / 2 * t)).astype(np.complex64)
        self.H = np.fft.fft(h, self.nfft).astype(np.complex64)
        self.ntaps = n

    def process(self, x):
        buf = np.concatenate([self.hist, x])
        self.hist = buf[self.block:]
        y = np.fft.ifft(np.fft.fft(buf) * self.H)
        return y[self.nfft - self.block:].astype(np.complex64)

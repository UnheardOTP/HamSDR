"""Block AGC with fast attack, hang and dB/s decay (1 ms control resolution)."""
import numpy as np

# name: (decay dB/s, hang ms)
PRESETS = {"Fast": (300.0, 30), "Med": (80.0, 250), "Slow": (25.0, 700), "Long": (10.0, 1500)}


class AGC:
    def __init__(self, fs=48000):
        self.fs = fs
        self.seg = fs // 1000
        self.mode = "Med"
        self.target = 0.7           # output peak amplitude (-3 dBFS); set from the GUI
        self.max_gain_db = 100.0
        self.manual_gain_db = 40.0
        self.gain_db = 40.0
        self.hang = 0

    def reset(self):
        self.gain_db = self.manual_gain_db
        self.hang = 0

    def process(self, z):
        n = len(z)
        if self.mode == "Off":
            g = np.float32(10 ** (self.manual_gain_db / 20))
            self.gain_db = self.manual_gain_db
            return z * g
        decay, hang_ms = PRESETS[self.mode]
        seg = self.seg
        nseg = n // seg
        peaks = np.abs(z[:nseg * seg]).reshape(nseg, seg).max(axis=1)
        need = 20 * np.log10(self.target / np.maximum(peaks, 1e-9))
        need = np.minimum(need, self.max_gain_db)
        g = self.gain_db
        gains = np.empty(nseg + 1, np.float32)
        gains[0] = g
        step = decay / 1000.0
        for i in range(nseg):
            d = need[i]
            if d < g:                   # signal louder than target: attack at once
                g = d
                self.hang = hang_ms
            elif self.hang > 0:
                self.hang -= 1
            else:
                g = min(d, g + step)
            gains[i + 1] = g
        self.gain_db = g
        # smooth: linear interpolation between segment boundaries
        xs = np.arange(n) / seg
        gl = np.interp(xs, np.arange(nseg + 1), gains)
        out = z * (10 ** (gl / 20)).astype(np.float32)
        return out

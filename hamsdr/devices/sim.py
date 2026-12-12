"""Simulated receiver: synthesizes a crowded ham band so the whole app can be
exercised without hardware.  Signals sit at fixed absolute frequencies, so
tuning around the 40 m / 20 m / 2 m bands finds them."""
from __future__ import annotations
import threading, time
import numpy as np
from .base import SDRDevice, DeviceInfo

MORSE = {c: v for c, v in zip(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?.,",
    ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. "
    "----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----. -..-. ..--.. .-.-.- --..--".split())}


ENV_RATE = 4000


def keyed(text, wpm, fs=ENV_RATE):
    """Key-down envelope of ``text`` at ENV_RATE samples/s (soft edges)."""
    dit = 1.2 / wpm
    out = []
    for w in text.upper().split(" "):
        for ch in w:
            for s in MORSE.get(ch, ""):
                out += [1] * (1 if s == "." else 3) + [0]
            out += [0, 0]
        out += [0] * 4
    env = np.repeat(np.array(out, np.float32), int(dit * fs))
    # soften key clicks
    k = np.hanning(int(0.005 * fs)); k /= k.sum()
    return np.convolve(env, k, "same")


class SimDevice(SDRDevice):
    backend = "sim"
    label = "Simulator (no hardware)"
    lna_states = 10

    def __init__(self, serial=None):
        super().__init__()
        self.thread = None
        self.run = False
        self.gr, self.lna = 40, 0
        rng = np.random.default_rng(1)
        self.rng = rng
        # (abs freq Hz, kind, level, extra)
        self.sigs = [
            (7.0302e6, "cw", 0.05, "CQ CQ DE W1AW W1AW K "),
            (7.0345e6, "cw", 0.012, "QRZ DE K9XYZ 599 TU 73 "),
            (7.0500e6, "ssb", 0.04, 1),
            (7.0525e6, "ssb", 0.02, -0),
            (7.0745e6, "ft8", 0.03, None),
            (7.1500e6, "ssb", 0.06, 1),
            (7.2000e6, "am", 0.05, None),
            (7.2850e6, "am", 0.15, None),
            (14.0250e6, "cw", 0.05, "TEST DE DL1ABC 5NN "),
            (14.2000e6, "ssb", 0.05, 1),
            (14.0743e6, "ft8", 0.03, None),
            (146.520e6, "fm", 0.1, None),
            (146.5800e6, "fm", 0.04, None),
        ]
        self.cw = {}
        self.tphase = 0
        self.agc = False

    @staticmethod
    def enumerate():
        return [DeviceInfo("sim:0", "Simulator (no hardware)", "sim")]

    def open(self): pass

    def set_gain(self, gr, lna):
        self.gr, self.lna = gr, lna

    def set_agc(self, enabled, setpoint=-60):
        self.agc = enabled

    def lna_count_for(self, f): return 10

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

    def _voice(self, n, t0, fs):
        """Speech-like baseband audio (formant-ish noise bursts + pitch)."""
        t = (t0 + np.arange(n)) / fs
        pitch = 110 + 25 * np.sin(2 * np.pi * 0.7 * t)
        ph = np.cumsum(2 * np.pi * pitch / fs)
        a = sum(np.sin(k * ph) / k for k in range(1, 12))
        syl = 0.5 * (1 + np.sin(2 * np.pi * 3.2 * t)) ** 2
        return (a * syl).astype(np.float32)

    def _loop(self):
        fs = self.fs
        chunk = (fs // 40) // 48 * 48
        t0 = 0
        nxt = time.perf_counter()
        phases = {}
        while self.run:
            fs = self.fs
            n = chunk
            t = np.arange(n, dtype=np.float64)
            gain = 10 ** (-(self.gr - 20) / 20) * 10 ** (self.lna * 1.5 / 20 * -1) * 6
            if self.agc:
                gain = 1.0
            x = (self.rng.standard_normal(n).astype(np.float32) +
                 1j * self.rng.standard_normal(n).astype(np.float32)) * np.float32(0.0008)
            lo, hi = self.center - fs * 0.45, self.center + fs * 0.45
            for i, (f, kind, lvl, extra) in enumerate(self.sigs):
                if not lo < f < hi:
                    continue
                w = 2 * np.pi * (f - self.center) / fs
                ph0 = phases.get(i, 0.0)
                car = np.exp(1j * (ph0 + w * t)).astype(np.complex64)
                phases[i] = (ph0 + w * n) % (2 * np.pi)
                if kind == "cw":
                    env = self.cw.get(i)
                    if env is None or env[1] >= len(env[0]) - 2:
                        wpm = 18 if i % 2 == 0 else 24
                        env = [np.concatenate([keyed(extra, wpm), np.zeros(ENV_RATE // 2, np.float32)]), 0.0]
                        self.cw[i] = env
                    e, p = env
                    pos = p + t * (ENV_RATE / fs)
                    seg = np.interp(pos, np.arange(len(e)), e, right=0.0).astype(np.float32)
                    env[1] = p + n * ENV_RATE / fs
                    x += lvl * seg * car
                elif kind == "am":
                    tt = (t0 + t) / fs
                    m = 0.4 * np.sin(2 * np.pi * 600 * tt) + 0.3 * np.sin(2 * np.pi * 1700 * tt) * (np.sin(2 * np.pi * 2 * tt) > 0)
                    x += lvl * (1 + m).astype(np.float32) * car
                elif kind == "ssb":
                    tt = (t0 + t) / fs
                    syl = (0.5 * (1 + np.sin(2 * np.pi * (2.7 + i * 0.1) * tt))) ** 2
                    pitch = 120 + 20 * np.sin(2 * np.pi * 0.5 * tt)
                    tone = sum(np.sin(2 * np.pi * pitch * k * tt) / k for k in (5, 8, 11, 14, 20))
                    # USB: audio frequencies above the carrier
                    x += (lvl * syl * 0.3 * tone * car).astype(np.complex64)
                elif kind == "ft8":
                    tt = (t0 + t) / fs
                    tone = 1000 + 50 * np.floor((tt * 6.25) % 8)
                    x += (lvl * np.exp(1j * (ph0 + w * t + 2 * np.pi * np.cumsum(tone) / fs))).astype(np.complex64)
                elif kind == "fm":
                    tt = (t0 + t) / fs
                    dev = 3000 * np.sin(2 * np.pi * 1000 * tt) * (np.sin(2 * np.pi * 1.3 * tt) > -0.3)
                    ph = np.cumsum(2 * np.pi * dev / fs)
                    x += (lvl * np.exp(1j * (ph0 + w * t + ph))).astype(np.complex64)
            x *= np.float32(gain)
            np.clip(x.real, -1, 1, out=x.real)
            np.clip(x.imag, -1, 1, out=x.imag)
            t0 += n
            self.sink(x.astype(np.complex64))
            nxt += n / fs
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            elif d < -0.5:
                nxt = time.perf_counter()

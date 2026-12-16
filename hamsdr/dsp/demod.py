"""Receiver back-end: channel filter, AGC, demodulators, audio processing."""
from __future__ import annotations
import numpy as np
from scipy.signal import lfilter, butter
from .agc import AGC
from .fftfilter import FFTFilter
from .noise import NoiseBlanker, SpectralNR, ManualNotch
from .ainr import AINoiseReducer

FS = 48000
BLOCK = 960

MODES = ["LSB", "USB", "CW", "CWR", "AM", "FM", "DSB"]
# default (lo, hi) filter edges relative to carrier, Hz
DEFAULT_FILTERS = {
    "LSB": (-2700, -300), "USB": (300, 2700), "CW": (400, 800), "CWR": (-800, -400),
    "AM": (-4500, 4500), "FM": (-6000, 6000), "DSB": (-3000, 3000),
}
# bandwidth presets offered in the UI (Hz)
FILTER_PRESETS = {
    "LSB": [1800, 2400, 2700, 3000, 3600], "USB": [1800, 2400, 2700, 3000, 3600],
    "CW": [100, 200, 300, 500, 1000], "CWR": [100, 200, 300, 500, 1000],
    "AM": [3000, 6000, 9000, 12000], "FM": [8000, 12000, 16000], "DSB": [2400, 4000, 6000],
}


def default_mode_for(freq_hz: float) -> str:
    """Ham convention: LSB below 10 MHz, USB above (60 m is USB)."""
    if 5.3e6 <= freq_hz <= 5.41e6:
        return "USB"
    if freq_hz >= 30e6:
        return "FM" if freq_hz > 40e6 and not (50.0e6 <= freq_hz < 50.3e6) else "USB"
    return "LSB" if freq_hz < 10e6 else "USB"


class Demodulator:
    def __init__(self):
        self.mode = "USB"
        self.lo, self.hi = DEFAULT_FILTERS["USB"]
        self.filt = FFTFilter(BLOCK, 4096)
        self.agc = AGC(FS)
        self.nb = NoiseBlanker()
        self.nr = SpectralNR()
        self.ai = AINoiseReducer()
        self.notch = ManualNotch(FS)
        self.cw_pitch = 600
        self.squelch_db = -120.0        # dBFS threshold (-120 = open)
        self.squelch_open = True
        self._sq_hang = 0
        self._fm_prev = np.complex64(1)
        self._dc_zi = np.zeros(1)
        self._dcb, self._dca = [1.0, -1.0], [1.0, -0.995]
        self._fm_hp = butter(2, 300 / (FS / 2), "high", output="sos")
        self._fm_lp = butter(4, 3400 / (FS / 2), "low", output="sos")
        self._fm_zi_hp = None
        self._fm_zi_lp = None
        self.fm_filter = True
        self.signal_dbfs = -140.0
        self.envelope = np.zeros(BLOCK // 48, np.float32)   # 1 kHz CW envelope
        self.apply_filter()

    # -- configuration --------------------------------------------------
    def set_mode(self, mode, lo=None, hi=None):
        self.mode = mode
        if lo is None:
            lo, hi = DEFAULT_FILTERS[mode]
            if mode in ("CW", "CWR"):
                c = self.cw_pitch if mode == "CW" else -self.cw_pitch
                half = 250
                lo, hi = c - half, c + half
        self.lo, self.hi = lo, hi
        self.agc.signal_mode = mode
        self.agc.reset()
        self.apply_filter()

    def set_bandwidth(self, bw):
        """Change width keeping the passband center (CW: center on the pitch)."""
        m = self.mode
        if m in ("CW", "CWR"):
            c = self.cw_pitch if m == "CW" else -self.cw_pitch
        else:
            c = (self.lo + self.hi) / 2
            if m in ("AM", "FM", "DSB"):
                c = 0
            elif m == "USB":
                self.lo, self.hi = 300, 300 + bw
                self.apply_filter(); return
            elif m == "LSB":
                self.lo, self.hi = -300 - bw, -300
                self.apply_filter(); return
        self.lo, self.hi = c - bw / 2, c + bw / 2
        self.apply_filter()

    def set_edges(self, lo, hi):
        self.lo, self.hi = float(lo), float(hi)
        self.apply_filter()

    def set_cw_pitch(self, p):
        bw = self.hi - self.lo
        self.cw_pitch = p
        if self.mode in ("CW", "CWR"):
            self.set_bandwidth(bw)

    def apply_filter(self):
        lo, hi = sorted((self.lo, self.hi))
        lo = max(lo, -FS / 2 * 0.9)
        hi = min(hi, FS / 2 * 0.9)
        self.filt.set_passband(lo, hi, FS)

    # -- processing -----------------------------------------------------
    def process(self, z):
        """z: complex64 length BLOCK at 48 kHz centered on the carrier.  Returns audio float32."""
        z = self.nb.process(z)
        z = self.filt.process(z)
        p = float(np.mean(z.real ** 2 + z.imag ** 2)) + 1e-14
        self.signal_dbfs = 10 * np.log10(p)
        self.envelope = np.abs(z).reshape(-1, 48).mean(axis=1)

        if self.squelch_db > -119:
            if self.signal_dbfs > self.squelch_db:
                self.squelch_open, self._sq_hang = True, 5
            elif self._sq_hang > 0:
                self._sq_hang -= 1
            else:
                self.squelch_open = False
        else:
            self.squelch_open = True

        m = self.mode
        if m == "FM":
            a = self._fm(z)
        else:
            z = self.agc.process(z)
            if m in ("USB", "LSB", "CW", "CWR"):
                a = z.real.astype(np.float32)
            elif m == "AM":
                env = np.abs(z)
                a, self._dc_zi = lfilter(self._dcb, self._dca, env, zi=self._dc_zi)
                a = a.astype(np.float32) * 1.5
            else:                           # DSB: coherent-ish, real part
                a = z.real.astype(np.float32)
        a = self.notch.process(a)
        if self.ai.active and m not in ("CW", "CWR"):
            a = self.ai.process(a)
            if self.nr.anf:                  # keep the carrier notch; skip classic NR
                saved, self.nr.nr = self.nr.nr, False
                a = self.nr.process(a)
                self.nr.nr = saved
        elif self.nr.active and m not in ("CW", "CWR") or (self.nr.nr and m in ("CW", "CWR")):
            saved = self.nr.anf
            if m in ("CW", "CWR"):
                self.nr.anf = False
            a = self.nr.process(a)
            self.nr.anf = saved
        if not self.squelch_open:
            a = a * 0
        return np.clip(a, -1.0, 1.0)

    def _fm(self, z):
        prev = np.concatenate([[self._fm_prev], z[:-1]])
        self._fm_prev = z[-1]
        d = np.angle(z * np.conj(prev)).astype(np.float32)
        a = d * (FS / (2 * np.pi * 5000.0)) * 0.5
        if self.fm_filter:
            from scipy.signal import sosfilt, sosfilt_zi
            if self._fm_zi_hp is None:
                self._fm_zi_hp = sosfilt_zi(self._fm_hp) * 0
                self._fm_zi_lp = sosfilt_zi(self._fm_lp) * 0
            a, self._fm_zi_hp = sosfilt(self._fm_hp, a, zi=self._fm_zi_hp)
            a, self._fm_zi_lp = sosfilt(self._fm_lp, a, zi=self._fm_zi_lp)
        return a.astype(np.float32)

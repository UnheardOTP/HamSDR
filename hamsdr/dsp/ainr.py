"""Optional neural-network noise reduction through ONNX Runtime (CPU).

Models run at 16 kHz, so the 48 kHz audio is decimated by 3, enhanced one hop at a time
and interpolated back.  Two pretrained speech enhancers are supported:

  GTCRN  (MIT, Xiaobin Rong)  - tiny and very fast, good general-purpose choice
  DTLN   (MIT, Nils Westhausen) - larger two-stage network, usually cleaner on voice

Without onnxruntime or the model files the object reports itself unavailable and passes
audio through unchanged.
"""
import os
import sys
import time

import numpy as np
from scipy.signal import firwin, lfilter

RATIO = 3                                   # 48 kHz / 16 kHz
FILTER_DELAY = 2 * 47                       # decimate + interpolate FIR group delay (samples @48k)


def _dirs():
    out = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        out.append(os.path.join(base, "models"))
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    out.append(os.path.join(root, "models"))
    out.append(os.path.join(os.path.expanduser("~"), ".hamsdr", "models"))
    return out


def _find(name):
    for d in _dirs():
        f = os.path.join(d, name)
        if os.path.isfile(f):
            return f
    return ""


def _ort():
    try:
        import onnxruntime as ort
        ort.set_default_logger_severity(4)
        return ort
    except Exception:
        return None


def _session(ort, path):
    opts = ort.SessionOptions()
    opts.log_severity_level = 4
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    return ort.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])


class _Gtcrn:
    name = "GTCRN (fast)"
    files = ("gtcrn.onnx",)
    hop = 256                                # samples @16k per model frame
    latency = 1630                           # input->output delay @48k, measured

    N_FFT = 512

    def __init__(self, ort, paths):
        self.s = _session(ort, paths[0])
        self.names = [i.name for i in self.s.get_inputs()]
        self.win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.N_FFT) / self.N_FFT)).astype(np.float32) ** 0.5
        self.reset()

    def reset(self):
        self.cache = [np.zeros(i.shape, np.float32) for i in self.s.get_inputs()[1:]]
        self.fr = np.zeros(self.N_FFT, np.float32)
        self.ola = np.zeros(self.N_FFT - self.hop, np.float32)

    def frame(self, new16):
        hop = self.hop
        self.fr = np.concatenate([self.fr[hop:], new16])
        X = np.fft.rfft(self.fr * self.win)
        mix = np.empty((1, self.N_FFT // 2 + 1, 1, 2), np.float32)
        mix[0, :, 0, 0] = X.real
        mix[0, :, 0, 1] = X.imag
        r = self.s.run(None, dict(zip(self.names, [mix] + self.cache)))
        self.cache = r[1:]
        e = r[0][0, :, 0, :]
        y = np.fft.irfft(e[:, 0] + 1j * e[:, 1], self.N_FFT).astype(np.float32) * self.win
        out = self.ola + y[:hop]
        self.ola = y[hop:].copy()
        return out


class _Dtln:
    name = "DTLN (quality)"
    files = ("dtln_1.onnx", "dtln_2.onnx")
    hop = 128
    latency = 0                              # set by calibration below

    BLOCK = 512

    def __init__(self, ort, paths):
        self.s1, self.s2 = _session(ort, paths[0]), _session(ort, paths[1])
        self.n1 = [i.name for i in self.s1.get_inputs()]
        self.n2 = [i.name for i in self.s2.get_inputs()]
        self.reset()

    def reset(self):
        z = lambda s: np.zeros([d if isinstance(d, int) else 1 for d in s.shape], np.float32)
        self.st1 = z(self.s1.get_inputs()[1])
        self.st2 = z(self.s2.get_inputs()[1])
        self.inb = np.zeros(self.BLOCK, np.float32)
        self.outb = np.zeros(self.BLOCK, np.float32)

    def frame(self, new16):
        hop = self.hop
        self.inb = np.concatenate([self.inb[hop:], new16])
        X = np.fft.rfft(self.inb)
        mag = np.abs(X).astype(np.float32).reshape(1, 1, -1)
        mask, self.st1 = self.s1.run(None, {self.n1[0]: mag, self.n1[1]: self.st1})
        est = np.fft.irfft(mag * mask * np.exp(1j * np.angle(X))).astype(np.float32).reshape(1, 1, -1)
        blk, self.st2 = self.s2.run(None, {self.n2[0]: est, self.n2[1]: self.st2})
        self.outb = np.concatenate([self.outb[hop:], np.zeros(hop, np.float32)]) + blk.reshape(-1)
        return self.outb[:hop].copy()


BACKENDS = [_Gtcrn, _Dtln]
MODEL_NAMES = [b.name for b in BACKENDS]
DEFAULT_MODEL = MODEL_NAMES[0]


def installed():
    """Names of the models whose files are present."""
    return [b.name for b in BACKENDS if all(_find(f) for f in b.files)]


def available():
    """(ok, reason)"""
    if _ort() is None:
        return False, "onnxruntime is not installed (pip install onnxruntime)"
    if not installed():
        return False, "no model files found in the models folder"
    return True, ""


class AINoiseReducer:
    def __init__(self):
        self.enabled = False
        self.strength = 1.0                    # 0 = dry, 1 = fully enhanced
        self.model = DEFAULT_MODEL
        self.auto_level = True                 # make the voice as loud as it was before enhancement
        self.gain = 1.0                        # current makeup gain (linear)
        self.error = ""
        self.ms_per_frame = 0.0
        self.frame_ms = 16.0                   # real-time budget per model frame
        self._be = None
        self._loaded = None
        self.lp = firwin(95, 7200, fs=48000).astype(np.float64)
        self.reset()

    # -- lifecycle ------------------------------------------------------
    def reset(self):
        hop = self._be.hop if self._be else 256
        self.chunk = hop * RATIO
        self._zi_dn = np.zeros(len(self.lp) - 1)
        self._zi_up = np.zeros(len(self.lp) - 1)
        self.inb = np.zeros(0, np.float32)
        self.outb = np.zeros(self.chunk, np.float32)         # primed so output length == input length
        self.dry = np.zeros(self._be.latency if self._be else 0, np.float32)
        if self._be:
            self._be.reset()
        self.ms_per_frame = 0.0
        self._pw = self._pd = 1e-9             # smoothed wet / dry power during speech
        self.gain = 1.0

    def load(self, model=None):
        """Create (or switch to) a model.  Returns True when ready."""
        model = model or self.model
        if self._be is not None and model == self._loaded:
            return True
        ok, why = available()
        if not ok:
            self.error = why
            return False
        cls = next((b for b in BACKENDS if b.name == model), None)
        if cls is None or model not in installed():
            self.error = "model files for %s not found" % model
            return False
        try:
            be = cls(_ort(), [_find(f) for f in cls.files])
        except Exception as e:
            self.error = str(e).splitlines()[0][:160]
            return False
        if not be.latency:
            be.latency = _calibrate(cls, be)
        self._be, self._loaded, self.model, self.error = be, model, model, ""
        self.frame_ms = be.hop / 16.0
        self.reset()
        return True

    @property
    def active(self):
        return self.enabled and self._be is not None

    # -- processing -----------------------------------------------------
    def process(self, x):
        """x: float32 audio at 48 kHz.  Returns the same number of samples."""
        if not self.active:
            return x
        be, chunk = self._be, self.chunk
        n = len(x)
        self.inb = np.concatenate([self.inb, x])
        t0 = time.perf_counter()
        frames = 0
        while len(self.inb) >= chunk:
            blk, self.inb = self.inb[:chunk], self.inb[chunk:]
            lo, self._zi_dn = lfilter(self.lp, 1.0, blk.astype(np.float64), zi=self._zi_dn)
            y16 = be.frame(lo[::RATIO].astype(np.float32))
            z = np.zeros(chunk)
            z[::RATIO] = y16 * RATIO
            up, self._zi_up = lfilter(self.lp, 1.0, z, zi=self._zi_up)
            self.outb = np.concatenate([self.outb, up.astype(np.float32)])
            frames += 1
        if frames:
            ms = (time.perf_counter() - t0) * 1e3 / frames
            self.ms_per_frame = 0.9 * self.ms_per_frame + 0.1 * ms if self.ms_per_frame else ms
        wet, self.outb = self.outb[:n], self.outb[n:]
        if len(wet) < n:
            wet = np.concatenate([wet, np.zeros(n - len(wet), np.float32)])
        a = float(self.strength)
        d = np.concatenate([self.dry, x])
        dry, self.dry = d[:n], d[n:]
        if self.auto_level:
            wet = wet * np.float32(self._makeup(wet, dry))
        if a >= 0.999:
            return wet
        return (1 - a) * dry + a * wet

    MAX_GAIN = 2.0                              # +6 dB

    def _makeup(self, wet, dry):
        """Gain that restores the speech level the enhancer took off.  Only blocks where the
        enhanced signal is clearly above its own noise floor count, so noise is never boosted."""
        pw = float(np.mean(wet * wet)) + 1e-12
        pd = float(np.mean(dry * dry)) + 1e-12
        # Speech passes through the enhancer with most of its energy; pure noise is mostly
        # removed (wet << dry).  That ratio is the speech detector.
        if pw > 0.12 * pd and pw > 1e-7:                      # speech present
            self._pw = 0.9 * self._pw + 0.1 * pw
            self._pd = 0.9 * self._pd + 0.1 * pd
            target = min(max(np.sqrt(self._pd / self._pw), 1.0), self.MAX_GAIN)
            self.gain += 0.1 * (target - self.gain)
        return self.gain


def _calibrate(cls, be):
    """Measure input->output delay (samples @48k) of a backend with a short noise burst."""
    r = AINoiseReducer()
    r._be = be
    be.latency = 0
    r.reset()
    r.enabled, r.strength = True, 1.0
    rng = np.random.default_rng(3)
    t = np.arange(48000 * 3) / 48000
    f0 = 140 + 30 * np.sin(2 * np.pi * 0.7 * t)
    ph = np.cumsum(f0) / 48000 * 2 * np.pi
    x = (sum(np.sin(k * ph) / k for k in range(1, 15)) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t)) ** 2 * 0.3
         + rng.normal(0, 0.02, len(t))).astype(np.float32)
    y = np.concatenate([r.process(x[i:i + 2048]) for i in range(0, len(x), 2048)])
    seg = slice(48000, 48000 + 48000)
    best = max(range(0, 4000), key=lambda d: float(np.dot(y[d + seg.start:d + seg.stop], x[seg])))
    be.reset()
    return int(best)

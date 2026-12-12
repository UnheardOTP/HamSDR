"""Receiver engine: device -> spectrum + channel DSP -> audio.  Qt-free."""
from __future__ import annotations
import datetime as dt
import math
import os
import threading
import time
import wave
from collections import deque
import numpy as np

from .audio import AudioOutput
from .devices import SDRDevice
from .dsp.cw import CWDecoder
from .dsp.decimator import Decimator, Mixer
from .dsp.demod import BLOCK, FS, Demodulator, DEFAULT_FILTERS
from .dsp.spectrum import SpectrumAnalyzer, valid_spans
from . import config


class Receiver:
    def __init__(self, audio: bool = True):
        self.demod = Demodulator()
        self.cw = CWDecoder()
        self.cw_enabled = False
        self.audio = AudioOutput() if audio else None
        self.device: SDRDevice | None = None
        self.fs = 2_304_000
        self.lo = 7.1e6
        self.freq = 7.074e6
        self.lo_shift = 20_000.0           # tuned signal sits this far below LO (avoids DC spike)
        self.volume = 0.6
        self.muted = False
        self.cal_db = -55.0                # dBFS + total gain reduction -> dBm (approximate)
        self.view_span = self.fs
        self.view_center = self.lo
        self.view_follow = True
        self.spec = SpectrumAnalyzer(self.fs)
        self.spec_interval = 1 / 30
        self.spectrum = None               # latest dict for the GUI
        self.spec_seq = 0
        self.errors = deque(maxlen=20)
        self.stats = {"load": 0.0, "drops": 0, "blocks": 0}
        self.overload = False
        self.overload_until = 0.0
        self._q = deque()
        self._cv = threading.Condition()
        self._thread = None
        self._run = False
        self._reconf = True
        self._mute_blocks = 0
        self._mixer = Mixer()
        self._dec = None
        self._wav_audio = None
        self._last_spec = 0.0
        self.recording_audio = ""
        self.rec_dir = config.REC_DIR
        self.tuner_gr = 40
        self.tuner_lna = 0

    # ------------------------------------------------------------------
    # device handling
    # ------------------------------------------------------------------
    def attach(self, dev: SDRDevice):
        self.detach()
        dev.open()
        self.device = dev
        dev.event = self._device_event
        if getattr(dev, "realtime", True):
            dev.set_sample_rate(self.fs)
            self.fs = dev.fs
        else:
            self.fs = dev.fs
            self.lo = dev.center
        dev.set_gain(self.tuner_gr, self.tuner_lna)
        self.view_span = self.fs
        self._reconf = True
        self.retune_lo(self.freq if getattr(dev, "realtime", True) else self.lo, force=True)
        if not getattr(dev, "realtime", True):
            self.freq = self.lo

    def detach(self):
        self.stop()
        if self.device is not None:
            try:
                self.device.close()
            except Exception:
                pass
            self.device = None

    def _device_event(self, kind, val):
        if kind == "overload":
            self.overload = bool(val)
            if val:
                self.overload_until = time.time() + 1.5
        elif kind in ("error", "removed"):
            self.errors.append("%s: %s" % (kind, val))

    def start(self):
        if self.device is None or self._run:
            return
        self._run = True
        self._thread = threading.Thread(target=self._loop, name="dsp", daemon=True)
        self._thread.start()
        if self.audio:
            self.audio.start(self._audio_device)
        self.device.start(self._on_samples)

    _audio_device = None

    def set_audio_device(self, idx):
        self._audio_device = idx
        if self.audio and self._run:
            self.audio.start(idx)

    def stop(self):
        if self.device is not None:
            try:
                self.device.stop()
            except Exception:
                pass
        self._run = False
        with self._cv:
            self._cv.notify_all()
        if self._thread:
            self._thread.join(2)
            self._thread = None
        if self.audio:
            self.audio.stop()
        self.record_audio(False)

    @property
    def running(self):
        return self._run

    def _on_samples(self, iq):
        with self._cv:
            self._q.append(iq)
            if len(self._q) > 400:          # ~ many seconds backlog: drop oldest
                self._q.popleft()
                self.stats["drops"] += 1
            self._cv.notify()

    # ------------------------------------------------------------------
    # tuning
    # ------------------------------------------------------------------
    @property
    def usable_bw(self):
        d = self.device
        return getattr(d, "usable_bw", self.fs * 0.8) if d else self.fs * 0.8

    def tune(self, freq: float):
        """Tune the receive frequency, moving the hardware LO only when needed."""
        freq = max(1e3, float(freq))
        self.freq = freq
        realtime = self.device is None or getattr(self.device, "realtime", True)
        off = freq - self.lo
        limit = 0.5 * self.usable_bw * 0.85
        if realtime and abs(off) > limit:
            self.retune_lo(freq + self.lo_shift)
        elif not realtime and abs(off) > self.fs * 0.45:
            self.freq = self.lo + math.copysign(self.fs * 0.45, off)
        self._follow_view()

    def nco_shift(self):
        """CW: dial shows the carrier, so the channel NCO sits one pitch away from it."""
        m = self.demod.mode
        return -self.demod.cw_pitch if m == "CW" else self.demod.cw_pitch if m == "CWR" else 0.0

    def passband_abs(self):
        """Absolute (low, high) frequency of the audio passband in Hz."""
        c = self.freq + self.nco_shift()
        a, b = sorted((self.demod.lo, self.demod.hi))
        return c + a, c + b

    def retune_lo(self, lo, force=False):
        if not force and abs(lo - self.lo) < 1:
            return
        self.lo = lo
        if self.device is not None:
            self.device.set_center(lo)
            self._mute_blocks = 6
        self._follow_view()

    def _follow_view(self):
        if self.view_span >= self.fs:
            self.view_center = self.lo
        elif self.view_follow:
            if abs(self.freq - self.view_center) > 0.35 * self.view_span or self.freq != self.freq:
                self.view_center = self.freq
        self._clamp_view()

    def _clamp_view(self):
        half = self.usable_bw / 2 * 0.95 - self.view_span / 2
        if self.view_span >= self.fs:
            self.view_center = self.lo
        else:
            lim = max(half, 0)
            self.view_center = min(max(self.view_center, self.lo - lim), self.lo + lim)

    def set_view(self, span=None, center=None, follow=None):
        if span is not None and span != self.view_span:
            self.view_span = int(span)
            self._reconf = True
        if center is not None:
            self.view_center = center
        if follow is not None:
            self.view_follow = follow
        if span is not None and span < self.fs:
            self.view_center = self.freq
        self._clamp_view()

    def spans(self):
        return valid_spans(self.fs)

    def set_sample_rate(self, fs):
        if self.device is None or not getattr(self.device, "realtime", True):
            return
        self.fs = fs
        self.device.set_sample_rate(fs)
        self.view_span = fs
        self._reconf = True
        self._clamp_view()
        self.tune(self.freq)

    def set_gain(self, gr, lna):
        self.tuner_gr, self.tuner_lna = int(gr), int(lna)
        if self.device:
            self.device.set_gain(self.tuner_gr, self.tuner_lna)

    def total_gain_reduction(self):
        d = self.device
        if d is None:
            return 0.0
        try:
            return float(d.total_gr_db())
        except Exception:
            return float(self.tuner_gr)

    def smeter_dbm(self):
        return self.demod.signal_dbfs + self.total_gain_reduction() + self.cal_db

    # ------------------------------------------------------------------
    # recording
    # ------------------------------------------------------------------
    def record_audio(self, on: bool):
        if on and self._wav_audio is None:
            os.makedirs(self.rec_dir, exist_ok=True)
            name = "HamSDR_%s_%dkHz_%s.wav" % (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%SZ"),
                                               round(self.freq / 1e3), self.demod.mode)
            self.recording_audio = os.path.join(self.rec_dir, name)
            w = wave.open(self.recording_audio, "wb")
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS)
            self._wav_audio = w
        elif not on and self._wav_audio is not None:
            self._wav_audio.close()
            self._wav_audio = None

    # ------------------------------------------------------------------
    # DSP thread
    # ------------------------------------------------------------------
    def _rebuild(self):
        self._dec = Decimator(self.fs, FS)
        self._mixer = Mixer()
        span = self.view_span if self.view_span in valid_spans(self.fs) else self.fs
        self.view_span = span
        self.spec.configure(self.fs, span)
        self._reconf = False

    def _loop(self):
        buf = np.zeros(0, np.complex64)
        while self._run:
            with self._cv:
                while not self._q and self._run:
                    self._cv.wait(0.1)
                chunks = list(self._q)
                self._q.clear()
            if not chunks:
                continue
            try:
                if self._reconf:
                    self._rebuild()
                    buf = np.zeros(0, np.complex64)
                buf = np.concatenate([buf] + chunks) if len(buf) else (
                    chunks[0] if len(chunks) == 1 else np.concatenate(chunks))
                need = BLOCK * (self.fs // FS)
                if len(buf) > 12 * need:
                    buf = buf[-3 * need:]
                    self.stats["drops"] += 1
                while len(buf) >= need and not self._reconf:
                    t0 = time.perf_counter()
                    self._process_block(buf[:need])
                    buf = buf[need:]
                    dtm = time.perf_counter() - t0
                    self.stats["load"] = 0.95 * self.stats["load"] + 0.05 * dtm / (BLOCK / FS)
                    self.stats["blocks"] += 1
            except Exception as e:                      # keep the radio alive
                import traceback
                self.errors.append(traceback.format_exc(limit=3))

    def _process_block(self, raw):
        fs = self.fs
        # --- spectrum -----------------------------------------------------
        self.spec.view_offset = self.view_center - self.lo
        self.spec.feed(raw)
        now = time.perf_counter()
        if now - self._last_spec >= self.spec_interval:
            self._last_spec = now
            r = self.spec.compute()
            if r is not None:
                db, step = r
                n = len(db)
                trim = int(n * (0.075 if self.spec.dec is not None else 0.0))
                if self.spec.dec is None:
                    start = self.lo - n * step / 2
                else:
                    start = self.view_center - n * step / 2
                sl = slice(trim, n - trim) if trim else slice(None)
                self.spectrum = {"start": start + (trim * step if trim else 0), "step": step, "db": db[sl],
                                 "lo": self.lo, "seq": self.spec_seq}
                self.spec_seq += 1
        # --- channel ------------------------------------------------------
        offset = self.freq + self.nco_shift() - self.lo
        z = self._dec.process(self._mixer.process(raw, offset, fs))
        audio = self.demod.process(z)
        if self.cw_enabled and self.demod.mode in ("CW", "CWR"):
            self.cw.feed(self.demod.envelope)
        if self._mute_blocks > 0:
            self._mute_blocks -= 1
            audio = audio * 0
        out = audio * np.float32(0 if self.muted else self.volume)
        if self._wav_audio is not None:
            self._wav_audio.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        if self.audio:
            self.audio.push(out.astype(np.float32))
        self.last_audio = out
        if self.overload_until and time.time() > self.overload_until:
            self.overload = False
            self.overload_until = 0.0

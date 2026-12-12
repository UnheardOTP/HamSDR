"""Generic backend through SoapySDR (RTL-SDR, Airspy, HackRF, LimeSDR...).
Requires the SoapySDR python bindings + the driver modules for your radio.
Best-effort: RSP hardware is better served by the native SDRplay backend."""
from __future__ import annotations
import threading
import numpy as np
from .base import SDRDevice, DeviceInfo, DeviceError

try:
    import SoapySDR
    from SoapySDR import SOAPY_SDR_RX, SOAPY_SDR_CF32
    HAVE_SOAPY = True
except Exception:                      # pragma: no cover
    HAVE_SOAPY = False


class SoapyDevice(SDRDevice):
    backend = "soapy"
    lna_states = 1

    def __init__(self, args: str):
        super().__init__()
        self.args = args
        self.label = "Soapy " + args
        self.sdr = None
        self.stream = None
        self.run = False
        self.thread = None
        self.gain = 30.0
        self.gain_range = (0, 50)

    @staticmethod
    def enumerate():
        if not HAVE_SOAPY:
            return []
        out = []
        for d in SoapySDR.Device.enumerate():
            key = ",".join("%s=%s" % (k, d[k]) for k in d.keys() if k != "label")
            out.append(DeviceInfo("soapy:" + key, "Soapy: " + (d["label"] if "label" in d.keys() else key), "soapy"))
        return out

    def open(self):
        if not HAVE_SOAPY:
            raise DeviceError("SoapySDR python bindings not installed")
        self.sdr = SoapySDR.Device(self.args)
        rates = self.sdr.listSampleRates(SOAPY_SDR_RX, 0)
        self.label = "Soapy " + self.sdr.getHardwareKey()
        self.fs = 2_304_000
        if rates:
            ok = [r for r in (2_304_000, 3_072_000) if min(rates) <= r <= max(rates)]
            if ok:
                self.fs = ok[0]
        self.sdr.setSampleRate(SOAPY_SDR_RX, 0, self.fs)

    def set_center(self, hz):
        self.center = hz
        if self.sdr:
            self.sdr.setFrequency(SOAPY_SDR_RX, 0, hz)

    def set_sample_rate(self, fs):
        self.fs = fs
        if self.sdr:
            self.sdr.setSampleRate(SOAPY_SDR_RX, 0, fs)

    def set_gain(self, gr_db, lna_state):
        # reuse the "gain reduction" slider as 'attenuation from max'
        if self.sdr:
            r = self.sdr.getGainRange(SOAPY_SDR_RX, 0)
            self.sdr.setGain(SOAPY_SDR_RX, 0, max(r.minimum(), r.maximum() - (gr_db - 20) * 1.0))

    def set_agc(self, enabled, setpoint=-60):
        if self.sdr and self.sdr.hasGainMode(SOAPY_SDR_RX, 0):
            self.sdr.setGainMode(SOAPY_SDR_RX, 0, bool(enabled))

    def start(self, sink):
        self.sink = sink
        self.stream = self.sdr.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32)
        self.sdr.activateStream(self.stream)
        self.set_center(self.center)
        self.run = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        buf = np.empty(65536, np.complex64)
        while self.run:
            r = self.sdr.readStream(self.stream, [buf], len(buf), timeoutUs=200000)
            if r.ret > 0:
                self.sink(buf[:r.ret].copy())

    def stop(self):
        self.run = False
        if self.thread:
            self.thread.join(1)
            self.thread = None
        if self.sdr and self.stream is not None:
            self.sdr.deactivateStream(self.stream)
            self.sdr.closeStream(self.stream)
            self.stream = None

    def close(self):
        self.stop()
        self.sdr = None

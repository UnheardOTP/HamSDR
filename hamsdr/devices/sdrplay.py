"""SDRplay RSP driver (RSP1A, RSP1B, RSP2, RSPduo, RSPdx...) using the
official sdrplay_api (3.x) through ctypes.

The RSP1A/RSP1B path is complete (gain, LNA state, AGC, bias-T, FM/MW notch,
DAB notch).  Other models stream through tuner A in single-tuner mode with the
common controls; model-specific extras (antenna select etc.) are best-effort.
"""
from __future__ import annotations
import ctypes as C
import os
import threading
import numpy as np
from .base import SDRDevice, DeviceInfo, DeviceError

# ---- ctypes mirror of the sdrplay_api 3.15 headers ------------------------
c_uchar, c_int, c_uint, c_double, c_float, c_ushort = (
    C.c_ubyte, C.c_int, C.c_uint, C.c_double, C.c_float, C.c_ushort)
HANDLE = C.c_void_p


class DeviceT(C.Structure):
    _fields_ = [("SerNo", C.c_char * 64), ("hwVer", c_uchar), ("tuner", c_int),
                ("rspDuoMode", c_int), ("valid", c_uchar),
                ("rspDuoSampleFreq", c_double), ("dev", HANDLE)]


class FsFreqT(C.Structure):
    _fields_ = [("fsHz", c_double), ("syncUpdate", c_uchar), ("reCal", c_uchar)]


class SyncUpdateT(C.Structure):
    _fields_ = [("sampleNum", c_uint), ("period", c_uint)]


class ResetFlagsT(C.Structure):
    _fields_ = [("resetGainUpdate", c_uchar), ("resetRfUpdate", c_uchar),
                ("resetFsUpdate", c_uchar)]


class Rsp1aParamsT(C.Structure):
    _fields_ = [("rfNotchEnable", c_uchar), ("rfDabNotchEnable", c_uchar)]


class DevParamsT(C.Structure):
    # trailing rsp2/duo/dx structs are never touched, so they are omitted
    _fields_ = [("ppm", c_double), ("fsFreq", FsFreqT), ("syncUpdate", SyncUpdateT),
                ("resetFlags", ResetFlagsT), ("mode", c_int),
                ("samplesPerPkt", c_uint), ("rsp1aParams", Rsp1aParamsT)]


class GainValuesT(C.Structure):
    _fields_ = [("curr", c_float), ("max", c_float), ("min", c_float)]


class GainT(C.Structure):
    _fields_ = [("gRdB", c_int), ("LNAstate", c_uchar), ("syncUpdate", c_uchar),
                ("minGr", c_int), ("gainVals", GainValuesT)]


class RfFreqT(C.Structure):
    _fields_ = [("rfHz", c_double), ("syncUpdate", c_uchar)]


class DcOffsetTunerT(C.Structure):
    _fields_ = [("dcCal", c_uchar), ("speedUp", c_uchar), ("trackTime", c_int),
                ("refreshRateTime", c_int)]


class TunerParamsT(C.Structure):
    _fields_ = [("bwType", c_int), ("ifType", c_int), ("loMode", c_int),
                ("gain", GainT), ("rfFreq", RfFreqT), ("dcOffsetTuner", DcOffsetTunerT)]


class DcOffsetT(C.Structure):
    _fields_ = [("DCenable", c_uchar), ("IQenable", c_uchar)]


class DecimationT(C.Structure):
    _fields_ = [("enable", c_uchar), ("decimationFactor", c_uchar), ("wideBandSignal", c_uchar)]


class AgcT(C.Structure):
    _fields_ = [("enable", c_int), ("setPoint_dBfs", c_int), ("attack_ms", c_ushort),
                ("decay_ms", c_ushort), ("decay_delay_ms", c_ushort),
                ("decay_threshold_dB", c_ushort), ("syncUpdate", c_int)]


class ControlParamsT(C.Structure):
    _fields_ = [("dcOffset", DcOffsetT), ("decimation", DecimationT), ("agc", AgcT),
                ("adsbMode", c_int)]


class Rsp1aTunerParamsT(C.Structure):
    _fields_ = [("biasTEnable", c_uchar)]


class RxChannelParamsT(C.Structure):
    # only the leading members are used; later model-specific ones omitted
    _fields_ = [("tunerParams", TunerParamsT), ("ctrlParams", ControlParamsT),
                ("rsp1aTunerParams", Rsp1aTunerParamsT)]


class DeviceParamsT(C.Structure):
    _fields_ = [("devParams", C.POINTER(DevParamsT)),
                ("rxChannelA", C.POINTER(RxChannelParamsT)),
                ("rxChannelB", C.POINTER(RxChannelParamsT))]


class StreamCbParamsT(C.Structure):
    _fields_ = [("firstSampleNum", c_uint), ("grChanged", c_int), ("rfChanged", c_int),
                ("fsChanged", c_int), ("numSamples", c_uint)]


class GainCbParamT(C.Structure):
    _fields_ = [("gRdB", c_uint), ("lnaGRdB", c_uint), ("currGain", c_double)]


class EventParamsT(C.Union):
    _fields_ = [("gainParams", GainCbParamT), ("overload", c_int), ("duoMode", c_int)]


StreamCb = C.CFUNCTYPE(None, C.POINTER(C.c_short), C.POINTER(C.c_short),
                       C.POINTER(StreamCbParamsT), c_uint, c_uint, C.c_void_p)
EventCb = C.CFUNCTYPE(None, c_int, c_int, C.POINTER(EventParamsT), C.c_void_p)


class CallbackFnsT(C.Structure):
    _fields_ = [("StreamACbFn", StreamCb), ("StreamBCbFn", StreamCb), ("EventCbFn", EventCb)]


# ---- constants -------------------------------------------------------------
UPD_FS = 0x00000001
UPD_RSP1A_BIAST = 0x00000010
UPD_RSP1A_RFNOTCH = 0x00000020
UPD_RSP1A_DABNOTCH = 0x00000040
UPD_GR = 0x00008000
UPD_FRF = 0x00020000
UPD_BW = 0x00040000
UPD_IF = 0x00080000
UPD_AGC = 0x01000000
UPD_OVERLOAD_ACK = 0x04000000
EV_GAIN, EV_OVERLOAD, EV_REMOVED, EV_DUO, EV_FAILURE = range(5)
TUNER_A = 1
ID_NAMES = {1: "RSP1", 255: "RSP1A", 2: "RSP2", 3: "RSPduo", 4: "RSPdx", 6: "RSP1B", 7: "RSPdx-R2"}
RSP1A_LIKE = (255, 6)

# bandwidth options allowed by the API (kHz); pick largest that fits the rate
_BW_TABLE = [(8000, 8000), (7000, 7000), (6000, 6000), (5000, 5000), (1536, 1536),
             (600, 600), (300, 300), (200, 200)]


def _load_dll():
    cands = [os.path.join(os.environ.get(v, ""), "SDRplay", "API", "x64", "sdrplay_api.dll")
             for v in ("ProgramFiles", "ProgramW6432")]
    cands.append("sdrplay_api.dll")
    for p in cands:
        try:
            return C.CDLL(p)
        except OSError:
            continue
    raise DeviceError("sdrplay_api.dll not found - install the SDRplay API from sdrplay.com")


class SDRplayDevice(SDRDevice):
    backend = "sdrplay"
    has_bias_t = True
    has_notch = True

    _api = None
    _api_lock = threading.Lock()

    def __init__(self, serial: str | None = None):
        super().__init__()
        self.serial = serial
        self.dev = DeviceT()
        self.params = None
        self.hwid = 0
        self.gr = 40
        self.lna = 0
        self._running = False
        self._cb_refs = None
        self.cur_gain_db = 0.0
        self.lna_gr = None
        self.agc_gr = None                  # IF gain reduction the hardware AGC has settled on (dB)
        self.overloaded = False

    # -- API handle -------------------------------------------------------
    @classmethod
    def api(cls):
        with cls._api_lock:
            if cls._api is None:
                d = _load_dll()
                d.sdrplay_api_GetErrorString.restype = C.c_char_p
                d.sdrplay_api_GetErrorString.argtypes = [c_int]
                d.sdrplay_api_GetDevices.argtypes = [C.POINTER(DeviceT), C.POINTER(c_uint), c_uint]
                d.sdrplay_api_SelectDevice.argtypes = [C.POINTER(DeviceT)]
                d.sdrplay_api_ReleaseDevice.argtypes = [C.POINTER(DeviceT)]
                d.sdrplay_api_GetDeviceParams.argtypes = [HANDLE, C.POINTER(C.POINTER(DeviceParamsT))]
                d.sdrplay_api_Init.argtypes = [HANDLE, C.POINTER(CallbackFnsT), C.c_void_p]
                d.sdrplay_api_Uninit.argtypes = [HANDLE]
                d.sdrplay_api_Update.argtypes = [HANDLE, c_int, c_uint, c_uint]
                err = d.sdrplay_api_Open()
                if err != 0:
                    raise DeviceError("sdrplay_api_Open failed: %s (is the SDRplay API service running?)"
                                      % d.sdrplay_api_GetErrorString(err).decode())
                cls._api = d
            return cls._api

    @classmethod
    def _chk(cls, err, what):
        if err != 0:
            raise DeviceError("%s: %s" % (what, cls.api().sdrplay_api_GetErrorString(err).decode()))

    @staticmethod
    def enumerate() -> list[DeviceInfo]:
        try:
            api = SDRplayDevice.api()
        except DeviceError:
            return []
        out = []
        api.sdrplay_api_LockDeviceApi()
        try:
            arr = (DeviceT * 16)()
            n = c_uint(0)
            if api.sdrplay_api_GetDevices(arr, C.byref(n), 16) == 0:
                for i in range(n.value):
                    d = arr[i]
                    ser = d.SerNo.decode(errors="ignore")
                    name = ID_NAMES.get(d.hwVer, "RSP(%d)" % d.hwVer)
                    out.append(DeviceInfo("sdrplay:" + ser, "SDRplay %s  [%s]" % (name, ser), "sdrplay"))
        finally:
            api.sdrplay_api_UnlockDeviceApi()
        return out

    # -- open/close -------------------------------------------------------
    def open(self):
        api = self.api()
        api.sdrplay_api_LockDeviceApi()
        try:
            arr = (DeviceT * 16)()
            n = c_uint(0)
            self._chk(api.sdrplay_api_GetDevices(arr, C.byref(n), 16), "GetDevices")
            pick = None
            for i in range(n.value):
                if self.serial in (None, "", arr[i].SerNo.decode(errors="ignore")):
                    pick = arr[i]
                    break
            if pick is None:
                raise DeviceError("No SDRplay device found (is it plugged in / in use by another app?)")
            self.dev = pick
            self.hwid = pick.hwVer
            self.label = "SDRplay %s [%s]" % (ID_NAMES.get(self.hwid, self.hwid), pick.SerNo.decode(errors="ignore"))
            self.dev.tuner = TUNER_A
            if self.hwid == 3:                      # RSPduo: single tuner mode
                self.dev.rspDuoMode = 1
            self._chk(api.sdrplay_api_SelectDevice(C.byref(self.dev)), "SelectDevice")
        finally:
            api.sdrplay_api_UnlockDeviceApi()
        pp = C.POINTER(DeviceParamsT)()
        self._chk(api.sdrplay_api_GetDeviceParams(self.dev.dev, C.byref(pp)), "GetDeviceParams")
        self.params = pp.contents
        ch = self.params.rxChannelA.contents
        ch.tunerParams.ifType = 0                   # zero IF
        ch.ctrlParams.dcOffset.DCenable = 1
        ch.ctrlParams.dcOffset.IQenable = 1
        ch.ctrlParams.decimation.enable = 0
        ch.ctrlParams.agc.enable = 0                # we control gain manually by default
        ch.tunerParams.gain.gRdB = self.gr
        ch.tunerParams.gain.LNAstate = self.lna
        self.lna_states = {255: 10, 6: 10, 1: 4, 2: 9, 3: 10, 4: 28, 7: 28}.get(self.hwid, 10)
        self.has_bias_t = self.hwid in (255, 6, 2, 3, 4, 7)
        self.has_notch = True
        self.min_freq = 1e3
        self.max_freq = 2e9
        self._apply_rate(self.fs)

    def _apply_rate(self, fs):
        ch = self.params.rxChannelA.contents
        self.params.devParams.contents.fsFreq.fsHz = float(fs)
        bw = 200
        for b, khz in _BW_TABLE:
            if khz * 1000 <= fs * 0.8 + 1:
                bw = b
                break
        ch.tunerParams.bwType = bw
        self.usable_bw = min(bw * 1000.0, fs * 0.8)
        self.fs = fs

    def start(self, sink):
        self.sink = sink
        api = self.api()

        def stream_cb(xi, xq, prm, n, reset, ctx):
            try:
                if not self._running or n == 0:
                    return
                i = np.ctypeslib.as_array(xi, shape=(n,))
                q = np.ctypeslib.as_array(xq, shape=(n,))
                iq = np.empty(n, np.complex64)
                iq.real = i
                iq.imag = q
                iq *= np.float32(1.0 / 32768.0)
                self.sink(iq)
            except Exception:
                pass

        def stream_b(xi, xq, prm, n, reset, ctx):
            pass

        def event_cb(ev, tuner, params, ctx):
            try:
                if ev == EV_GAIN:
                    g = params.contents.gainParams
                    self.cur_gain_db = g.currGain
                    self.lna_gr = g.lnaGRdB
                    self.agc_gr = int(g.gRdB)
                elif ev == EV_OVERLOAD:
                    over = params.contents.overload == 0
                    self.overloaded = over
                    self.event("overload", over)
                    api.sdrplay_api_Update(self.dev.dev, TUNER_A, UPD_OVERLOAD_ACK, 0)
                elif ev in (EV_REMOVED, EV_FAILURE):
                    self.event("removed", None)
            except Exception:
                pass

        self._cb_refs = (StreamCb(stream_cb), StreamCb(stream_b), EventCb(event_cb))
        cbs = CallbackFnsT(*self._cb_refs)
        self._cbs = cbs
        self._running = True
        self._chk(api.sdrplay_api_Init(self.dev.dev, C.byref(cbs), None), "Init")
        self.set_center(self.center)

    def stop(self):
        if self._running:
            self._running = False
            try:
                self.api().sdrplay_api_Uninit(self.dev.dev)
            except Exception:
                pass

    def close(self):
        self.stop()
        try:
            self.api().sdrplay_api_ReleaseDevice(C.byref(self.dev))
        except Exception:
            pass

    # -- controls ---------------------------------------------------------
    def _update(self, reason):
        if self._running:
            names = {UPD_FS: "sample rate", UPD_RSP1A_BIAST: "bias-T", UPD_RSP1A_RFNOTCH: "MW/FM notch",
                     UPD_RSP1A_DABNOTCH: "DAB notch", UPD_GR: "gain", UPD_FRF: "frequency",
                     UPD_BW: "bandwidth", UPD_IF: "IF", UPD_AGC: "hardware AGC"}
            ch = self.params.rxChannelA.contents
            detail = {UPD_GR: "GR %d, LNA %d" % (ch.tunerParams.gain.gRdB, ch.tunerParams.gain.LNAstate),
                      UPD_FRF: "%.0f Hz" % ch.tunerParams.rfFreq.rfHz,
                      UPD_AGC: "enable %d, setpoint %d" % (ch.ctrlParams.agc.enable, ch.ctrlParams.agc.setPoint_dBfs)
                      }.get(reason, "")
            self._chk(self.api().sdrplay_api_Update(self.dev.dev, TUNER_A, reason, 0),
                      "Update %s%s" % (names.get(reason, hex(reason)), " (%s)" % detail if detail else ""))

    def set_center(self, hz):
        self.center = hz
        if self.params is None:
            return
        self.params.rxChannelA.contents.tunerParams.rfFreq.rfHz = float(hz)
        try:
            self._update(UPD_FRF)
        except DeviceError as e:
            self.event("error", str(e))

    def set_sample_rate(self, fs):
        if self.params is None:
            self.fs = fs
            return
        was = self._running
        if was:
            self.stop()
        self._apply_rate(fs)
        if was:
            self.start(self.sink)

    def lna_count_for(self, f):
        if self.hwid in RSP1A_LIKE or self.hwid == 3:
            return 7 if f < 60e6 else 10 if f < 1000e6 else 9
        if self.hwid == 2:
            return 5 if f < 60e6 else 9
        if self.hwid in (4, 7):
            return 19 if f < 12e6 else 20 if f < 60e6 else 27 if f < 420e6 else 21 if f < 1000e6 else 19
        return self.lna_states

    def set_gain(self, gr_db, lna_state):
        self.gr, self.lna = int(gr_db), int(lna_state)
        if self.params is None:
            return
        g = self.params.rxChannelA.contents.tunerParams.gain
        g.gRdB = self.gr
        g.LNAstate = self.lna
        try:
            self._update(UPD_GR)
        except DeviceError as e:
            self.event("error", str(e))

    def set_agc(self, enabled, setpoint_dbfs=-60):
        if self.params is None:
            return
        a = self.params.rxChannelA.contents.ctrlParams.agc
        a.enable = 2 if enabled else 0      # 50 Hz loop / disabled
        a.setPoint_dBfs = int(setpoint_dbfs)
        try:
            self._update(UPD_AGC)
        except DeviceError as e:
            self.event("error", str(e))

    def set_option(self, name, value):
        if self.params is None:
            return
        ch = self.params.rxChannelA.contents
        try:
            if name == "bias_t":
                ch.rsp1aTunerParams.biasTEnable = 1 if value else 0
                self._update(UPD_RSP1A_BIAST)
            elif name == "rf_notch":            # MW/FM broadcast notch
                self.params.devParams.contents.rsp1aParams.rfNotchEnable = 1 if value else 0
                self._update(UPD_RSP1A_RFNOTCH)
            elif name == "dab_notch":
                self.params.devParams.contents.rsp1aParams.rfDabNotchEnable = 1 if value else 0
                self._update(UPD_RSP1A_DABNOTCH)
            elif name == "ppm":
                self.params.devParams.contents.ppm = float(value)
                self._update(0x2)
        except DeviceError as e:
            self.event("error", str(e))

    def total_gr_db(self):
        return float(self.gr + (self.lna_gr if self.lna_gr is not None else 0))

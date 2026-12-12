"""OmniRig CAT link (Windows).  OmniRig is the COM server that most ham software uses to talk to a
transceiver; HamSDR connects to it as a client so the SDR can follow the radio (panadapter use) and/or
tune the radio from the SDR.

Needs the OmniRig program (https://www.dxatlas.com/OmniRig/) and `pywin32`.  Everything that touches COM is in
`OmniRigClient`; `RigSync` holds the (testable) synchronization logic.
"""
from __future__ import annotations

# OmniRig enumerations (RigParamX / RigStatusX).  Replaced at runtime by the type-library values when available.
_PM = {"PM_UNKNOWN": 0x1, "PM_FREQ": 0x2, "PM_FREQA": 0x4, "PM_FREQB": 0x8, "PM_SPLITON": 0x8000,
       "PM_SPLITOFF": 0x10000,
       "PM_VFOAA": 0x80, "PM_VFOAB": 0x100, "PM_VFOBA": 0x200, "PM_VFOBB": 0x400, "PM_VFOA": 0x800, "PM_VFOB": 0x1000, "PM_RX": 0x200000, "PM_TX": 0x400000,
       "PM_CW_U": 0x800000, "PM_CW_L": 0x1000000, "PM_SSB_U": 0x2000000, "PM_SSB_L": 0x4000000,
       "PM_DIG_U": 0x8000000, "PM_DIG_L": 0x10000000, "PM_AM": 0x20000000, "PM_FM": 0x40000000}
ST_ONLINE = 4

# HamSDR mode <-> OmniRig mode parameter
APP_TO_RIG = {"LSB": "PM_SSB_L", "USB": "PM_SSB_U", "CW": "PM_CW_U", "CWR": "PM_CW_L",
              "AM": "PM_AM", "DSB": "PM_AM", "FM": "PM_FM"}
RIG_TO_APP = {"PM_SSB_L": "LSB", "PM_SSB_U": "USB", "PM_CW_U": "CW", "PM_CW_L": "CWR",
              "PM_DIG_U": "USB", "PM_DIG_L": "LSB", "PM_AM": "AM", "PM_FM": "FM"}


class OmniRigError(Exception):
    pass


def available() -> tuple[bool, str]:
    try:
        import win32com.client  # noqa: F401
    except Exception:
        return False, "pywin32 not installed (pip install pywin32)"
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "OmniRig.OmniRigX"))
    except Exception:
        return False, "OmniRig is not installed"
    return True, ""


class OmniRigClient:
    """Thin wrapper around the OmniRig COM object.  Create and use it from one thread only (the GUI thread)."""

    def __init__(self, rig_no: int = 1):
        try:
            import win32com.client as wc
        except Exception as e:
            raise OmniRigError("pywin32 not installed (pip install pywin32)") from e
        try:
            try:
                self.omni = wc.gencache.EnsureDispatch("OmniRig.OmniRigX")
                self._c = wc.constants
            except Exception:
                self.omni = wc.Dispatch("OmniRig.OmniRigX")
                self._c = None
        except Exception as e:
            raise OmniRigError("Cannot start OmniRig (is it installed?): %s" % e) from e
        self.rig_no = rig_no

    def const(self, name):
        if self._c is not None:
            try:
                return int(getattr(self._c, name))
            except Exception:
                pass
        return _PM[name]

    @property
    def rig(self):
        return self.omni.Rig1 if self.rig_no == 1 else self.omni.Rig2

    def info(self) -> tuple[int, str, str]:
        r = self.rig
        return int(r.Status), str(r.StatusStr), str(r.RigType)

    def read(self):
        """(rx frequency Hz, HamSDR mode or None, transmitting)."""
        r = self.rig
        try:
            f = float(r.GetRxFrequency())
        except Exception:
            f = float(r.Freq)
        m = int(r.Mode)
        mode = next((RIG_TO_APP[k] for k in RIG_TO_APP if self.const(k) == m), None)
        return f, mode, int(r.Tx) == self.const("PM_TX")

    def set_freq(self, f: float):
        """Set the frequency of the VFO the rig is receiving on (many rigs make plain Freq read-only)."""
        r = self.rig
        f = int(round(f))
        if r.IsParamWriteable(self.const("PM_FREQ")):
            r.Freq = f
            return
        vfo = int(r.Vfo)
        rx_b = bool(vfo & (self.const("PM_VFOBA") | self.const("PM_VFOBB") | self.const("PM_VFOB")))
        name, pm = ("FreqB", "PM_FREQB") if rx_b else ("FreqA", "PM_FREQA")
        if not r.IsParamWriteable(self.const(pm)):
            raise OmniRigError("this rig's frequency is read-only in OmniRig")
        setattr(r, name, f)

    def set_mode(self, app_mode: str):
        key = APP_TO_RIG.get(app_mode)
        if key is None:
            return
        c = self.const(key)
        if self.rig.IsParamWriteable(c):
            self.rig.Mode = c

    def show_setup(self):
        self.omni.DialogVisible = True

    def close(self):
        self.omni = None


class RigSync:
    """Keeps HamSDR and the rig in step.

    follow  - rig changes -> HamSDR tunes / changes mode
    control - HamSDR changes (you tune the SDR) -> rig is tuned / mode changed
    If both changed at once the rig wins.  After pushing to the rig, rig readbacks are ignored briefly so a
    slow CAT radio can't drag the SDR back to an intermediate frequency while you are spinning the dial.
    """
    HOLD = 0.6

    def __init__(self, client, follow=True, control=True):
        self.client, self.follow, self.control = client, follow, control
        self.reset()
        self.status = ""

    def reset(self):
        self._last_rig = None
        self._last_app = None
        self._hold_until = 0.0

    def tick(self, app_f, app_m, now, apply_app):
        """apply_app(freq, mode) -> (freq, mode) actually in force afterwards."""
        st, text, rig_type = self.client.info()
        self.status = "%s: %s" % (rig_type, text)
        if st != ST_ONLINE:
            self.reset()
            return
        rf, rm, tx = self.client.read()
        if rf <= 0:
            return
        if self._last_rig is None:                       # first look after (re)connecting
            if self.follow:
                self._last_app = apply_app(rf, rm)
            else:
                self._last_app = (app_f, app_m)
                if self.control:
                    self._push(app_f, app_m, None, now)
            self._last_rig = (rf, rm)
            return
        if self.follow and now >= self._hold_until and (rf, rm) != self._last_rig:
            self._last_app = apply_app(rf, rm)
        elif self.control and (app_f, app_m) != self._last_app:
            self._push(app_f, app_m, self._last_app, now)
            self._last_app = (app_f, app_m)
        elif not self.control:
            self._last_app = (app_f, app_m)
        self._last_rig = (rf, rm)

    def _push(self, f, m, last, now):
        if last is None or f != last[0]:
            self.client.set_freq(f)
        if last is None or m != last[1]:
            self.client.set_mode(m)
        self._hold_until = now + self.HOLD

"""US amateur license classes and their privileges, from the ARRL "US Amateur Radio Bands" chart
(rev. 1/16/2026, FCC Part 97).  Frequencies are in Hz.

Each privilege range lists the kinds of band-plan segment usable in it:
    CW only | CW + RTTY/data (red on the chart) | phone & image (green) | everything (None)
CW is permitted throughout all amateur bands.  Novice and Advanced are legacy classes that are no
longer issued but are still held.  This is a guide - always check the current rules.
"""
from __future__ import annotations
from . import bands

ALL = "All frequencies"
NOVICE, TECH, GENERAL, ADVANCED, EXTRA = "Novice", "Technician", "General", "Advanced", "Amateur Extra"
CLASSES = [ALL, NOVICE, TECH, GENERAL, ADVANCED, EXTRA]

CWO = frozenset({"CW"})
CWD = frozenset({"CW", "Data"})                   # CW / RTTY / data (red)
PHN = frozenset({"Phone", "CW"})                  # phone / image (green)


def _r(lo, hi, kinds=None, note=""):
    """(lo Hz, hi Hz, allowed segment categories or None for any, note); lo/hi in MHz."""
    return (lo * 1e6, hi * 1e6, kinds, note)


def category(kind):
    """Map a band-plan segment kind to a privilege category (None = any)."""
    if kind in (bands.PHONE, bands.FM):
        return "Phone"
    if kind in (bands.DATA, bands.BEACON):
        return "Data"
    if kind == bands.CW:
        return "CW"
    return None


# 60 m: General, Advanced and Extra only - five 2.8 kHz USB channels plus the WRC-15 allocation
_60M = [_r(5.3305, 5.3333, None, "60m channel"), _r(5.3465, 5.3493, None, "60m channel"),
        _r(5.3515, 5.3665, None, "60m (9.15 W ERP)"), _r(5.3715, 5.3743, None, "60m channel"),
        _r(5.4035, 5.4063, None, "60m channel")]

# VHF and up shared by Extra, Advanced, General and Technician (CW only at the bottom of 6 m and 2 m)
_VHF = [_r(50.0, 50.1, CWO, "CW only"), _r(50.1, 54.0), _r(144.0, 144.1, CWO, "CW only"), _r(144.1, 148.0),
        _r(222.0, 225.0), _r(420.0, 450.0), _r(902.0, 928.0), _r(1240.0, 1300.0)]

# 160 m, 30 m, 17 m, 12 m and 10 m are the same for Extra, Advanced and General
_UPPER = [_r(1.8, 2.0), _r(10.1, 10.15, CWD, "CW/data"),
          _r(18.068, 18.110, CWD, "CW/data"), _r(18.110, 18.168, PHN, "Phone"),
          _r(24.89, 24.93, CWD, "CW/data"), _r(24.93, 24.99, PHN, "Phone"),
          _r(28.0, 28.3, CWD, "CW/data"), _r(28.3, 29.7, PHN, "Phone")]

EXTRA_R = [_r(3.5, 3.6, CWD, "CW/data"), _r(3.6, 4.0, PHN, "Phone"),
           _r(7.0, 7.125, CWD, "CW/data"), _r(7.125, 7.3, PHN, "Phone"),
           _r(14.0, 14.15, CWD, "CW/data"), _r(14.15, 14.35, PHN, "Phone"),
           _r(21.0, 21.2, CWD, "CW/data"), _r(21.2, 21.45, PHN, "Phone")] + _60M + _UPPER + _VHF

ADVANCED_R = [_r(3.525, 3.6, CWD, "CW/data"), _r(3.7, 4.0, PHN, "Phone"),
              _r(7.025, 7.125, CWD, "CW/data"), _r(7.125, 7.3, PHN, "Phone"),
              _r(14.025, 14.15, CWD, "CW/data"), _r(14.175, 14.35, PHN, "Phone"),
              _r(21.025, 21.2, CWD, "CW/data"), _r(21.225, 21.45, PHN, "Phone")] + _60M + _UPPER + _VHF

GENERAL_R = [_r(3.525, 3.6, CWD, "CW/data"), _r(3.8, 4.0, PHN, "Phone"),
             _r(7.025, 7.125, CWD, "CW/data"), _r(7.175, 7.3, PHN, "Phone"),
             _r(14.025, 14.15, CWD, "CW/data"), _r(14.225, 14.35, PHN, "Phone"),
             _r(21.025, 21.2, CWD, "CW/data"), _r(21.275, 21.45, PHN, "Phone")] + _60M + _UPPER + _VHF

_NT_HF = [_r(3.525, 3.6, CWO, "CW only"), _r(7.025, 7.125, CWO, "CW only"), _r(21.025, 21.2, CWO, "CW only"),
          _r(28.0, 28.3, CWD, "CW/data"), _r(28.3, 28.5, PHN, "SSB")]

TECHNICIAN_R = _NT_HF + _VHF
NOVICE_R = _NT_HF + [_r(222.0, 225.0), _r(1270.0, 1295.0)]

_RANGES = {NOVICE: NOVICE_R, TECH: TECHNICIAN_R, GENERAL: GENERAL_R, ADVANCED: ADVANCED_R, EXTRA: EXTRA_R}


def privileges(cls: str):
    """List of (lo, hi, kinds, note) ranges, or None for unrestricted."""
    return _RANGES.get(cls)


def _kind_at(freq):
    return bands.segment_for(freq, "US")[1]


def _ok(rng, freq, cat):
    lo, hi, kinds, _ = rng
    return lo <= freq <= hi and (kinds is None or cat is None or cat in kinds)


def allowed(freq: float, cls: str, kind=None) -> bool:
    """Is freq usable by cls?  The US band-plan segment type at freq is taken into account."""
    r = privileges(cls)
    if r is None:
        return True
    cat = category(kind if kind is not None else _kind_at(freq))
    return any(_ok(x, freq, cat) for x in r)


def note_for(freq: float, cls: str) -> str:
    cat = category(_kind_at(freq))
    for x in privileges(cls) or []:
        if _ok(x, freq, cat):
            return x[3]
    return ""


def has_band(b, cls: str) -> bool:
    r = privileges(cls)
    return r is None or any(x[0] < b.hi and x[1] > b.lo for x in r)


def nearest(freq: float, cls: str) -> float:
    """Closest allowed frequency (unchanged if already allowed)."""
    if allowed(freq, cls):
        return freq
    best, bd = freq, 1e18
    for b in bands.US:
        for lo, hi, kind, _ in b.segs:
            for a, c, ok in split(lo, hi, cls, kind):
                if ok:
                    t = a if freq < a else c
                    if abs(t - freq) < bd:
                        best, bd = t, abs(t - freq)
    return best


def split(lo: float, hi: float, cls: str, kind=None):
    """Split a band-plan segment [lo, hi] of the given kind into [(a, b, allowed)] pieces."""
    r = privileges(cls)
    if r is None:
        return [(lo, hi, True)]
    cat = category(kind)
    cuts = {lo, hi}
    for x in r:
        for c in (x[0], x[1]):
            if lo < c < hi:
                cuts.add(c)
    pts = sorted(cuts)
    return [(a, b, any(_ok(x, (a + b) / 2, cat) for x in r)) for a, b in zip(pts, pts[1:])]

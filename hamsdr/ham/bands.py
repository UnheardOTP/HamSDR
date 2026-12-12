"""Amateur band plans (approximate, for orientation only) and well-known frequencies.

Always check the current band plan and your own license privileges before
transmitting - this program is receive-only and the segments here are a guide.
"""
from __future__ import annotations
from dataclasses import dataclass

CW, DATA, PHONE, FM, BEACON, OTHER = "CW", "Data", "Phone", "FM", "Beacon", "Other"
KIND_COLOR = {CW: (60, 120, 255), DATA: (40, 190, 90), PHONE: (255, 150, 40),
              FM: (230, 70, 70), BEACON: (180, 90, 220), OTHER: (130, 130, 130)}


@dataclass
class Band:
    name: str
    lo: float
    hi: float
    start: float            # default tuning frequency
    mode: str               # default mode
    segs: list              # (lo_mhz, hi_mhz, kind, label)


def _b(name, lo, hi, start, mode, segs):
    return Band(name, lo * 1e6, hi * 1e6, start * 1e6, mode,
                [(a * 1e6, b * 1e6, k, l) for a, b, k, l in segs])


US = [
    _b("160m", 1.8, 2.0, 1.9, "LSB", [(1.8, 1.84, CW, "CW"), (1.84, 1.843, DATA, "Dig"), (1.843, 2.0, PHONE, "Phone")]),
    _b("80m", 3.5, 4.0, 3.85, "LSB", [(3.5, 3.57, CW, "CW"), (3.57, 3.6, DATA, "Data"), (3.6, 4.0, PHONE, "Phone")]),
    _b("60m", 5.3305, 5.4063, 5.357, "USB", [(5.33, 5.41, OTHER, "Channels (USB)")]),
    _b("40m", 7.0, 7.3, 7.15, "LSB", [(7.0, 7.07, CW, "CW"), (7.07, 7.125, DATA, "Data"), (7.125, 7.3, PHONE, "Phone")]),
    _b("30m", 10.1, 10.15, 10.12, "CW", [(10.1, 10.13, CW, "CW"), (10.13, 10.15, DATA, "Data")]),
    _b("20m", 14.0, 14.35, 14.2, "USB", [(14.0, 14.07, CW, "CW"), (14.07, 14.15, DATA, "Data"), (14.15, 14.35, PHONE, "Phone")]),
    _b("17m", 18.068, 18.168, 18.13, "USB", [(18.068, 18.1, CW, "CW"), (18.1, 18.11, DATA, "Data"), (18.11, 18.168, PHONE, "Phone")]),
    _b("15m", 21.0, 21.45, 21.3, "USB", [(21.0, 21.07, CW, "CW"), (21.07, 21.15, DATA, "Data"), (21.15, 21.45, PHONE, "Phone")]),
    _b("12m", 24.89, 24.99, 24.95, "USB", [(24.89, 24.92, CW, "CW"), (24.92, 24.93, DATA, "Data"), (24.93, 24.99, PHONE, "Phone")]),
    _b("10m", 28.0, 29.7, 28.4, "USB", [(28.0, 28.07, CW, "CW"), (28.07, 28.2, DATA, "Data"), (28.2, 28.3, BEACON, "Bcn"),
                                         (28.3, 29.0, PHONE, "Phone"), (29.0, 29.2, PHONE, "AM"), (29.2, 29.3, DATA, "Data"),
                                         (29.3, 29.51, OTHER, "Sat"), (29.51, 29.7, FM, "FM")]),
    _b("6m", 50.0, 54.0, 50.125, "USB", [(50.0, 50.1, CW, "CW/Bcn"), (50.1, 50.3, PHONE, "SSB/CW"), (50.3, 50.6, DATA, "Digital"),
                                          (50.6, 54.0, FM, "Mixed / FM")]),
    _b("2m", 144.0, 148.0, 146.52, "FM", [(144.0, 144.2, CW, "Weak sig"), (144.2, 144.3, PHONE, "SSB"), (144.3, 144.5, BEACON, "Dig/Bcn"),
                                           (144.5, 145.8, FM, "FM / rptr"), (145.8, 146.0, OTHER, "Sat"), (146.0, 148.0, FM, "FM / rptr")]),
    _b("1.25m", 222.0, 225.0, 223.5, "FM", [(222.0, 225.0, OTHER, "Mixed / FM")]),
    _b("70cm", 420.0, 450.0, 446.0, "FM", [(420.0, 432.0, OTHER, "Misc"), (432.0, 432.1, CW, "CW"), (432.1, 433.0, PHONE, "SSB/Dig"),
                                            (433.0, 440.0, OTHER, "Misc"), (440.0, 450.0, FM, "FM / rptr")]),
    _b("33cm", 902.0, 928.0, 927.5, "FM", [(902.0, 928.0, OTHER, "Mixed / FM")]),
    _b("23cm", 1240.0, 1300.0, 1294.5, "FM", [(1240.0, 1300.0, OTHER, "Mixed / FM")]),
]

R1 = [
    _b("160m", 1.81, 2.0, 1.9, "LSB", [(1.81, 1.838, CW, "CW"), (1.838, 1.843, DATA, "Dig"), (1.843, 2.0, PHONE, "Phone")]),
    _b("80m", 3.5, 3.8, 3.7, "LSB", [(3.5, 3.57, CW, "CW"), (3.57, 3.6, DATA, "Dig"), (3.6, 3.8, PHONE, "Phone")]),
    _b("60m", 5.3515, 5.3665, 5.357, "USB", [(5.3515, 5.3665, OTHER, "60m")]),
    _b("40m", 7.0, 7.2, 7.1, "LSB", [(7.0, 7.04, CW, "CW"), (7.04, 7.06, DATA, "Dig"), (7.06, 7.2, PHONE, "Phone")]),
    _b("30m", 10.1, 10.15, 10.12, "CW", [(10.1, 10.14, CW, "CW"), (10.14, 10.15, DATA, "Dig")]),
    _b("20m", 14.0, 14.35, 14.2, "USB", [(14.0, 14.07, CW, "CW"), (14.07, 14.099, DATA, "Dig"), (14.099, 14.101, BEACON, "Bcn"),
                                          (14.101, 14.35, PHONE, "Phone")]),
    _b("17m", 18.068, 18.168, 18.13, "USB", [(18.068, 18.095, CW, "CW"), (18.095, 18.109, DATA, "Dig"), (18.111, 18.168, PHONE, "Phone")]),
    _b("15m", 21.0, 21.45, 21.3, "USB", [(21.0, 21.07, CW, "CW"), (21.07, 21.15, DATA, "Dig"), (21.15, 21.45, PHONE, "Phone")]),
    _b("12m", 24.89, 24.99, 24.95, "USB", [(24.89, 24.915, CW, "CW"), (24.915, 24.931, DATA, "Dig"), (24.931, 24.99, PHONE, "Phone")]),
    _b("10m", 28.0, 29.7, 28.4, "USB", [(28.0, 28.07, CW, "CW"), (28.07, 28.19, DATA, "Dig"), (28.19, 28.225, BEACON, "Bcn"),
                                         (28.225, 29.2, PHONE, "Phone"), (29.2, 29.3, DATA, "Dig"), (29.3, 29.51, OTHER, "Sat"),
                                         (29.51, 29.7, FM, "FM")]),
    _b("6m", 50.0, 52.0, 50.15, "USB", [(50.0, 50.1, CW, "CW/Bcn"), (50.1, 50.3, PHONE, "SSB/CW"), (50.3, 50.5, DATA, "Dig"),
                                         (50.5, 52.0, FM, "Mixed / FM")]),
    _b("2m", 144.0, 146.0, 145.5, "FM", [(144.0, 144.15, CW, "CW"), (144.15, 144.4, PHONE, "SSB"), (144.4, 144.5, BEACON, "Bcn"),
                                          (144.5, 144.8, DATA, "Dig"), (144.8, 146.0, FM, "FM / rptr")]),
    _b("70cm", 430.0, 440.0, 433.5, "FM", [(430.0, 432.0, FM, "FM / rptr"), (432.0, 432.1, CW, "CW"), (432.1, 433.0, PHONE, "SSB/Dig"),
                                            (433.0, 440.0, FM, "FM")]),
]

PLANS = {"US": US, "IARU R1": R1}

# (freq Hz, label, mode) - well known spots, same worldwide
SPOTS = [
    (1.840e6, "FT8", "USB"), (3.573e6, "FT8", "USB"), (5.357e6, "FT8", "USB"), (7.074e6, "FT8", "USB"),
    (10.136e6, "FT8", "USB"), (14.074e6, "FT8", "USB"), (18.100e6, "FT8", "USB"), (21.074e6, "FT8", "USB"),
    (24.915e6, "FT8", "USB"), (28.074e6, "FT8", "USB"), (50.313e6, "FT8", "USB"),
    (3.575e6, "FT4", "USB"), (7.0475e6, "FT4", "USB"), (10.140e6, "FT4", "USB"), (14.080e6, "FT4", "USB"),
    (18.104e6, "FT4", "USB"), (21.140e6, "FT4", "USB"), (24.919e6, "FT4", "USB"), (28.180e6, "FT4", "USB"),
    (1.8366e6, "WSPR", "USB"), (3.5686e6, "WSPR", "USB"), (5.2872e6, "WSPR", "USB"), (7.0386e6, "WSPR", "USB"),
    (10.1387e6, "WSPR", "USB"), (14.0956e6, "WSPR", "USB"), (18.1046e6, "WSPR", "USB"),
    (21.0946e6, "WSPR", "USB"), (24.9246e6, "WSPR", "USB"), (28.1246e6, "WSPR", "USB"), (50.293e6, "WSPR", "USB"),
    (3.560e6, "QRP CW", "CW"), (7.030e6, "QRP CW", "CW"), (10.116e6, "QRP CW", "CW"), (14.060e6, "QRP CW", "CW"),
    (21.060e6, "QRP CW", "CW"), (28.060e6, "QRP CW", "CW"),
    (2.5e6, "WWV", "AM"), (5.0e6, "WWV", "AM"), (10.0e6, "WWV", "AM"), (15.0e6, "WWV", "AM"), (20.0e6, "WWV", "AM"),
    (3.330e6, "CHU", "AM"), (7.850e6, "CHU", "AM"), (14.670e6, "CHU", "AM"),
    (29.6e6, "FM calling", "FM"), (52.525e6, "6m FM", "FM"), (146.52e6, "2m FM", "FM"), (446.0e6, "70cm FM", "FM"),
]


def band_for(freq: float, plan: str = "US") -> Band | None:
    for b in PLANS.get(plan, US):
        if b.lo - 1 <= freq <= b.hi + 1:
            return b
    return None


def segment_for(freq: float, plan: str = "US"):
    b = band_for(freq, plan)
    if b:
        for lo, hi, kind, label in b.segs:
            if lo <= freq <= hi:
                return b, kind, label
        return b, None, ""
    return None, None, ""


def smeter_text(dbm: float, freq: float) -> tuple[float, str]:
    """Return (S-units 0..9+, text) using IARU S9 = -73 dBm (<30 MHz) / -93 dBm (>=30 MHz)."""
    s9 = -73.0 if freq < 30e6 else -93.0
    if dbm >= s9:
        return 9.0 + (dbm - s9) / 10.0, "S9+%d dB" % round(dbm - s9) if dbm - s9 >= 1 else "S9"
    s = max(0.0, 9 + (dbm - s9) / 6.0)
    return s, "S%.0f" % s if s >= 1 else "S0"

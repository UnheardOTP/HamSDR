"""DX cluster spots from the public HamQTH feed (no login, read-only).  Qt-free."""
import re
import urllib.request

URL = "https://www.hamqth.com/dxc_csv.php?limit=%d"
UA = "HamSDR-spotter"

_MODES = (("FT8", "FT8"), ("FT4", "FT4"), ("RTTY", "RTTY"), ("PSK", "PSK"), ("JT65", "JT65"), ("CW", "CW"),
          ("SSB", "SSB"), ("USB", "SSB"), ("LSB", "SSB"), ("AM", "AM"), ("FM", "FM"))


def guess_mode(comment: str) -> str:
    c = comment.upper()
    for key, mode in _MODES:
        if re.search(r"(?<![A-Z0-9])%s(?![A-Z0-9])" % key, c):
            return mode
    return ""


def parse(text: str):
    """Returns a list of dicts, newest first, from the ^-separated feed."""
    out = []
    for line in text.splitlines():
        p = line.split("^")
        if len(p) < 10:
            continue
        try:
            khz = float(p[1])
        except ValueError:
            continue
        stamp = p[4].split()
        out.append({"spotter": p[0], "freq": khz * 1000.0, "dx": p[2], "comment": p[3],
                    "time": stamp[0] if stamp else "", "date": stamp[1] if len(stamp) > 1 else "",
                    "continent": p[7], "band": p[8], "country": p[9], "mode": guess_mode(p[3])})
    return out


def fetch(limit: int = 100, timeout: float = 12.0):
    req = urllib.request.Request(URL % limit, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse(r.read().decode("utf-8", "replace"))

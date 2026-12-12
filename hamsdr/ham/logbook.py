"""Simple ADIF logbook."""
from __future__ import annotations
import datetime as dt, os, re
from .. import config
from .bands import band_for

ADIF_MODE = {"USB": ("SSB", "USB"), "LSB": ("SSB", "LSB"), "CW": ("CW", ""), "CWR": ("CW", ""),
             "AM": ("AM", ""), "FM": ("FM", ""), "DSB": ("AM", "")}


def _f(tag, val):
    val = str(val)
    return "<%s:%d>%s" % (tag, len(val.encode("utf-8")), val) if val else ""


class Logbook:
    def __init__(self, path=config.LOG_PATH):
        self.path = path
        self.entries = []
        self.load()

    def load(self):
        self.entries = []
        if not os.path.exists(self.path):
            return
        text = open(self.path, "r", encoding="utf-8", errors="ignore").read()
        parts = re.split(r"<eoh>", text, maxsplit=1, flags=re.I)
        body = parts[-1]
        for rec in re.split(r"<eor>", body, flags=re.I):
            e = {}
            i = 0
            while True:
                i = rec.find("<", i)
                if i < 0:
                    break
                j = rec.find(">", i)
                if j < 0:
                    break
                parts = rec[i + 1:j].split(":")
                if len(parts) >= 2 and parts[1].isdigit():
                    n = int(parts[1])
                    e[parts[0].lower()] = rec[j + 1:j + 1 + n]
                    i = j + 1 + n
                else:
                    i = j + 1
            if e.get("call"):
                self.entries.append(e)

    def add(self, call, freq_hz, mode, rst_s="59", rst_r="59", name="", qth="", comment="", station=None, when=None):
        when = when or dt.datetime.now(dt.timezone.utc)
        am, sub = ADIF_MODE.get(mode, (mode, ""))
        b = band_for(freq_hz)
        e = {"call": call.upper().strip(), "qso_date": when.strftime("%Y%m%d"), "time_on": when.strftime("%H%M%S"),
             "freq": "%.6f" % (freq_hz / 1e6), "mode": am, "submode": sub, "band": b.name if b else "",
             "rst_sent": rst_s, "rst_rcvd": rst_r, "name": name, "qth": qth, "comment": comment}
        if station:
            e["station_callsign"] = station.get("call", "")
            e["my_gridsquare"] = station.get("grid", "")
        self.entries.append(e)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        new = not os.path.exists(self.path)
        with open(self.path, "a", encoding="utf-8") as f:
            if new:
                f.write("HamSDR ADIF log\n" + _f("adif_ver", "3.1.4") + _f("programid", "HamSDR") + "<EOH>\n")
            f.write("".join(_f(k, v) for k, v in e.items()) + "<EOR>\n")
        return e

    def export(self, path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("HamSDR ADIF export\n" + _f("adif_ver", "3.1.4") + _f("programid", "HamSDR") + "<EOH>\n")
            for e in self.entries:
                f.write("".join(_f(k, v) for k, v in e.items()) + "<EOR>\n")

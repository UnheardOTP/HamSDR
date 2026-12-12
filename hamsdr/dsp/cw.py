"""Adaptive Morse (CW) decoder working on a 1 kHz envelope stream."""
from __future__ import annotations
from collections import deque

CODE = {".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E", "..-.": "F", "--.": "G",
        "....": "H", "..": "I", ".---": "J", "-.-": "K", ".-..": "L", "--": "M", "-.": "N",
        "---": "O", ".--.": "P", "--.-": "Q", ".-.": "R", "...": "S", "-": "T", "..-": "U",
        "...-": "V", ".--": "W", "-..-": "X", "-.--": "Y", "--..": "Z", "-----": "0",
        ".----": "1", "..---": "2", "...--": "3", "....-": "4", ".....": "5", "-....": "6",
        "--...": "7", "---..": "8", "----.": "9", ".-.-.-": ".", "--..--": ",", "..--..": "?",
        "-..-.": "/", "-...-": "=", ".-.-.": "+", "-....-": "-", ".--.-.": "@",
        "...-.-": "<SK>", "-.-.-": "<KA>", "...-.": "<SN>", "........": "<ERR>"}


class CWDecoder:
    def __init__(self):
        self.on = False
        self.run = 0            # ms in current state
        self.dit = 80.0         # ms
        self.peak = 1e-4
        self.floor = 1e-5
        self.sym = ""
        self.pending_space = False
        self.out = deque()      # decoded characters (thread-safe hand-off to the GUI)
        self.last = ""

    @property
    def wpm(self):
        return 1200.0 / max(self.dit, 10)

    def _emit_char(self):
        if self.sym:
            self._put(CODE.get(self.sym, "?"))
            self.sym = ""

    def _put(self, s):
        self.out.append(s)
        self.last = s[-1]

    def feed(self, env):
        """env: iterable of per-millisecond envelope values."""
        for v in env:
            v = float(v)
            if v > self.peak:
                self.peak = v
            else:
                self.peak = max(self.peak * 0.9998, self.floor * 3)
            if v < self.floor:
                self.floor = v
            else:
                self.floor = min(self.floor * 1.0003 + 1e-9, self.peak * 0.5)
            hi = self.floor + 0.5 * (self.peak - self.floor)
            lo = self.floor + 0.3 * (self.peak - self.floor)
            state = self.on
            if not self.on and v > hi:
                state = True
            elif self.on and v < lo:
                state = False
            if state == self.on:
                self.run += 1
                if not self.on:
                    if self.sym and self.run >= 2.2 * self.dit:
                        self._emit_char()
                        self.pending_space = True
                    if self.pending_space and self.run >= 5.5 * self.dit and self.last not in ("", " "):
                        self._put(" ")
                        self.pending_space = False
                continue
            # transition
            d = self.run
            if self.on:                         # tone just ended -> classify mark
                if d >= 12:
                    if d < 2.0 * self.dit:
                        self.sym += "."
                        self.dit = 0.8 * self.dit + 0.2 * d
                    else:
                        self.sym += "-"
                        self.dit = 0.8 * self.dit + 0.2 * d / 3
                    self.dit = min(max(self.dit, 25), 240)
                    if len(self.sym) > 9:
                        self.sym = ""
            self.on = state
            self.run = 1

    def take_text(self):
        out = []
        while self.out:
            out.append(self.out.popleft())
        return "".join(out)

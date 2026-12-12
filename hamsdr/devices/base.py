"""Common SDR device interface.

A device delivers complex64 IQ blocks (full scale = +/-1.0) to ``sink(iq)``
from its own thread.  All sample rates are multiples of 48 kHz so the
receiver can decimate to a 48 kHz channel rate with integer factors.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable, Optional

# Sample rates offered by every device (48 kHz * N).
STANDARD_RATES = [2_304_000, 3_072_000, 4_608_000, 6_144_000, 9_216_000]


class DeviceError(RuntimeError):
    pass


@dataclass
class DeviceInfo:
    key: str                    # unique id used to re-open (backend:serial)
    label: str                  # shown in the UI
    backend: str
    caps: dict = field(default_factory=dict)


class SDRDevice:
    """Abstract base."""
    backend = "base"
    label = "device"
    min_freq = 1e3
    max_freq = 2e9
    lna_states = 1              # number of LNA/attenuator states (0..n-1)
    gain_range = (20, 59)       # IF gain-reduction range in dB (SDRplay style)
    has_bias_t = False
    has_notch = False
    realtime = True             # False for file playback (seeks etc.)

    def __init__(self):
        self.sink: Optional[Callable] = None
        self.event: Callable[[str, object], None] = lambda kind, val: None
        self.center = 7.1e6
        self.fs = 2_304_000
        self.usable_bw = 0.8 * self.fs

    # -- lifecycle -------------------------------------------------------
    @staticmethod
    def enumerate() -> list[DeviceInfo]:
        return []

    def open(self): ...
    def start(self, sink): self.sink = sink
    def stop(self): ...
    def close(self): ...

    # -- controls (all optional) ------------------------------------------
    def set_center(self, hz: float): self.center = hz
    def set_sample_rate(self, fs: int): self.fs = fs
    def set_gain(self, gr_db: int, lna_state: int): ...
    def set_agc(self, enabled: bool, setpoint_dbfs: int = -60): ...
    def set_option(self, name: str, value): ...
    def lna_count_for(self, freq_hz: float) -> int: return self.lna_states
    usable_bw = 0.0             # usable analog bandwidth in Hz (0 = 80 % of fs)

    def total_gr_db(self) -> float:
        """Total front-end gain reduction in dB (used to refer dBFS to the antenna)."""
        return 0.0

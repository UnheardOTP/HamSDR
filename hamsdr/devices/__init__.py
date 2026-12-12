from .base import SDRDevice, DeviceInfo, DeviceError, STANDARD_RATES
from .sim import SimDevice
from .sdrplay import SDRplayDevice
from .soapy import SoapyDevice
from .wavfile import WavIQDevice


def list_devices() -> list[DeviceInfo]:
    out = []
    for cls in (SDRplayDevice, SoapyDevice):
        try:
            out += cls.enumerate()
        except Exception:
            pass
    out += SimDevice.enumerate()
    return out


def make_device(key: str) -> SDRDevice:
    backend, _, ident = key.partition(":")
    if backend == "sdrplay":
        return SDRplayDevice(ident or None)
    if backend == "soapy":
        return SoapyDevice(ident)
    if backend == "file":
        return WavIQDevice(ident)
    return SimDevice()

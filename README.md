# HamSDR

A receive-only SDR console for amateur radio, built for the SDRplay RSP1A (and other RSP models),
organized around ham operating rather than general scanning.

## Run

```powershell
pip install -r requirements.txt
python run_hamsdr.py            # pick your RSP in the Device panel, press Start
python run_hamsdr.py --sim      # no hardware: simulated 40 m / 20 m / 2 m band
```

Requires the SDRplay API 3.x (installs `sdrplay_api.dll`; the "SDRplay API Service" must be running).
Close SDRuno and other SDR apps first - only one program can own the RSP.

## Ham-focused features

- **Band buttons 160 m - 70 cm** with a per-band memory (last frequency + mode), US and IARU Region 1 band plans.
- **AI noise reduction** ("AI noise reduction" group next to the noise blanker): small neural speech enhancers run through ONNX Runtime on the CPU. Pick the model in the group: [GTCRN](https://github.com/Xiaobin-Rong/gtcrn) (MIT, `models/gtcrn.onnx`, tiny and very fast) or [DTLN](https://github.com/breizhn/DTLN) (MIT, `models/dtln_1.onnx` + `dtln_2.onnx`, larger and often cleaner on voice). Voice modes only (not CW), about 35 ms of delay. Needs `pip install onnxruntime`. Extra ONNX models in the same style can be added as backends in `hamsdr/dsp/ainr.py`.
- **OmniRig rig control** (Rig control dock): connect to a transceiver through OmniRig so HamSDR follows the radio's frequency and mode (panadapter use) and/or tunes the radio when you tune in HamSDR. Needs OmniRig installed and `pip install pywin32`.
- **US license class** (Novice, Technician, General, Advanced, Amateur Extra - from the ARRL band chart): band buttons show only your bands, the band strip grays out sub-bands you can't use, and the status line says whether the current frequency is yours. Optional **Lock tuning** refuses to tune outside your privileges. Privileges are in `hamsdr/ham/licenses.py` - check them against current FCC Part 97.
- **Band-plan strip** (CW / Data / Phone / FM / Beacon / Sat) under the spectrum, plus dotted markers for FT8, FT4,
  WSPR, QRP-CW calling, WWV/CHU and FM calling frequencies. Click a marker to jump there.
- **Smart mode selection** when you jump to a frequency: CW segment -> CW, phone -> LSB/USB by convention, FM segment -> FM.
- **CW done properly**: dial shows the carrier frequency, selectable pitch, 100 Hz-1 kHz filters, and a built-in
  **adaptive CW decoder** with WPM readout.
- Modes: LSB, USB, CW, CWR, AM, FM (narrow), DSB. Adjustable passband (drag the edges on the spectrum or type them).
- **Noise blanker, spectral noise reduction, auto-notch for carriers, manual notch**, AGC (fast/med/slow/long/off).
- **Panadapter with real zoom**: spans from the full sample rate down to 48 kHz are true narrowband FFTs, not
  magnified pixels. Click to tune, wheel to step, Ctrl+wheel to zoom, drag to pan, drag the passband box to retune.
- **Digit-by-digit frequency readout**, VFO A/B, memories, go-to box (`7.074`, `14074k`, `146.52`).
- **S-meter** in S-units / dBm (S9 = -73 dBm below 30 MHz, -93 dBm above) with calibration offset.
- **ADIF logbook** (call, RST, name, QTH, comment; frequency/mode/band/time filled in automatically) with ADIF export.
- **Audio recording** to WAV (choose the save folder in the Receiver panel); IQ WAV files can be played back as a device.
- UTC + local clock, overload warning, DSP-load indicator.

## Devices

| Backend | Status |
|---|---|
| SDRplay RSP1A / RSP1B | Full: gain reduction, LNA state, hardware AGC, bias-T, MW/FM and DAB notches |
| SDRplay RSP2 / RSPduo / RSPdx | Streams via tuner A with the common controls; model-specific extras (antenna select, HDR) not yet exposed |
| Any SoapySDR radio (RTL-SDR, Airspy, HackRF...) | Optional: install the SoapySDR Python bindings and the radio's module |
| IQ WAV file | Playback of recordings |
| Simulator | Built in, for trying the UI without hardware |

Sample rates are multiples of 48 kHz (2.304 - 9.216 MS/s) so the channel decimates to exactly 48 kHz.
Defaults to 2.304 MS/s (1.536 MHz analogue bandwidth on the RSP).

## Notes

- **Verification status**: the DSP, GUI, decoder, recording and playback were tested end-to-end against the built-in
  simulator, and the SDRplay driver loads the API and talks to the service. It has **not** yet been run against a
  physical RSP (none was attached during development) - expect to shake out small issues on first real use.
- S-meter absolute levels are approximate until calibrated with a signal generator (Device panel -> S-meter calibration).
- Band-plan segments are approximate and for orientation only; check the current plan and your license privileges.
- LNA state / IF gain reduction: raise the gain reduction when the red OVERLOAD warning appears.

## Layout

```
hamsdr/devices/   SDRplay (ctypes), SoapySDR, IQ-file and simulator back-ends
hamsdr/dsp/       decimator, FFT filter, AGC, noise blanker/NR/notch, demodulators, spectrum, CW decoder
hamsdr/ham/       band plans & well-known frequencies, ADIF logbook
hamsdr/receiver.py  engine thread: device -> spectrum + channel DSP -> audio
hamsdr/gui/       PySide6 + pyqtgraph interface
```

Settings, memories and the log live in `%USERPROFILE%\.hamsdr\`.

## Ideas for next

Synchronous AM detector, split/RX2, rotator/CAT (Hamlib) frequency sync, WSJT-X/virtual-audio-cable hand-off for FT8,
RSPdx/RSPduo extras, grayline/solar-data panel, callsign lookup.

## Standalone executable

`.\build_exe.ps1` builds `dist\HamSDR\HamSDR.exe` with PyInstaller (add `-OneFile` for a single exe). The SDRplay API and OmniRig are *not* bundled: the target PC still needs the SDRplay API installed (and OmniRig for rig control).

## Installer

`.\build_installer.ps1` rebuilds the app and packages it as `dist\installer\HamSDR-1.0.0-setup.exe` (set the version with `-Version 1.1.0`). It needs Inno Setup 6.3 or later: `winget install --id JRSoftware.InnoSetup -e`. Uninstalling keeps your settings and log in `%USERPROFILE%\.hamsdr\`.

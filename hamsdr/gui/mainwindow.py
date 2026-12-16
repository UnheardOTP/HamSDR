"""HamSDR main window."""
from __future__ import annotations
import base64
import datetime as dt
import math
import os
import threading
import time
from PySide6.QtCore import Qt, QSize, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QImage, QKeySequence, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
                               QComboBox, QSlider, QCheckBox, QDockWidget, QGroupBox, QSpinBox,
                               QDoubleSpinBox, QPlainTextEdit, QLineEdit, QListWidget, QFileDialog,
                               QMessageBox, QInputDialog, QTableWidget, QTableWidgetItem, QButtonGroup, QStatusBar,
                               QHeaderView, QFormLayout, QDialog, QDialogButtonBox)

from .. import config
from ..audio import list_output_devices
from ..devices import list_devices, make_device, STANDARD_RATES
from ..dsp import ainr
from ..dsp.demod import MODES, FILTER_PRESETS, default_mode_for
from ..ham import bands, licenses, dxspots
from ..cat import omnirig
from ..receiver import Receiver
from . import theme
from .panadapter import Panadapter, PALETTE_NAMES, TRACE_COLORS, TRACE_NAMES, make_lut
from .widgets import FrequencyDisplay, SMeter

STEPS = [1, 10, 50, 100, 500, 1000, 2500, 5000, 6250, 9000, 10000, 12500, 25000]


def fmt_hz(v):
    return "%.3f kHz" % (v / 1e3) if v < 1e6 else "%.4f MHz" % (v / 1e6)


def fmt_span(v):
    return "%g kHz" % (v / 1e3) if v < 1e6 else "%.3f MHz" % (v / 1e6)


def apply_dark(app):
    """Initial theme before the main window exists (the window re-applies the saved choice)."""
    theme.apply(app, "Dark")


def _dim(w):
    """Secondary (grayed) text: styled by the active theme through the app stylesheet."""
    w.setProperty("dim", True)
    w.style().unpolish(w)
    w.style().polish(w)


class StationDialog(QDialog):
    def __init__(self, st, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Station")
        f = QFormLayout(self)
        self.fields = {}
        for k, label in (("call", "Callsign"), ("name", "Operator name"), ("grid", "Grid square"),
                         ("qth", "QTH"), ("power", "Power / rig note")):
            e = QLineEdit(st.get(k, ""))
            self.fields[k] = e
            f.addRow(label, e)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def values(self):
        return {k: e.text().strip() for k, e in self.fields.items()}


def _slider(lo, hi, val):
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(lo, hi)
    s.setValue(val)
    return s


def _spin(lo, hi, val, step=5):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(val)
    s.setSingleStep(step)
    return s


class MainWindow(QMainWindow):
    dxFetched = Signal(object)

    def __init__(self, cfg=None):
        super().__init__()
        self.setWindowTitle("HamSDR")
        self.cfg = cfg or config.load()
        self.rx = Receiver(audio=True)
        self.rx.volume = (self.cfg["volume"]) ** 2
        self.rx.cal_db = self.cfg["cal_db"]
        self.rx.demod.cw_pitch = self.cfg["cw_pitch"]
        self.freq = float(self.cfg["freq"])
        self.mode = self.cfg["mode"] if self.cfg["mode"] in MODES else "USB"
        self.plan = self.cfg["region"] if self.cfg["region"] in bands.PLANS else "US"
        self.license = self.cfg["license"] if self.cfg["license"] in licenses.CLASSES else licenses.ALL
        self.lock_tuning = bool(self.cfg["lock_tuning"])
        if self.lock_tuning:
            self.freq = licenses.nearest(self.freq, self.eff_license)
        self.vfo = {"A": [self.freq, self.mode], "B": [self.freq, self.mode]}
        self.vfo_active = "A"
        self._building = True
        self._last_seq = -1
        self._last_spec = None
        self._updating = False
        self._cur_band = None
        fc = self.cfg.get("focus", {})
        self.focus = {k: bool(fc.get(k, True)) for k in ("voice", "cw", "data")}
        self._last_suggest = None

        self._build_ui()
        self._building = False
        self._refresh_devices()
        self._apply_initial()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self._slow_tick)
        self.status_timer.start(500)
        self.layout_restored = self._restore_layout()
        self.persist_device = True
        self._apply_theme(self.cfg.get("theme", "Dark"))
        QApplication.instance().styleHints().colorSchemeChanged.connect(self._system_scheme_changed)
        QTimer.singleShot(300, self._autostart)

    # ==================================================================
    # UI construction
    # ==================================================================
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.setContentsMargins(4, 4, 4, 0)
        v.setSpacing(4)

        # ---- top row: frequency, meters, VFOs, clocks ------------------------------------
        top = QHBoxLayout()
        self.fdisp = FrequencyDisplay()
        self.fdisp.changed.connect(lambda f: self.set_freq(f, jump=False))
        top.addWidget(self.fdisp)
        self.smeter = SMeter()
        top.addWidget(self.smeter, 1)

        vfo_box = QVBoxLayout()
        row = QHBoxLayout()
        self.btn_vfoA, self.btn_vfoB = QPushButton("A"), QPushButton("B")
        g = QButtonGroup(self)
        g.setExclusive(True)
        for b in (self.btn_vfoA, self.btn_vfoB):
            b.setCheckable(True)
            b.setFixedWidth(34)
            g.addButton(b)
            row.addWidget(b)
        self.btn_vfoA.setChecked(True)
        self.btn_vfoA.clicked.connect(lambda: self.select_vfo("A"))
        self.btn_vfoB.clicked.connect(lambda: self.select_vfo("B"))
        vfo_box.addLayout(row)
        row = QHBoxLayout()
        b = QPushButton("A=B")
        b.clicked.connect(self.vfo_copy)
        row.addWidget(b)
        b = QPushButton("A⇄B")
        b.clicked.connect(self.vfo_swap)
        row.addWidget(b)
        vfo_box.addLayout(row)
        top.addLayout(vfo_box)

        info = QVBoxLayout()
        self.lbl_band = QLabel("")
        self.lbl_band.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.lbl_utc = QLabel("")
        self.lbl_utc.setFont(QFont("Consolas", 13))
        self.lbl_local = QLabel("")
        _dim(self.lbl_local)
        for w in (self.lbl_utc, self.lbl_local):          # the band/segment/licence line is no longer shown
            info.addWidget(w)
        self.lbl_band.setVisible(False)
        top.addLayout(info)
        v.addLayout(top)

        # ---- mode / filter row --------------------------------------------------------------
        mrow = QHBoxLayout()
        self.mode_btns = {}
        mg = QButtonGroup(self)
        for m in MODES:
            b = QPushButton(m)
            b.setCheckable(True)
            b.setFixedWidth(52)
            b.clicked.connect(lambda _=False, m=m: self.set_mode(m))
            mg.addButton(b)
            mrow.addWidget(b)
            self.mode_btns[m] = b
        mrow.addSpacing(12)
        mrow.addWidget(QLabel("Filter"))
        self.filter_btns = []
        self.fbox = QHBoxLayout()
        mrow.addLayout(self.fbox)
        self.lbl_filter = QLabel("")
        _dim(self.lbl_filter)
        mrow.addWidget(self.lbl_filter)
        mrow.addStretch(1)
        mrow.addWidget(QLabel("Step"))
        self.cmb_step = QComboBox()
        for s in STEPS:
            self.cmb_step.addItem(("%g kHz" % (s / 1e3)) if s >= 1000 else "%d Hz" % s, s)
        self.cmb_step.setCurrentIndex(STEPS.index(self.cfg["step"]) if self.cfg["step"] in STEPS else 3)
        self.cmb_step.currentIndexChanged.connect(self._step_changed)
        mrow.addWidget(self.cmb_step)
        self.ed_goto = QLineEdit()
        self.ed_goto.setPlaceholderText("Go to… (MHz or kHz, Enter)")
        self.ed_goto.setFixedWidth(190)
        self.ed_goto.returnPressed.connect(self._goto)
        mrow.addWidget(self.ed_goto)
        v.addLayout(mrow)

        # ---- band buttons ----------------------------------------------------------------------
        self.band_row = QHBoxLayout()
        self.band_btns = {}
        v.addLayout(self.band_row)
        self._build_band_buttons()

        # ---- panadapter --------------------------------------------------------------------------
        self.pan = Panadapter()
        self.pan.step = self.cfg["step"]
        self.pan.set_plan(self.plan)
        self.pan.set_license(self.eff_license)
        self.pan.tuneRequested.connect(lambda f: self.set_freq(f, jump=False))
        self.pan.panRequested.connect(self._pan)
        self.pan.wheelRequested.connect(self._wheel)
        self.pan.passbandMoved.connect(lambda d: self.set_freq(self.freq + d, jump=False))
        self.pan.passbandEdges.connect(self._edges_dragged)
        self.pan.hovered.connect(self._hover)
        v.addWidget(self.pan, 1)

        self.setStatusBar(QStatusBar())
        self.lbl_hover = QLabel("")
        self.lbl_dev = QLabel("No device")
        self.lbl_ovl = QLabel("")
        self.lbl_load = QLabel("")
        self.statusBar().addWidget(self.lbl_hover, 1)
        for w in (self.lbl_ovl, self.lbl_load, self.lbl_dev):
            self.statusBar().addPermanentWidget(w)

        self._build_docks()
        self._build_menu()

    def _build_band_buttons(self):
        while self.band_row.count():
            it = self.band_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.band_btns = {}
        self.band_row.addWidget(QLabel("Band"))
        for b in bands.PLANS[self.plan]:
            if not licenses.has_band(b, self.eff_license):
                continue
            btn = QPushButton(b.name)
            btn.setCheckable(True)
            btn.setFixedWidth(46)
            btn.clicked.connect(lambda _=False, b=b: self.goto_band(b))
            self.band_row.addWidget(btn)
            self.band_btns[b.name] = btn
        self.band_row.addSpacing(12)
        self.band_row.addWidget(QLabel("Focus"))
        self.chk_focus = {}
        for key, text, tip in (("voice", "Voice", "SSB / AM / FM portions of the band"), ("cw", "CW", "CW portion of the band"),
                               ("data", "Digital", "Digital, data and beacon portions of the band")):
            c = QCheckBox(text)
            c.setChecked(self.focus[key])
            c.setToolTip(tip + ". Choosing a band zooms the display to the parts you tick.")
            c.toggled.connect(self._focus_changed)
            self.band_row.addWidget(c)
            self.chk_focus[key] = c
        self.band_row.addStretch(1)
        self.band_row.addWidget(QLabel("Band plan"))
        self.cmb_plan = QComboBox()
        self.cmb_plan.addItems(list(bands.PLANS))
        self.cmb_plan.setCurrentText(self.plan)
        self.cmb_plan.currentTextChanged.connect(self._plan_changed)
        self.band_row.addWidget(self.cmb_plan)
        self.band_row.addWidget(QLabel("US license"))
        self.cmb_lic = QComboBox()
        self.cmb_lic.addItems(licenses.CLASSES)
        self.cmb_lic.setCurrentText(self.license)
        self.cmb_lic.setEnabled(self.plan == "US")
        self.cmb_lic.setToolTip("Show only the bands and sub-bands your US license class may use (US band plan only)")
        self.cmb_lic.currentTextChanged.connect(self._license_changed)
        self.band_row.addWidget(self.cmb_lic)
        self.chk_lock = QCheckBox("Lock tuning")
        self.chk_lock.setChecked(self.lock_tuning)
        self.chk_lock.setEnabled(self.plan == "US")
        self.chk_lock.setToolTip("Refuse to tune outside your license privileges")
        self.chk_lock.toggled.connect(self._lock_toggled)
        self.band_row.addWidget(self.chk_lock)
        self.chk_spots = QCheckBox("Spots")
        self.chk_spots.setChecked(True)
        self.chk_spots.setToolTip("Mark FT8/FT4/WSPR/QRP/WWV frequencies on the spectrum")
        self.chk_spots.toggled.connect(self._spots_toggled)
        self.band_row.addWidget(self.chk_spots)

    def _dock(self, title, widget, area, name):
        d = QDockWidget(title, self)
        d.setObjectName(name)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    def _build_docks(self):
        A = Qt.DockWidgetArea
        self._dock_device(A.LeftDockWidgetArea)
        self._dock_receiver(A.RightDockWidgetArea)
        self._dock_display(A.RightDockWidgetArea)
        self._dock_spectrum(A.RightDockWidgetArea)
        self._dock_memories(A.LeftDockWidgetArea)
        self._dock_cw(A.BottomDockWidgetArea)
        self._dock_rig(A.LeftDockWidgetArea)
        self._dock_dx(A.RightDockWidgetArea)

    # ---- device & tuner ----------------------------------------------------------------------
    def _dock_device(self, area):
        w = QWidget()
        f = QVBoxLayout(w)
        gb = QGroupBox("Device")
        g = QGridLayout(gb)
        self.cmb_dev = QComboBox()
        self.cmb_dev.activated.connect(lambda _i: setattr(self, "_missing_dev", None))   # user picked one
        g.addWidget(self.cmb_dev, 0, 0, 1, 3)
        self.btn_start = QPushButton("Start")
        self.btn_start.setCheckable(True)
        self.btn_start.clicked.connect(self._toggle_run)
        g.addWidget(self.btn_start, 1, 0)
        b = QPushButton("Refresh")
        b.clicked.connect(self._refresh_devices)
        g.addWidget(b, 1, 1)
        b = QPushButton("IQ file…")
        b.clicked.connect(self._open_iq)
        g.addWidget(b, 1, 2)
        g.addWidget(QLabel("Sample rate"), 2, 0)
        self.cmb_rate = QComboBox()
        for r in STANDARD_RATES:
            self.cmb_rate.addItem("%.3f MS/s" % (r / 1e6), r)
        self.cmb_rate.setCurrentIndex(max(self.cmb_rate.findData(self.cfg["sample_rate"]), 0))
        self.cmb_rate.currentIndexChanged.connect(self._rate_changed)
        g.addWidget(self.cmb_rate, 2, 1, 1, 2)
        f.addWidget(gb)

        gb = QGroupBox("RF gain (RSP)")
        g = QGridLayout(gb)
        self.lbl_gr_t = QLabel("IF gain reduction")
        g.addWidget(self.lbl_gr_t, 0, 0)
        self.sl_gr = _slider(20, 59, self.cfg["gr"])
        self.lbl_gr = QLabel()
        g.addWidget(self.sl_gr, 0, 1)
        g.addWidget(self.lbl_gr, 0, 2)
        self.lbl_lna_t = QLabel("LNA state")
        g.addWidget(self.lbl_lna_t, 1, 0)
        self.sl_lna = _slider(0, 9, self.cfg["lna"])
        self.lbl_lna = QLabel()
        g.addWidget(self.sl_lna, 1, 1)
        g.addWidget(self.lbl_lna, 1, 2)
        self.sl_gr.valueChanged.connect(self._gain_changed)
        self.sl_lna.valueChanged.connect(self._gain_changed)
        n = QLabel("Higher gain reduction / LNA state = less gain. Use more reduction if the OVERLOAD warning shows.")
        n.setWordWrap(True)
        _dim(n)
        g.addWidget(n, 2, 0, 1, 3)
        self.lbl_gain_note = n
        self.lbl_auto_gain = QLabel("")           # shown instead of the sliders while Auto gain is on
        _dim(self.lbl_auto_gain)
        g.addWidget(self.lbl_auto_gain, 0, 0, 2, 3)
        self.lbl_auto_gain.setVisible(False)
        self.chk_hwagc = QCheckBox("Auto gain (hardware AGC + LNA)")
        self.chk_hwagc.toggled.connect(self._hwagc_toggled)
        g.addWidget(self.chk_hwagc, 3, 0, 1, 3)
        self.chk_biast = QCheckBox("Bias-T (antenna power)")
        self.chk_biast.setToolTip("Puts DC on the antenna port - only enable for an active antenna that needs it")
        self.chk_biast.toggled.connect(lambda on: self.rx.device and self.rx.device.set_option("bias_t", on))
        g.addWidget(self.chk_biast, 4, 0, 1, 3)
        self.chk_notch = QCheckBox("MW/FM broadcast notch")
        self.chk_notch.toggled.connect(lambda on: self.rx.device and self.rx.device.set_option("rf_notch", on))
        g.addWidget(self.chk_notch, 5, 0, 1, 3)
        self.chk_dab = QCheckBox("DAB notch")
        self.chk_dab.toggled.connect(lambda on: self.rx.device and self.rx.device.set_option("dab_notch", on))
        g.addWidget(self.chk_dab, 6, 0, 1, 3)
        f.addWidget(gb)

        gb = QGroupBox("S-meter calibration")
        g = QGridLayout(gb)
        g.addWidget(QLabel("Offset (dB)"), 0, 0)
        self.sp_cal = QDoubleSpinBox()
        self.sp_cal.setRange(-200, 100)
        self.sp_cal.setValue(self.cfg["cal_db"])
        self.sp_cal.valueChanged.connect(lambda x: setattr(self.rx, "cal_db", x))
        g.addWidget(self.sp_cal, 0, 1)
        n = QLabel("Approximate. Inject a known level (−73 dBm = S9 on HF) and adjust until it reads S9.")
        n.setWordWrap(True)
        _dim(n)
        g.addWidget(n, 1, 0, 1, 2)
        f.addWidget(gb)
        f.addStretch(1)
        self.dock_dev = self._dock("Device", w, area, "dock_dev")

    # ---- receiver ---------------------------------------------------------------------------------
    def _dock_receiver(self, area):
        w = QWidget()
        f = QVBoxLayout(w)
        gb = QGroupBox("Audio")
        g = QGridLayout(gb)
        g.addWidget(QLabel("Volume"), 0, 0)
        self.sl_vol = _slider(0, 100, int(self.cfg["volume"] * 100))
        self.sl_vol.valueChanged.connect(lambda x: setattr(self.rx, "volume", (x / 100) ** 2))
        g.addWidget(self.sl_vol, 0, 1)
        self.chk_mute = QCheckBox("Mute")
        self.chk_mute.toggled.connect(lambda on: setattr(self.rx, "muted", on))
        g.addWidget(self.chk_mute, 0, 2)
        g.addWidget(QLabel("Squelch"), 1, 0)
        self.sl_sq = _slider(-120, -20, -120)
        self.lbl_sq = QLabel("off")
        self.sl_sq.valueChanged.connect(self._sq_changed)
        g.addWidget(self.sl_sq, 1, 1)
        g.addWidget(self.lbl_sq, 1, 2)
        self.cmb_audio = QComboBox()
        self.cmb_audio.addItem("Default output", None)
        for idx, name in list_output_devices():
            self.cmb_audio.addItem(name, idx)
        self.cmb_audio.currentIndexChanged.connect(lambda _: self.rx.set_audio_device(self.cmb_audio.currentData()))
        g.addWidget(self.cmb_audio, 2, 0, 1, 3)
        f.addWidget(gb)

        gb = QGroupBox("AGC")
        g = QGridLayout(gb)
        self.cmb_agc = QComboBox()
        self.cmb_agc.addItems(["Off", "Auto", "Fast", "Med", "Slow", "Long"])
        self.cmb_agc.setToolTip("Auto picks the speed from the mode: CW fast, SSB medium, AM slow")
        self.cmb_agc.setCurrentText(self.cfg["agc"])
        self.cmb_agc.currentTextChanged.connect(self._agc_changed)
        g.addWidget(QLabel("Speed"), 0, 0)
        g.addWidget(self.cmb_agc, 0, 1)
        g.addWidget(QLabel("Manual gain"), 1, 0)
        self.sl_mg = _slider(0, 100, 40)
        self.sl_mg.valueChanged.connect(lambda x: setattr(self.rx.demod.agc, "manual_gain_db", float(x)))
        g.addWidget(self.sl_mg, 1, 1)
        g.addWidget(QLabel("AGC level"), 2, 0)
        self.sl_agct = _slider(-30, -1, int(self.cfg["agc_target_db"]))
        self.sl_agct.setToolTip("Loudness the AGC aims for: the audio peaks are held at this level (dBFS).\n"
                                "Higher = louder.  Raise it if the audio is too quiet with AGC on.")
        self.lbl_agct = QLabel("")
        self.sl_agct.valueChanged.connect(self._agc_level)
        g.addWidget(self.sl_agct, 2, 1)
        g.addWidget(self.lbl_agct, 2, 2)
        self._agc_level(self.sl_agct.value())
        f.addWidget(gb)

        gb = QGroupBox("Noise && interference")
        g = QGridLayout(gb)
        d = self.rx.demod
        self.chk_nb = QCheckBox("Noise blanker")
        self.sl_nb = _slider(2, 12, 6)
        self.sl_nb.setToolTip("Threshold: lower = blanks more")
        self.chk_nb.toggled.connect(lambda on: setattr(d.nb, "enabled", on))
        self.sl_nb.valueChanged.connect(lambda x: setattr(d.nb, "level", float(x)))
        g.addWidget(self.chk_nb, 0, 0)
        g.addWidget(self.sl_nb, 0, 1)
        self.chk_nr = QCheckBox("Noise reduction")
        self.sl_nr = _slider(0, 100, 50)
        self.chk_nr.toggled.connect(lambda on: setattr(d.nr, "nr", on))
        self.sl_nr.valueChanged.connect(lambda x: setattr(d.nr, "strength", x / 100))
        g.addWidget(self.chk_nr, 1, 0)
        g.addWidget(self.sl_nr, 1, 1)
        self.chk_anf = QCheckBox("Auto notch (carriers)")
        self.chk_anf.setToolTip("Removes steady heterodynes/carriers. Not applied in CW modes.")
        self.chk_anf.toggled.connect(lambda on: setattr(d.nr, "anf", on))
        g.addWidget(self.chk_anf, 2, 0, 1, 2)
        self.chk_notch_m = QCheckBox("Manual notch")
        self.sl_notch = _slider(100, 4000, 1000)
        self.lbl_notch = QLabel("1000 Hz")
        self.chk_notch_m.toggled.connect(lambda on: setattr(d.notch, "enabled", on))
        self.sl_notch.valueChanged.connect(lambda x: (setattr(d.notch, "freq", float(x)), self.lbl_notch.setText("%d Hz" % x)))
        g.addWidget(self.chk_notch_m, 3, 0)
        g.addWidget(self.sl_notch, 3, 1)
        g.addWidget(self.lbl_notch, 3, 2)
        f.addWidget(gb)

        gb = QGroupBox("AI noise reduction")
        g = QGridLayout(gb)
        self.chk_ai = QCheckBox("AI noise reduction (voice)")
        self.chk_ai.setToolTip("Neural speech enhancer for SSB/AM/FM voice.  Replaces the classic noise\n"
                               "reduction while on; not used in CW.  Adds about 35 ms of delay.")
        self.sl_ai = _slider(0, 100, int(self.cfg["ai_nr"]["strength"]))
        self.sl_ai.setToolTip("Mix: 0 = original audio, 100 = fully enhanced")
        self.cmb_ai = QComboBox()
        have = ainr.installed() or ainr.MODEL_NAMES
        self.cmb_ai.addItems(have)
        want = self.cfg["ai_nr"].get("model", ainr.DEFAULT_MODEL)
        self.cmb_ai.setCurrentText(want if want in have else have[0])
        self.cmb_ai.setToolTip("GTCRN: tiny and very fast.  DTLN: larger two-stage network, often cleaner on voice.\n"
                               "Both run on the CPU.  Model files live in the models folder.")
        self.chk_ai_lvl = QCheckBox("Restore voice level")
        self.chk_ai_lvl.setChecked(bool(self.cfg["ai_nr"].get("auto_level", True)))
        self.chk_ai_lvl.setToolTip("AI models trim some level off the voice as well as the noise.  This measures the\n"
                                   "speech before and after and makes up the difference (up to +6 dB).")
        self.chk_ai_lvl.toggled.connect(lambda on: setattr(self.rx.demod.ai, "auto_level", on))
        self.rx.demod.ai.auto_level = self.chk_ai_lvl.isChecked()
        self.lbl_ai = QLabel("")
        self.lbl_ai.setWordWrap(True)
        _dim(self.lbl_ai)
        ok, why = ainr.available()
        self._ai_ok = ok
        if not ok:
            self.chk_ai.setEnabled(False)
            self.sl_ai.setEnabled(False)
            self.cmb_ai.setEnabled(False)
            self.chk_ai_lvl.setEnabled(False)
            self.lbl_ai.setText(why)
        self.chk_ai.toggled.connect(self._ai_toggled)
        self.sl_ai.valueChanged.connect(lambda x: setattr(self.rx.demod.ai, "strength", x / 100))
        self.rx.demod.ai.strength = self.sl_ai.value() / 100
        self.rx.demod.ai.model = self.cmb_ai.currentText()
        self.cmb_ai.currentTextChanged.connect(self._ai_model)
        g.addWidget(self.chk_ai, 0, 0)
        g.addWidget(self.sl_ai, 0, 1)
        g.addWidget(QLabel("Model"), 1, 0)
        g.addWidget(self.cmb_ai, 1, 1)
        g.addWidget(self.chk_ai_lvl, 2, 0, 1, 2)
        g.addWidget(self.lbl_ai, 3, 0, 1, 2)
        f.addWidget(gb)

        gb = QGroupBox("Passband")
        g = QGridLayout(gb)
        g.addWidget(QLabel("Low (Hz)"), 0, 0)
        g.addWidget(QLabel("High (Hz)"), 0, 1)
        self.sp_lo, self.sp_hi = _spin(-20000, 20000, 300, 50), _spin(-20000, 20000, 2700, 50)
        for s in (self.sp_lo, self.sp_hi):
            s.editingFinished.connect(self._edges_typed)
        g.addWidget(self.sp_lo, 1, 0)
        g.addWidget(self.sp_hi, 1, 1)
        g.addWidget(QLabel("CW pitch (Hz)"), 2, 0)
        self.sp_pitch = _spin(300, 1200, self.cfg["cw_pitch"], 10)
        self.sp_pitch.valueChanged.connect(self._pitch_changed)
        g.addWidget(self.sp_pitch, 2, 1)
        f.addWidget(gb)

        gb = QGroupBox("Record")
        rv = QVBoxLayout(gb)
        g = QHBoxLayout()
        self.btn_rec_a = QPushButton("● Audio")
        self.btn_rec_a.setCheckable(True)
        g.addWidget(self.btn_rec_a)
        self.btn_rec_a.toggled.connect(self._rec_audio)
        rv.addLayout(g)
        rv.addWidget(QLabel("Save recordings to"))
        row = QHBoxLayout()
        self.ed_recdir = QLineEdit()
        self.ed_recdir.setReadOnly(True)
        row.addWidget(self.ed_recdir, 1)
        b = QPushButton("Browse…")
        b.clicked.connect(self._choose_rec_dir)
        row.addWidget(b)
        b = QPushButton("Open")
        b.setToolTip("Open the recordings folder in Explorer")
        b.clicked.connect(self._open_rec_dir)
        row.addWidget(b)
        rv.addLayout(row)
        self._set_rec_dir(self.cfg.get("rec_dir") or config.REC_DIR, quiet=True)
        f.addWidget(gb)
        f.addStretch(1)
        self.dock_rx = self._dock("Receiver", w, area, "dock_rx")

    # ---- display -----------------------------------------------------------------------------------
    def _dock_display(self, area):
        w = QWidget()
        g = QGridLayout(w)
        g.addWidget(QLabel("Span"), 0, 0)
        self.cmb_span = QComboBox()
        self.cmb_span.currentIndexChanged.connect(self._span_changed)
        g.addWidget(self.cmb_span, 0, 1)
        b = QPushButton("+")
        b.setFixedWidth(30)
        b.clicked.connect(lambda: self._zoom(1))
        g.addWidget(b, 0, 2)
        b = QPushButton("−")
        b.setFixedWidth(30)
        b.clicked.connect(lambda: self._zoom(-1))
        g.addWidget(b, 0, 3)
        n = QLabel("Spectrum and waterfall shaping is in the Spectrum panel.")
        n.setWordWrap(True)
        _dim(n)
        g.addWidget(n, 1, 0, 1, 4)
        g.setRowStretch(2, 1)
        self.dock_disp = self._dock("Display", w, area, "dock_disp")
        self.tabifyDockWidget(self.dock_rx, self.dock_disp)
        self.dock_rx.raise_()

    # ---- spectrum shaping --------------------------------------------------------------------------
    SPEC_PRESETS = {
        # name: (fft, averaging mode, average length, trace smoothing)
        "Transceiver (IC-7300 style)": (8192, "video", 8, 60),
        "Detail (sharp)": (32768, "video", 3, 10),
        "Weak signal (calm)": (16384, "power", 24, 55),
        "Fast / live": (4096, "video", 2, 20),
    }

    def _dock_spectrum(self, area):
        w = QWidget()
        f = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("Preset"))
        self.cmb_spec_preset = QComboBox()
        self.cmb_spec_preset.addItem("Custom")
        self.cmb_spec_preset.addItems(list(self.SPEC_PRESETS))
        self.cmb_spec_preset.setToolTip("One-click spectrum looks.  Changing any control below switches this to Custom.")
        self.cmb_spec_preset.activated.connect(lambda i: self._apply_spec_preset(self.cmb_spec_preset.itemText(i)))
        row.addWidget(self.cmb_spec_preset, 1)
        f.addLayout(row)

        # -- trace ---------------------------------------------------------------------------
        gb = QGroupBox("Trace")
        g = QGridLayout(gb)
        g.addWidget(QLabel("Smoothing"), 0, 0)
        self.sl_smooth = _slider(0, 100, int(self.cfg["trace_smooth"]))
        self.sl_smooth.setToolTip("Smooths the spectrum line like a transceiver display.  0 = raw.\n"
                                  "Real signals keep their full height.")
        self.lbl_smooth = QLabel("")
        self.lbl_smooth.setMinimumWidth(34)
        self.sl_smooth.valueChanged.connect(self._smooth_changed)
        g.addWidget(self.sl_smooth, 0, 1)
        g.addWidget(self.lbl_smooth, 0, 2)
        g.addWidget(QLabel("FFT size"), 1, 0)
        self.cmb_fft = QComboBox()
        for n in (4096, 8192, 16384, 32768, 65536):
            self.cmb_fft.addItem(str(n), n)
        self.cmb_fft.setToolTip("Frequency resolution.  Larger = finer detail and a lower noise floor, but slower to react.")
        self.cmb_fft.setCurrentIndex(max(self.cmb_fft.findData(self.cfg["fft_size"]), 0))
        self.cmb_fft.currentIndexChanged.connect(self._fft_changed)
        g.addWidget(self.cmb_fft, 1, 1, 1, 2)
        g.addWidget(QLabel("Color"), 3, 0)
        self.cmb_trace = QComboBox()
        for name in TRACE_NAMES:
            self.cmb_trace.addItem(self._swatch_icon(TRACE_COLORS[name][0]), name)
        want = self.cfg.get("trace_color", "Cyan")
        self.cmb_trace.setCurrentText(want if want in TRACE_NAMES else "Cyan")
        self.cmb_trace.setToolTip("Color of the spectrum line and its fill")
        self.cmb_trace.currentTextChanged.connect(self._set_trace_color)
        self.pan.set_trace_color(self.cmb_trace.currentText())
        g.addWidget(self.cmb_trace, 3, 1, 1, 2)
        self.chk_peak = QCheckBox("Peak hold")
        self.chk_peak.toggled.connect(lambda on: setattr(self.pan, "peak_hold", on))
        g.addWidget(self.chk_peak, 4, 0, 1, 3)
        g.addWidget(QLabel("Noise clip"), 5, 0)
        self.sl_clip = _slider(0, 20, int(self.cfg.get("noise_clip_db", 3)))
        self.sl_clip.setToolTip("Flattens the noise onto a clean baseline so only signals stand up, like a transceiver\n"
                                "scope.  The handle beside the spectrum marks the baseline.  0 = show all the noise.")
        self.lbl_clip = QLabel("")
        self.lbl_clip.setMinimumWidth(34)
        self.sl_clip.valueChanged.connect(self._clip_changed)
        g.addWidget(self.sl_clip, 5, 1)
        g.addWidget(self.lbl_clip, 5, 2)
        self._clip_changed(self.sl_clip.value())
        self.chk_gpu = QCheckBox("GPU-accelerated display")
        self.chk_gpu.setToolTip("Draws the spectrum and waterfall on the graphics card with smoother, anti-aliased\n"
                                "lines.  Off by default - turn it on if the display feels slow on a big window.")
        self.chk_gpu.toggled.connect(self._gpu_toggled)
        g.addWidget(self.chk_gpu, 6, 0, 1, 3)
        f.addWidget(gb)

        # -- averaging -----------------------------------------------------------------------
        gb = QGroupBox("Averaging")
        g = QGridLayout(gb)
        g.addWidget(QLabel("Mode"), 0, 0)
        row = QHBoxLayout()
        self.cmb_avg = QComboBox()
        self.cmb_avg.addItem("Off", "off")
        self.cmb_avg.addItem("Video (dB)", "video")
        self.cmb_avg.addItem("Power", "power")
        self.cmb_avg.setToolTip("Video: average the displayed dB values - smooth, lowest noise floor. "
                                "Power: average the linear power - truer noise level, slightly higher floor.")
        self.cmb_avg.setCurrentIndex(max(self.cmb_avg.findData(self.cfg["avg_mode"]), 0))
        row.addWidget(self.cmb_avg, 1)
        b = QPushButton("Reset")
        b.setFixedWidth(50)
        b.setToolTip("Restart the average")
        b.clicked.connect(lambda: self.rx.spec.reset_average())
        row.addWidget(b)
        g.addLayout(row, 0, 1)
        g.addWidget(QLabel("Length"), 1, 0)
        row = QHBoxLayout()
        self.sl_avg = _slider(1, 100, int(self.cfg["avg_n"]))
        row.addWidget(self.sl_avg, 1)
        self.lbl_avg = QLabel("")
        self.lbl_avg.setMinimumWidth(70)
        row.addWidget(self.lbl_avg)
        g.addLayout(row, 1, 1)
        self.cmb_avg.currentIndexChanged.connect(self._avg_changed)
        self.sl_avg.valueChanged.connect(self._avg_changed)
        self._avg_changed()
        f.addWidget(gb)

        # -- scale ---------------------------------------------------------------------------
        gb = QGroupBox("Spectrum scale")
        g = QGridLayout(gb)
        rows = (("Reference (dB)", "sp_ref", -120, 20, self.cfg["ref_db"]), ("Range (dB)", "sp_range", 20, 160, self.cfg["range_db"]))
        for i, (label, attr, lo, hi, val) in enumerate(rows):
            g.addWidget(QLabel(label), i, 0)
            sp = _spin(lo, hi, val)
            setattr(self, attr, sp)
            sp.valueChanged.connect(self._levels_changed)
            g.addWidget(sp, i, 1)
        self.chk_autoscale = QCheckBox("Auto-scale on band change")
        self.chk_autoscale.setChecked(bool(self.cfg.get("autoscale_band", True)))
        self.chk_autoscale.setToolTip("Re-set the spectrum and waterfall levels automatically whenever you move to a different band")
        g.addWidget(self.chk_autoscale, 2, 0, 1, 2)
        b = QPushButton("Auto-scale now")
        b.clicked.connect(self._autoscale)
        g.addWidget(b, 3, 0, 1, 2)
        f.addWidget(gb)

        # -- waterfall -----------------------------------------------------------------------
        gb = QGroupBox("Waterfall")
        g = QGridLayout(gb)
        rows = (("Min (dB)", "sp_wmin", -160, 0, -110), ("Max (dB)", "sp_wmax", -140, 20, -60))
        for i, (label, attr, lo, hi, val) in enumerate(rows):
            g.addWidget(QLabel(label), i, 0)
            sp = _spin(lo, hi, val)
            setattr(self, attr, sp)
            sp.valueChanged.connect(self._levels_changed)
            g.addWidget(sp, i, 1)
        g.addWidget(QLabel("Rate"), 2, 0)
        self.sl_wfr = _slider(2, 30, 15)
        self.sl_wfr.valueChanged.connect(lambda x: setattr(self.pan, "wf_interval", 1 / x))
        g.addWidget(self.sl_wfr, 2, 1)
        g.addWidget(QLabel("Palette"), 3, 0)
        self.cmb_pal = QComboBox()
        self.cmb_pal.setIconSize(QSize(96, 14))
        for name in PALETTE_NAMES:
            self.cmb_pal.addItem(self._palette_icon(name), name)
        want = self.cfg.get("wf_palette", "Classic")
        self.cmb_pal.setCurrentText(want if want in PALETTE_NAMES else "Classic")
        self.cmb_pal.setToolTip("Colors of the waterfall, weakest signal to strongest")
        self.cmb_pal.currentTextChanged.connect(self._set_palette)
        self.pan.set_palette(self.cmb_pal.currentText())
        g.addWidget(self.cmb_pal, 3, 1)
        f.addWidget(gb)

        # -- layout --------------------------------------------------------------------------
        gb = QGroupBox("Layout")
        g = QGridLayout(gb)
        g.addWidget(QLabel("Spectrum height %"), 0, 0)
        self.sp_split = _spin(15, 85, int(self.cfg["split"]))
        self.sp_split.setToolTip("Share of the display used by the spectrum (the rest is waterfall).  "
                                 "You can also drag the divider above the band strip.")
        self.sp_split.valueChanged.connect(lambda v: self.pan.set_split(v))
        self.pan.splitChanged.connect(self._split_dragged)
        self.pan.levelsTracked.connect(self._levels_tracked)
        self.pan.wfTracked.connect(self._wf_tracked)
        self.pan.baseDragged.connect(self._base_dragged)
        g.addWidget(self.sp_split, 0, 1)
        f.addWidget(gb)
        f.addStretch(1)

        self._smooth_changed(self.sl_smooth.value())
        # any manual change to a shaping control means the preset no longer applies
        for sig in (self.sl_smooth.valueChanged, self.cmb_fft.currentIndexChanged,
                    self.cmb_avg.currentIndexChanged, self.sl_avg.valueChanged):
            sig.connect(self._spec_custom)
        self.dock_spec = self._dock("Spectrum", w, area, "dock_spec")
        self.tabifyDockWidget(self.dock_rx, self.dock_spec)
        self.dock_rx.raise_()

    @staticmethod
    def _swatch_icon(rgb):
        pm = QPixmap(28, 14)
        pm.fill(QColor(*rgb))
        return QIcon(pm)

    def _set_trace_color(self, name):
        self.pan.set_trace_color(name)
        for a in getattr(self, "_trace_actions", []):
            a.setChecked(a.text() == name)
        if self.cmb_trace.currentText() != name:
            self.cmb_trace.setCurrentText(name)

    @staticmethod
    def _palette_icon(name):
        lut = make_lut(name)
        img = QImage(lut.tobytes(), 256, 1, 768, QImage.Format_RGB888).copy()
        return QIcon(QPixmap.fromImage(img.scaled(96, 14)))

    def _set_palette(self, name):
        self.pan.set_palette(name)
        for a in getattr(self, "_palette_actions", []):
            a.setChecked(a.text() == name)
        if self.cmb_pal.currentText() != name:
            self.cmb_pal.setCurrentText(name)

    def _smooth_changed(self, v):
        self.pan.smooth = v
        self.lbl_smooth.setText("%d" % v)

    def _spec_custom(self, *_):
        if not getattr(self, "_applying_preset", False) and self.cmb_spec_preset.currentIndex() != 0:
            self.cmb_spec_preset.setCurrentIndex(0)
            self._sync_preset_menu("Custom")

    def _apply_spec_preset(self, name):
        p = self.SPEC_PRESETS.get(name)
        if p is None:
            self.cmb_spec_preset.setCurrentIndex(0)
            self._sync_preset_menu("Custom")
            return
        fft, mode, n, smooth = p
        self._applying_preset = True
        try:
            self.cmb_fft.setCurrentIndex(max(self.cmb_fft.findData(fft), 0))
            self.cmb_avg.setCurrentIndex(max(self.cmb_avg.findData(mode), 0))
            self.sl_avg.setValue(n)
            self.sl_smooth.setValue(smooth)
            self.cmb_spec_preset.setCurrentText(name)
        finally:
            self._applying_preset = False
        self.rx.spec.reset_average()
        self._sync_preset_menu(name)

    def _sync_preset_menu(self, name):
        for a in getattr(self, "_preset_actions", []):
            a.setChecked(a.text() == name)

    def _dock_memories(self, area):
        w = QWidget()
        f = QVBoxLayout(w)
        self.lst_mem = QListWidget()
        self.lst_mem.itemDoubleClicked.connect(self._mem_recall)
        f.addWidget(self.lst_mem)
        row = QHBoxLayout()
        b = QPushButton("Add current")
        b.clicked.connect(self._mem_add)
        row.addWidget(b)
        b = QPushButton("Delete")
        b.clicked.connect(self._mem_del)
        row.addWidget(b)
        f.addLayout(row)
        n = QLabel("Double-click to recall")
        _dim(n)
        f.addWidget(n)
        self.dock_mem = self._dock("Memories", w, area, "dock_mem")
        self._mem_refresh()

    def _dock_cw(self, area):
        w = QWidget()
        f = QVBoxLayout(w)
        row = QHBoxLayout()
        self.chk_cw = QCheckBox("Decode CW")
        self.chk_cw.toggled.connect(lambda on: setattr(self.rx, "cw_enabled", on))
        row.addWidget(self.chk_cw)
        self.lbl_wpm = QLabel("-- WPM")
        row.addWidget(self.lbl_wpm)
        row.addStretch(1)
        b = QPushButton("Clear")
        b.clicked.connect(lambda: self.txt_cw.clear())
        row.addWidget(b)
        f.addLayout(row)
        self.txt_cw = QPlainTextEdit()
        self.txt_cw.setReadOnly(True)
        self.txt_cw.setFont(QFont("Consolas", 12))
        self.txt_cw.setMaximumBlockCount(500)
        f.addWidget(self.txt_cw)
        n = QLabel("Choose CW mode, tune the signal so its tone sits at your pitch, and use a narrow filter.")
        _dim(n)
        n.setWordWrap(True)
        f.addWidget(n)
        self.dock_cw = self._dock("CW decoder", w, area, "dock_cw")

    def _dock_rig(self, area):
        w = QWidget()
        f = QVBoxLayout(w)
        self.rig_client = None
        self.rig_sync = None
        oc = self.cfg["omnirig"]
        row = QHBoxLayout()
        self.chk_rig = QCheckBox("Connect to OmniRig")
        row.addWidget(self.chk_rig)
        self.cmb_rig = QComboBox()
        self.cmb_rig.addItems(["Rig 1", "Rig 2"])
        self.cmb_rig.setCurrentIndex(0 if int(oc.get("rig", 1)) == 1 else 1)
        row.addWidget(self.cmb_rig)
        f.addLayout(row)
        self.chk_rig_follow = QCheckBox("Follow the rig (rig tunes HamSDR)")
        self.chk_rig_follow.setChecked(bool(oc.get("follow", True)))
        self.chk_rig_follow.setToolTip("When you tune the transceiver, HamSDR follows its frequency and mode")
        f.addWidget(self.chk_rig_follow)
        self.chk_rig_ctl = QCheckBox("Control the rig (HamSDR tunes rig)")
        self.chk_rig_ctl.setChecked(bool(oc.get("control", True)))
        self.chk_rig_ctl.setToolTip("When you tune in HamSDR, the transceiver's frequency and mode are set to match")
        f.addWidget(self.chk_rig_ctl)
        self.lbl_rig = QLabel("Not connected")
        self.lbl_rig.setWordWrap(True)
        _dim(self.lbl_rig)
        f.addWidget(self.lbl_rig)
        b = QPushButton("OmniRig setup…")
        b.clicked.connect(self._rig_setup)
        f.addWidget(b)
        f.addStretch(1)
        self.dock_rig = self._dock("Rig control", w, area, "dock_rig")
        self.tabifyDockWidget(self.dock_mem, self.dock_rig)
        self.dock_mem.raise_()
        ok, why = omnirig.available()
        if not ok:
            for x in (self.chk_rig, self.cmb_rig, self.chk_rig_follow, self.chk_rig_ctl):
                x.setEnabled(False)
            self.lbl_rig.setText(why)
        self.chk_rig.toggled.connect(self._rig_toggled)
        self.cmb_rig.currentIndexChanged.connect(lambda _: self.chk_rig.isChecked() and self._rig_toggled(True))
        for c in (self.chk_rig_follow, self.chk_rig_ctl):
            c.toggled.connect(self._rig_opts)
        self.rig_timer = QTimer(self)
        self.rig_timer.timeout.connect(self._rig_tick)
        if ok and oc.get("enabled"):
            self.chk_rig.setChecked(True)

    def _rig_toggled(self, on):
        self.rig_timer.stop()
        if self.rig_client is not None:
            self.rig_client.close()
        self.rig_client = self.rig_sync = None
        if not on:
            self.lbl_rig.setText("Not connected")
            return
        try:
            self.rig_client = omnirig.OmniRigClient(self.cmb_rig.currentIndex() + 1)
            self.rig_sync = omnirig.RigSync(self.rig_client, self.chk_rig_follow.isChecked(), self.chk_rig_ctl.isChecked())
            self.rig_timer.start(150)
            self.lbl_rig.setText("Connecting…")
        except Exception as e:
            self.lbl_rig.setText("OmniRig: %s" % e)
            self.chk_rig.blockSignals(True)
            self.chk_rig.setChecked(False)
            self.chk_rig.blockSignals(False)

    def _rig_opts(self):
        if self.rig_sync is not None:
            self.rig_sync.follow = self.chk_rig_follow.isChecked()
            self.rig_sync.control = self.chk_rig_ctl.isChecked()
            self.rig_sync.reset()                      # re-sync from the current state

    def _rig_apply(self, f, m):
        """Rig changed: bring HamSDR to the rig's frequency/mode; return what is now in force."""
        if f and f != self.freq:
            self.set_freq(f, jump=False, keep_mode=True)
        if m and m != self.mode:
            self.set_mode(m)
        return self.freq, self.mode

    def _rig_tick(self):
        if self.rig_sync is None:
            return
        try:
            self.rig_sync.tick(self.freq, self.mode, time.monotonic(), self._rig_apply)
            self.lbl_rig.setText(self.rig_sync.status)
        except Exception as e:                          # COM error, OmniRig closed, ...
            self.lbl_rig.setText("OmniRig error: %s" % e)
            self.rig_timer.stop()
            self.chk_rig.blockSignals(True)
            self.chk_rig.setChecked(False)
            self.chk_rig.blockSignals(False)

    def _rig_setup(self):
        try:
            c = self.rig_client or omnirig.OmniRigClient(self.cmb_rig.currentIndex() + 1)
            c.show_setup()
        except Exception as e:
            self.lbl_rig.setText("OmniRig: %s" % e)

    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        for text, fn in (("Open IQ recording…", self._open_iq),
                         ("Open recordings folder", self._open_rec_dir)):
            a = QAction(text, self)
            a.triggered.connect(fn)
            m.addAction(a)
        m.addSeparator()
        a = QAction("Exit", self)
        a.triggered.connect(self.close)
        m.addAction(a)
        m = self.menuBar().addMenu("&Station")
        a = QAction("Station settings…", self)
        a.triggered.connect(self._station)
        m.addAction(a)
        m = self.menuBar().addMenu("&Spectrum")
        pm = m.addMenu("Look")
        self._preset_actions = []
        for name in list(self.SPEC_PRESETS) + ["Custom"]:
            act = QAction(name, self)
            act.setCheckable(True)
            act.setChecked(self.cmb_spec_preset.currentText() == name)
            act.triggered.connect(lambda _c, n=name: self._apply_spec_preset(n) if n != "Custom" else None)
            pm.addAction(act)
            self._preset_actions.append(act)
        tcm = m.addMenu("Trace color")
        self._trace_actions = []
        for name in TRACE_NAMES:
            act = QAction(self._swatch_icon(TRACE_COLORS[name][0]), name, self)
            act.setCheckable(True)
            act.setChecked(self.cmb_trace.currentText() == name)
            act.triggered.connect(lambda _c, n=name: self._set_trace_color(n))
            tcm.addAction(act)
            self._trace_actions.append(act)
        pm = m.addMenu("Waterfall palette")
        self._palette_actions = []
        for name in PALETTE_NAMES:
            act = QAction(self._palette_icon(name), name, self)
            act.setCheckable(True)
            act.setChecked(self.cmb_pal.currentText() == name)
            act.triggered.connect(lambda _c, n=name: self._set_palette(n))
            pm.addAction(act)
            self._palette_actions.append(act)
        m.addSeparator()
        act = QAction("Peak hold", self)
        act.setCheckable(True)
        act.toggled.connect(self.chk_peak.setChecked)
        self.chk_peak.toggled.connect(lambda on, a=act: (a.blockSignals(True), a.setChecked(on), a.blockSignals(False)))
        m.addAction(act)
        act = QAction("Auto-scale on band change", self)
        act.setCheckable(True)
        act.setChecked(self.chk_autoscale.isChecked())
        act.toggled.connect(self.chk_autoscale.setChecked)
        self.chk_autoscale.toggled.connect(lambda on, a=act: (a.blockSignals(True), a.setChecked(on), a.blockSignals(False)))
        m.addAction(act)
        for text, fn in (("Reset average", lambda: self.rx.spec.reset_average()), ("Auto-scale now", self._autoscale),
                         ("Clear waterfall", lambda: self.pan.clear_waterfall())):
            act = QAction(text, self)
            act.triggered.connect(fn)
            m.addAction(act)
        m.addSeparator()
        m.addAction(self.dock_spec.toggleViewAction())
        m = self.menuBar().addMenu("&View")
        tm = m.addMenu("Theme")
        self._theme_actions = []
        for mode in theme.MODES:
            act = QAction(mode, self)
            act.setCheckable(True)
            act.triggered.connect(lambda _c, md=mode: self._apply_theme(md))
            tm.addAction(act)
            self._theme_actions.append(act)
        m.addSeparator()
        self.act_full = QAction("Full screen (SDR only)", self)
        self.act_full.setCheckable(True)
        self.act_full.setShortcut(QKeySequence("F11"))
        self.act_full.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.act_full.toggled.connect(self._set_fullscreen)
        m.addAction(self.act_full)
        self.addAction(self.act_full)                  # keep F11 working while the menu bar is hidden
        self.act_full_exit = QAction(self)
        self.act_full_exit.setShortcut(QKeySequence("Esc"))
        self.act_full_exit.triggered.connect(lambda: self.act_full.setChecked(False) if self.act_full.isChecked() else None)
        self.addAction(self.act_full_exit)
        m.addSeparator()
        for d in (self.dock_dev, self.dock_rx, self.dock_disp, self.dock_spec, self.dock_mem, self.dock_rig, self.dock_dx,
                  self.dock_cw):
            m.addAction(d.toggleViewAction())
        m = self.menuBar().addMenu("&Help")
        a = QAction("About / notes", self)
        a.triggered.connect(self._about)
        m.addAction(a)
        a = QAction("Email support (%s)" % self.SUPPORT, self)
        a.triggered.connect(self._email_support)
        m.addAction(a)

    # ==================================================================
    # startup
    # ==================================================================
    def _apply_initial(self):
        self.rx.demod.agc.mode = self.cfg["agc"]
        self.rx.tuner_gr, self.rx.tuner_lna = self.cfg["gr"], self.cfg["lna"]
        self.rx.spec.fft_size = self.cfg["fft_size"]
        self.rx.freq = self.freq
        self.rx.lo = self.freq + self.rx.lo_shift
        self.rx.view_center = self.rx.lo
        self.pan.set_split(int(self.cfg["split"]))
        self.pan.set_levels(self.cfg["ref_db"], self.cfg["range_db"])
        self.pan.set_base_frac(self.cfg.get("base_frac"))
        self.pan.set_wf_offsets(self.cfg.get("wf_off"))
        self.pan.set_wf_levels(self.sp_wmin.value(), self.sp_wmax.value())
        self._gain_changed()
        self.set_mode(self.mode, retune=False)
        self.set_freq(self.freq, jump=False, keep_mode=True)
        self._fill_spans()
        self._update_agc_enable()
        if self.cfg["ai_nr"]["enabled"] and self.chk_ai.isEnabled():
            self.chk_ai.setChecked(True)
        self._restore_controls()
        for chk in (self.chk_hwagc, self.chk_nb, self.chk_nr, self.chk_notch_m, self.chk_ai):
            chk.toggled.connect(self._sync_dependent)
        self._sync_dependent()

    # controls that are saved on exit and restored here: (config key, widget attribute, kind)
    _PERSISTED = (("muted", "chk_mute", "check"), ("squelch", "sl_sq", "value"), ("manual_gain", "sl_mg", "value"),
                  ("hw_agc", "chk_hwagc", "check"), ("bias_t", "chk_biast", "check"), ("rf_notch", "chk_notch", "check"),
                  ("dab_notch", "chk_dab", "check"), ("nb", "chk_nb", "check"), ("nb_level", "sl_nb", "value"),
                  ("nr", "chk_nr", "check"), ("nr_strength", "sl_nr", "value"), ("anf", "chk_anf", "check"),
                  ("manual_notch", "chk_notch_m", "check"), ("notch_freq", "sl_notch", "value"),
                  ("peak_hold", "chk_peak", "check"), ("gpu", "chk_gpu", "check"),
                  ("wf_rate", "sl_wfr", "value"), ("spots", "chk_spots", "check"), ("cw_decode", "chk_cw", "check"))

    def _restore_controls(self):
        ui = self.cfg.get("ui") or {}
        for key, attr, kind in self._PERSISTED:
            if key not in ui:
                continue
            w = getattr(self, attr, None)
            if w is None:
                continue
            try:
                if kind == "check":
                    w.setChecked(bool(ui[key]))
                else:
                    w.setValue(type(w.value())(ui[key]))
            except Exception:
                pass
        name = ui.get("audio_device")
        if name:
            i = self.cmb_audio.findText(name)
            if i >= 0:
                self.cmb_audio.setCurrentIndex(i)
        f = ui.get("filter")
        if f and f.get("mode") == self.mode:
            self.rx.demod.set_edges(f["lo"], f["hi"])
            self._sync_edges()
            self._update_marker()

    def _collect_ui(self):
        ui = {}
        for key, attr, kind in self._PERSISTED:
            w = getattr(self, attr, None)
            if w is not None:
                ui[key] = w.isChecked() if kind == "check" else w.value()
        ui["audio_device"] = self.cmb_audio.currentText() if self.cmb_audio.currentData() is not None else ""
        d = self.rx.demod
        ui["filter"] = {"mode": self.mode, "lo": d.lo, "hi": d.hi}
        return ui

    def _refresh_devices(self):
        # a saved real radio that isn't found right now (unplugged, driver service down) is remembered, so the
        # simulator that gets listed instead is not saved over it
        cur = getattr(self, "_missing_dev", None) or self.cmb_dev.currentData() or self.cfg.get("device")
        self.cmb_dev.clear()
        for d in list_devices():
            self.cmb_dev.addItem(d.label, d.key)
        i = self.cmb_dev.findData(cur)
        self._missing_dev = cur if (i < 0 and cur and not str(cur).startswith("sim")) else None
        self.cmb_dev.setCurrentIndex(i if i >= 0 else 0)      # real hardware is listed before the simulator

    # ==================================================================
    # device actions
    # ==================================================================
    def _autostart(self):
        """Resume the state the app was closed in: start the saved device only if it was running."""
        key = self.cmb_dev.currentData()
        if self.rx.running or not self.cfg.get("was_running") or not key:
            return
        if key != self.cfg.get("device"):
            return                                   # the saved device is no longer listed
        self._start_device(key, quiet=True)

    def _toggle_run(self, on):
        if on:
            self._start_device(self.cmb_dev.currentData())
        else:
            self._stop_device()

    def _start_device(self, key, quiet=False):
        self._stop_device()
        try:
            dev = make_device(key)
            self.rx.fs = int(self.cmb_rate.currentData())
            self.rx.attach(dev)
            realtime = getattr(dev, "realtime", True)
            self._dev_realtime = realtime
            self.cmb_rate.setEnabled(realtime)
            self._sync_dependent()
            self.freq = self.rx.freq
            self.rx.start()
            self.lbl_dev.setText(dev.label)
            self.btn_start.setChecked(True)
            self.btn_start.setText("Stop")
            self.chk_biast.setEnabled(dev.has_bias_t)
            self.chk_notch.setEnabled(dev.has_notch)
            self.chk_dab.setEnabled(dev.has_notch)
            self._apply_device_options(dev)
            for ms in (700, 2500):
                QTimer.singleShot(ms, lambda d=dev: self._reapply_hw(d))
            self.sl_gr.setRange(*dev.gain_range)
            self._fill_spans()
            self._gain_changed()
            self.cfg["device"] = key
            self._cur_band = None                     # re-fit the view to the band for the new stream
            self.set_freq(self.rx.freq, jump=False, keep_mode=True)
            self.pan.clear_waterfall()
        except Exception as e:
            self.rx.detach()
            self.btn_start.setChecked(False)
            self.btn_start.setText("Start")
            if quiet:
                self.statusBar().showMessage("Could not start %s: %s" % (key, e), 10000)
            else:
                QMessageBox.warning(self, "Device error", str(e))

    def _apply_device_options(self, dev):
        """Send the hardware AGC, bias-T and notch settings to a freshly opened device.  Both on AND off are
        sent, so the radio always matches the boxes (an update sent while the stream is still starting can be
        lost, so this is repeated shortly after start)."""
        try:
            dev.set_agc(self.chk_hwagc.isChecked(), -50)
            for chk, name in ((self.chk_biast, "bias_t"), (self.chk_notch, "rf_notch"), (self.chk_dab, "dab_notch")):
                if chk.isEnabled():
                    dev.set_option(name, chk.isChecked())
        except Exception:
            pass

    def _reapply_hw(self, dev):
        """Second pass shortly after the stream starts: gain, AGC and options again, in case the first
        updates were ignored while the receiver was still initialising."""
        if self.rx.device is not dev or not self.rx.running:
            return
        self._gain_changed()
        self._apply_device_options(dev)

    def _stop_device(self):
        self.btn_rec_a.setChecked(False)
        self.rx.detach()
        self.btn_start.setChecked(False)
        self.btn_start.setText("Start")
        self.lbl_dev.setText("No device")
        self._dev_realtime = True
        self.cmb_rate.setEnabled(True)
        self._sync_dependent()

    def _open_iq(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open IQ recording", self.rx.rec_dir, "WAV IQ (*.wav)")
        if p:
            self._start_device("file:" + p)

    def _rate_changed(self):
        if self._building or not self.rx.running:
            return
        self.rx.set_sample_rate(int(self.cmb_rate.currentData()))
        self._fill_spans()
        self.pan.clear_waterfall()

    def _gain_changed(self):
        if self._building:
            return
        gr, lna = self.sl_gr.value(), self.sl_lna.value()
        dev = self.rx.device
        n = dev.lna_count_for(self.freq) if dev else 10
        self.sl_lna.blockSignals(True)
        self.sl_lna.setMaximum(max(n - 1, 0))
        lna = min(lna, max(n - 1, 0))
        self.sl_lna.setValue(lna)
        self.sl_lna.blockSignals(False)
        self.lbl_gr.setText("%d dB" % gr)
        self.lbl_lna.setText(str(lna))
        self.rx.set_gain(gr, lna)

    def _rec_audio(self, on):
        if on and not self.rx.running:
            self.btn_rec_a.setChecked(False)
            return
        self.rx.record_audio(on)
        if on:
            self.statusBar().showMessage("Recording audio → " + self.rx.recording_audio, 5000)

    def _set_rec_dir(self, path, quiet=False):
        path = os.path.normpath(path)
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".hamsdr_write_test")
            with open(probe, "w") as f:
                f.write("")
            os.remove(probe)
        except OSError as e:
            if not quiet:
                QMessageBox.warning(self, "Recordings folder", "Cannot write to that folder:\n%s" % e)
            path = config.REC_DIR                      # fall back to the default folder
            os.makedirs(path, exist_ok=True)
        self.rx.rec_dir = path
        self.ed_recdir.setText(path)
        self.ed_recdir.setToolTip(path)
        self.cfg["rec_dir"] = "" if path == os.path.normpath(config.REC_DIR) else path

    def _choose_rec_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Save recordings to", self.rx.rec_dir)
        if p:
            self._set_rec_dir(p)

    def _open_rec_dir(self):
        os.makedirs(self.rx.rec_dir, exist_ok=True)
        os.startfile(self.rx.rec_dir)

    # ==================================================================
    # tuning / mode
    # ==================================================================
    def suggest_mode(self, f):
        b, kind, label = bands.segment_for(f, self.plan)
        if kind == bands.CW:
            return "CW"
        if kind == bands.FM:
            return "FM"
        if kind == bands.PHONE and label == "AM":
            return "AM"
        if b is not None and kind in (bands.PHONE, bands.DATA, bands.BEACON):
            return "USB" if (f >= 10e6 or b.name == "60m") else "LSB"
        return default_mode_for(f)

    @property
    def eff_license(self):
        """License class in force: US classes only apply with the US band plan."""
        return self.license if self.plan == "US" else licenses.ALL

    def set_freq(self, f, jump=True, keep_mode=False):
        f = float(min(max(f, 1e3), 2e9))
        if self.lock_tuning and not licenses.allowed(f, self.eff_license):
            self.statusBar().showMessage("%s is outside %s privileges (tuning locked)" % (fmt_hz(f), self.license), 3000)
            self.fdisp.set_value(self.freq)
            return
        # Follow the band plan: switch mode (LSB/USB/CW/FM/AM) when tuning moves into a region whose
        # suggested mode differs from the one at the previous frequency.  A mode you pick by hand sticks
        # until you cross into such a region.  keep_mode=True is for callers that set their own mode.
        m = self.suggest_mode(f)
        if jump or (not keep_mode and m != self._last_suggest):
            if m != self.mode:
                self.set_mode(m, retune=False)
        self._last_suggest = m
        self.freq = f
        self.rx.tune(f)
        self.fdisp.set_value(f)
        self.vfo[self.vfo_active] = [f, self.mode]
        b = bands.band_for(f, self.plan)
        for name, btn in self.band_btns.items():
            btn.setChecked(bool(b and b.name == name))
        bn = b.name if b else None
        if bn != self._cur_band:
            self._cur_band = bn
            saved = (self.cfg.get("band_base") or {}).get(bn) if bn else None
            if saved is not None:
                self.pan.set_base_frac(saved)            # this band's own noise-floor height
            if hasattr(self, "tbl_dx") and self.chk_dx_band.isChecked():
                self._dx_refilter()
            self._fit_view_to_band(b)
            if not self._building and self.chk_autoscale.isChecked():
                QTimer.singleShot(1800, self._autoscale)     # let the new view fill with data first
        if b:
            self.cfg["band_stack"][b.name] = {"freq": f, "mode": self.mode}
        b2, kind, _ = bands.segment_for(f, self.plan)
        txt = ("%s  ·  %s" % (b2.name, "%s segment" % kind if kind else "outside plan")) if b2 else "General coverage"
        lic = self.eff_license
        if b2 and lic != licenses.ALL:
            if licenses.allowed(f, lic):
                n = licenses.note_for(f, lic)
                txt += "  ·  %s OK%s" % (lic, " (%s)" % n if n else "")
            else:
                txt += "  ·  not a %s frequency" % lic
        self.lbl_band.setText(txt)
        dev = self.rx.device
        if dev is not None and self.sl_lna.maximum() != dev.lna_count_for(f) - 1:
            self._gain_changed()
        self._update_marker()

    def goto_band(self, b):
        st = self.cfg["band_stack"].get(b.name)
        f = st["freq"] if st else b.start
        lic = self.eff_license
        if not licenses.allowed(f, lic):                 # snap into the license privileges
            f = licenses.nearest(f, lic)
        m = self.suggest_mode(f)                         # sideband/mode comes from the band plan
        self.set_mode(m, retune=False)
        self.set_freq(f, jump=False, keep_mode=True)
        self.pan.clear_waterfall()

    def set_mode(self, mode, retune=True):
        if mode not in MODES:
            return
        self.mode = mode
        self.rx.demod.set_mode(mode)
        self.mode_btns[mode].setChecked(True)
        self._fill_filter_buttons()
        self._sync_edges()
        self.vfo[self.vfo_active][1] = mode
        if retune:
            self.rx.tune(self.freq)
        self._update_marker()
        self._update_agc_enable()

    def _fill_filter_buttons(self):
        for b in self.filter_btns:
            self.fbox.removeWidget(b)
            b.deleteLater()
        self.filter_btns = []
        for bw in FILTER_PRESETS[self.mode]:
            b = QPushButton(("%gk" % (bw / 1000)) if bw >= 1000 else "%d" % bw)
            b.setFixedWidth(46)
            b.clicked.connect(lambda _=False, bw=bw: self._set_bw(bw))
            self.fbox.addWidget(b)
            self.filter_btns.append(b)

    def _set_bw(self, bw):
        self.rx.demod.set_bandwidth(bw)
        self._sync_edges()
        self._update_marker()

    def _sync_edges(self):
        d = self.rx.demod
        self._updating = True
        self.sp_lo.setValue(int(d.lo))
        self.sp_hi.setValue(int(d.hi))
        self._updating = False
        self.lbl_filter.setText("BW %d Hz" % abs(d.hi - d.lo))

    def _edges_typed(self):
        if self._updating:
            return
        self.rx.demod.set_edges(self.sp_lo.value(), self.sp_hi.value())
        self.lbl_filter.setText("BW %d Hz" % abs(self.sp_hi.value() - self.sp_lo.value()))
        self._update_marker()

    def _edges_dragged(self, a, b):
        c = self.freq + self.rx.nco_shift()
        lo, hi = a - c, b - c
        if self.mode in ("AM", "FM", "DSB"):
            half = max(abs(lo), abs(hi))
            lo, hi = -half, half
        self.rx.demod.set_edges(lo, hi)
        self._sync_edges()
        self._update_marker()

    def _pitch_changed(self, p):
        self.rx.demod.set_cw_pitch(p)
        self._sync_edges()
        self._update_marker()

    def _update_marker(self):
        self.pan.set_marker(self.freq, self.rx.passband_abs())

    def select_vfo(self, which):
        self.vfo[self.vfo_active] = [self.freq, self.mode]
        self.vfo_active = which
        f, m = self.vfo[which]
        self.set_mode(m, retune=False)
        self.set_freq(f, jump=False, keep_mode=True)

    def vfo_copy(self):
        other = "B" if self.vfo_active == "A" else "A"
        self.vfo[other] = [self.freq, self.mode]

    def vfo_swap(self):
        other = "B" if self.vfo_active == "A" else "A"
        self.vfo[self.vfo_active] = [self.freq, self.mode]
        self.vfo[self.vfo_active], self.vfo[other] = self.vfo[other], self.vfo[self.vfo_active]
        f, m = self.vfo[self.vfo_active]
        self.set_mode(m, retune=False)
        self.set_freq(f, jump=False, keep_mode=True)

    def _goto(self):
        t = self.ed_goto.text().strip().lower().replace(",", ".")
        try:
            mult = 1e6
            if t.endswith("khz"):
                mult, t = 1e3, t[:-3]
            elif t.endswith("k"):
                mult, t = 1e3, t[:-1]
            elif t.endswith("mhz"):
                t = t[:-3]
            elif t.endswith("m"):
                t = t[:-1]
            elif t.endswith("hz"):
                mult, t = 1.0, t[:-2]
            v = float(t)
            f = v * mult
            if mult == 1e6 and v >= 3000:          # bare number like 7074 or 14074 means kHz
                f = v * 1e3
            self.ed_goto.clear()
            self.set_freq(f, jump=True)
            self.pan.clear_waterfall()
        except ValueError:
            self.statusBar().showMessage("Could not parse '%s'" % t, 3000)

    def _step_changed(self):
        s = self.cmb_step.currentData()
        self.pan.step = s
        self.cfg["step"] = s

    def _wheel(self, d, ctrl):
        if ctrl:
            self._zoom(d)
        else:
            self.set_freq(self.freq + d * self.cmb_step.currentData(), jump=False)

    def _pan(self, df):
        rx = self.rx
        if rx.view_span >= rx.fs:
            return
        rx.set_view(center=rx.view_center + df, follow=False)

    # ---- spans -------------------------------------------------------------------------------------
    def _fill_spans(self):
        self.cmb_span.blockSignals(True)
        self.cmb_span.clear()
        for s in self.rx.spans():
            self.cmb_span.addItem(fmt_span(s), s)
        i = self.cmb_span.findData(self.rx.view_span)
        self.cmb_span.setCurrentIndex(i if i >= 0 else self.cmb_span.count() - 1)
        self.cmb_span.blockSignals(False)

    def _fit_view_to_band(self, b):
        """Zoom the spectrum to the smallest span that shows the whole amateur band."""
        rx = self.rx
        if b is None:
            rx.set_view(follow=True)
            return
        lo, hi = self._focus_range(b)
        spans = rx.spans()
        need = (hi - lo) / 0.85 * 1.02               # zoomed spectra lose 7.5 % at each edge
        span = next((s for s in spans if s >= need), spans[-1])
        rx.set_view(span=span, follow=False)
        rx.set_view(center=(lo + hi) / 2)
        self._fill_spans()
        self.pan.clear_waterfall()

    def _focus_range(self, b):
        """Frequency range of the band that holds the ticked kinds (voice / CW / digital)."""
        kinds = set()
        if self.focus["voice"]:
            kinds |= {bands.PHONE, bands.FM, bands.OTHER}
        if self.focus["cw"]:
            kinds.add(bands.CW)
        if self.focus["data"]:
            kinds |= {bands.DATA, bands.BEACON}
        segs = [sg for sg in b.segs if sg[2] in kinds]
        if not segs or len(kinds) == 6 or all(self.focus.values()):
            return b.lo, b.hi
        return min(sg[0] for sg in segs), max(sg[1] for sg in segs)

    def _focus_changed(self):
        self.focus = {k: c.isChecked() for k, c in self.chk_focus.items()}
        if not any(self.focus.values()):                  # at least one kind must stay ticked
            last = self.sender()
            for k, c in self.chk_focus.items():
                if c is last or last is None:
                    c.blockSignals(True)
                    c.setChecked(True)
                    c.blockSignals(False)
                    self.focus[k] = True
                    break
        b = bands.band_for(self.freq, self.plan)
        if b is not None and self.rx.running:
            self._fit_view_to_band(b)

    def _span_changed(self):
        s = self.cmb_span.currentData()
        if s is None or self._building:
            return
        self.rx.set_view(span=s, follow=True)
        self.pan.clear_waterfall()

    def _zoom(self, d):
        i = min(max(self.cmb_span.currentIndex() - d, 0), self.cmb_span.count() - 1)
        self.cmb_span.setCurrentIndex(i)

    # ---- display ----------------------------------------------------------------------------------------
    def _gpu_toggled(self, on):
        if self.pan.set_gpu(on):
            return
        self.chk_gpu.blockSignals(True)
        self.chk_gpu.setChecked(False)
        self.chk_gpu.blockSignals(False)
        self.statusBar().showMessage("GPU display isn't available on this system - using the normal display", 8000)

    def _clip_changed(self, v):
        self.lbl_clip.setText("off" if v <= 0 else "%d dB" % v)
        self.pan.set_noise_clip(v)

    def _base_dragged(self, frac):
        """Remember the noise-floor height for the band we are on."""
        if self._cur_band:
            self.cfg.setdefault("band_base", {})[self._cur_band] = round(frac, 4)

    def _wf_tracked(self, lo, hi):
        for sp, v in ((self.sp_wmin, lo), (self.sp_wmax, hi)):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)

    def _levels_tracked(self, ref, rng):
        """The noise-floor tracker moved the scope: mirror it in the Reference / Range boxes."""
        for sp, v in ((self.sp_ref, ref), (self.sp_range, rng)):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)

    def _levels_changed(self):
        self.pan.set_levels(self.sp_ref.value(), self.sp_range.value())
        self.pan.set_wf_levels(self.sp_wmin.value(), self.sp_wmax.value())

    def _autoscale(self):
        if self._last_spec is None:
            return
        frac = self.pan.base_frac                    # auto-scale must not move the noise-floor handle
        ref, rng, wmin, wmax = self.pan.auto_scale(self._last_spec)
        for s, v in ((self.sp_ref, ref), (self.sp_range, rng), (self.sp_wmin, wmin), (self.sp_wmax, wmax)):
            s.blockSignals(True)
            s.setValue(int(v))
            s.blockSignals(False)
        self._levels_changed()
        self.pan.set_base_frac(frac)

    def _avg_changed(self, *_):
        mode, n = self.cmb_avg.currentData(), self.sl_avg.value()
        self.rx.spec.set_averaging(mode, n)
        off = mode == "off"
        self.sl_avg.setEnabled(not off)
        secs = n * self.rx.spec_interval
        self.lbl_avg.setText("off" if off else "%d fr  %.1f s" % (n, secs))

    def _fft_changed(self):
        self.rx.spec.fft_size = self.cmb_fft.currentData()
        self.rx.spec.acc = None

    def _plan_changed(self, plan):
        self.plan = plan
        self.pan.set_plan(plan)
        self._apply_license()

    def _license_changed(self, cls):
        self.license = cls
        self._apply_license()

    def _lock_toggled(self, on):
        self.lock_tuning = on
        self._apply_license()

    def _apply_license(self):
        lic = self.eff_license
        self.pan.set_license(lic)
        self._build_band_buttons()
        if hasattr(self, "tbl_dx"):
            self._dx_refilter()
        f = self.freq
        if self.lock_tuning and not licenses.allowed(f, lic):
            f = licenses.nearest(f, lic)
        self.set_freq(f, jump=False, keep_mode=True)

    # ---- DX spotter ----------------------------------------------------------------------------
    def _dock_dx(self, area):
        dc = self.cfg["dx"]
        self._dx_spots = []
        self._dx_busy = False
        self._dx_band = None
        w = QWidget()
        f = QVBoxLayout(w)
        row = QHBoxLayout()
        self.chk_dx_us = QCheckBox("Hide US")
        self.chk_dx_us.setChecked(bool(dc.get("hide_us", True)))
        self.chk_dx_us.setToolTip("Hide spots of stations in the United States (DX only)")
        self.chk_dx_band = QCheckBox("This band")
        self.chk_dx_band.setChecked(bool(dc.get("band_only", False)))
        self.chk_dx_band.setToolTip("Only show spots on the band you are tuned to")
        b = QPushButton("Refresh")
        b.clicked.connect(self._dx_fetch)
        for x in (self.chk_dx_us, self.chk_dx_band):
            x.toggled.connect(self._dx_refilter)
            row.addWidget(x)
        row.addWidget(b)
        f.addLayout(row)
        self.tbl_dx = QTableWidget(0, 4)
        self.tbl_dx.setHorizontalHeaderLabels(["UTC", "kHz", "DX", "Country"])
        self.tbl_dx.verticalHeader().setVisible(False)
        self.tbl_dx.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_dx.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl_dx.setSelectionMode(QTableWidget.SingleSelection)
        self.tbl_dx.setShowGrid(False)
        hh = self.tbl_dx.horizontalHeader()
        hh.setStretchLastSection(True)
        for i, wd in enumerate((46, 70, 90)):
            self.tbl_dx.setColumnWidth(i, wd)
        self.tbl_dx.cellClicked.connect(self._dx_clicked)
        f.addWidget(self.tbl_dx, 1)
        self.lbl_dx = QLabel("")
        self.lbl_dx.setWordWrap(True)
        _dim(self.lbl_dx)
        f.addWidget(self.lbl_dx)
        self.dock_dx = self._dock("DX spots", w, area, "dock_dx")
        self.splitDockWidget(self.dock_rx, self.dock_dx, Qt.Horizontal)   # its own column beside the receiver
        self.dxFetched.connect(self._dx_received)
        self.dx_timer = QTimer(self)
        self.dx_timer.timeout.connect(self._dx_fetch)
        self.dx_timer.start(60000)
        self.dock_dx.visibilityChanged.connect(lambda v: v and not self._dx_spots and self._dx_fetch())
        QTimer.singleShot(1500, self._dx_fetch)

    def _dx_fetch(self):
        if self._dx_busy or not self.dock_dx.isVisible():
            return
        self._dx_busy = True
        self.lbl_dx.setText("Updating...")

        def work():
            try:
                res = dxspots.fetch(100)
            except Exception as e:
                res = e
            self.dxFetched.emit(res)
        threading.Thread(target=work, daemon=True).start()

    def _dx_received(self, res):
        self._dx_busy = False
        if isinstance(res, Exception):
            self.lbl_dx.setText("Could not fetch spots (%s)" % (str(res) or type(res).__name__))
            return
        self._dx_spots = res
        self._dx_stamp = time.strftime("%H:%MZ", time.gmtime())
        self._dx_refilter()

    def _dx_refilter(self, *_):
        lic = self.eff_license
        band = bands.band_for(self.freq, self.plan) if self.chk_dx_band.isChecked() else None
        rows = []
        for s in self._dx_spots:
            if self.chk_dx_us.isChecked() and s["country"] == "United States":
                continue
            if not licenses.allowed(s["freq"], lic):
                continue
            if self.chk_dx_band.isChecked() and (band is None or not (band.lo <= s["freq"] <= band.hi)):
                continue
            rows.append(s)
        t = self.tbl_dx
        t.setUpdatesEnabled(False)
        t.setRowCount(len(rows))
        for r, s in enumerate(rows):
            tip = "%s spotted by %s  %s\n%s" % (s["dx"], s["spotter"], s["mode"], s["comment"])
            cells = (s["time"][:2] + ":" + s["time"][2:], "%.1f" % (s["freq"] / 1000), s["dx"], s["country"])
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setToolTip(tip)
                if c == 0:
                    it.setData(Qt.UserRole, s["freq"])
                t.setItem(r, c, it)
        t.setUpdatesEnabled(True)
        cls = self.eff_license
        self.lbl_dx.setText("%d of %d spots%s - updated %s.  Click a spot to tune." % (
            len(rows), len(self._dx_spots), "" if cls == licenses.ALL else " within %s privileges" % cls,
            getattr(self, "_dx_stamp", "")))

    def _dx_clicked(self, row, col):
        it = self.tbl_dx.item(row, 0)
        if it is None:
            return
        self.set_freq(float(it.data(Qt.UserRole)))

    def _spots_toggled(self, on):
        self.pan.show_spots = on
        self.pan._strip_key = None

    def _hover(self, f, db):
        s = fmt_hz(f)
        if db == db:
            s += "   %.1f dB" % db
        b, kind, _ = bands.segment_for(f, self.plan)
        if b:
            s += "   [%s %s]" % (b.name, kind or "")
        self.lbl_hover.setText(s)

    # ---- receiver misc ----------------------------------------------------------------------------
    def _agc_level(self, db):
        self.rx.demod.agc.target = 10 ** (db / 20)
        self.lbl_agct.setText("%d dB" % db)

    def _agc_changed(self, t):
        self.rx.demod.agc.mode = t
        self.rx.demod.agc.reset()
        self._update_agc_enable()

    def _update_agc_enable(self):
        off = self.cmb_agc.currentText() == "Off"
        self.sl_mg.setEnabled(off)              # manual gain only matters with the software AGC off
        self.sl_agct.setEnabled(not off)        # AGC level only matters with it on

    def _sync_dependent(self):
        """Grey out every setting that the current checkbox state makes irrelevant, so nothing can be moved
        while it is being ignored: it unlocks when the box is unticked/ticked the other way."""
        realtime = getattr(self, "_dev_realtime", True)
        agc = self.chk_hwagc.isChecked()
        # The RSP's hardware AGC only drives the IF gain reduction.  The LNA state is a fixed front-end setting
        # that stays in force with the AGC on, so only the IF slider is locked.
        self.sl_gr.setEnabled(realtime and not agc)
        self.sl_lna.setEnabled(realtime and not agc)
        # while Auto gain is on there is nothing to adjust: hide the manual controls and show a read-out
        for w in (self.lbl_gr_t, self.sl_gr, self.lbl_gr, self.lbl_lna_t, self.sl_lna, self.lbl_lna, self.lbl_gain_note):
            w.setVisible(not agc)
        self.lbl_auto_gain.setVisible(agc)
        self._update_auto_gain_label()
        self.sl_nb.setEnabled(self.chk_nb.isChecked())
        self.sl_nr.setEnabled(self.chk_nr.isChecked())
        self.sl_notch.setEnabled(self.chk_notch_m.isChecked())
        ai_on = getattr(self, "_ai_ok", True) and self.chk_ai.isChecked()
        for w in (self.sl_ai, self.cmb_ai, self.chk_ai_lvl):
            w.setEnabled(ai_on)

    def _sq_changed(self, x):
        self.rx.demod.squelch_db = float(x)
        self.lbl_sq.setText("off" if x <= -119 else "%d dB" % x)

    # ---- memories ---------------------------------------------------------------------------------------
    def _mem_refresh(self):
        self.lst_mem.clear()
        for m in self.cfg["memories"]:
            self.lst_mem.addItem("%s   %s  %s" % (m["name"], fmt_hz(m["freq"]), m["mode"]))

    def _mem_add(self):
        name, ok = QInputDialog.getText(self, "Add memory", "Name:", text=fmt_hz(self.freq))
        if ok:
            self.cfg["memories"].append({"name": name, "freq": self.freq, "mode": self.mode})
            self._mem_refresh()

    def _mem_del(self):
        r = self.lst_mem.currentRow()
        if r >= 0:
            del self.cfg["memories"][r]
            self._mem_refresh()

    def _mem_recall(self, item):
        m = self.cfg["memories"][self.lst_mem.row(item)]
        self.set_mode(m["mode"], retune=False)
        self.set_freq(m["freq"], jump=False, keep_mode=True)
        self.pan.clear_waterfall()

    def _station(self):
        d = StationDialog(self.cfg["station"], self)
        if d.exec():
            self.cfg["station"] = d.values()

    def _apply_theme(self, mode):
        if mode not in theme.MODES:
            mode = "Dark"
        self.theme_mode = mode
        t = theme.apply(QApplication.instance(), mode)
        self.pan.set_theme(t)
        for a in getattr(self, "_theme_actions", []):
            a.setChecked(a.text() == mode)

    def _system_scheme_changed(self, *_):
        if getattr(self, "theme_mode", "") == "System":
            self._apply_theme("System")

    SUPPORT = "scott@w4spd.com"

    def _about(self):
        box = QMessageBox(self)
        box.setWindowTitle("HamSDR")
        box.setIcon(QMessageBox.Information)
        box.setTextFormat(Qt.RichText)
        box.setTextInteractionFlags(Qt.TextBrowserInteraction)      # lets the mail link be clicked
        box.setText(
            "HamSDR - receive-only SDR console for amateur radio.<br><br>"
            "&bull; Click the spectrum/waterfall to tune, wheel = step, Ctrl+wheel = zoom, drag = pan.<br>"
            "&bull; Drag the passband edges to change the filter; drag the box to retune.<br>"
            "&bull; Click a digit of the big readout (top half +, bottom half &minus;), or use the wheel over it.<br>"
            "&bull; Yellow dotted lines mark FT8/FT4/WSPR/QRP-CW/WWV frequencies; click the band strip to jump.<br><br>"
            "Band-plan segments are approximate and for orientation only. Check the current band plan and your "
            "license privileges. S-meter readings are approximate until calibrated.<br><br>"
            "<b>Support:</b> <a href='mailto:%s'>%s</a>" % (self.SUPPORT, self.SUPPORT))
        box.exec()

    def _email_support(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl("mailto:%s?subject=HamSDR%%20support" % self.SUPPORT))

    # ==================================================================
    # periodic updates
    # ==================================================================
    def _split_dragged(self, v):
        self.sp_split.blockSignals(True)
        self.sp_split.setValue(v)
        self.sp_split.blockSignals(False)

    def _ai_toggled(self, on):
        ai = self.rx.demod.ai
        if on:
            ai.model = self.cmb_ai.currentText()
            if not ai.load(ai.model):
                self.chk_ai.blockSignals(True)
                self.chk_ai.setChecked(False)
                self.chk_ai.blockSignals(False)
                self.lbl_ai.setText("Could not start: " + ai.error)
                return
            ai.reset()
        ai.enabled = on
        self._ai_status()

    def _ai_model(self, name):
        ai = self.rx.demod.ai
        ai.model = name
        if self.chk_ai.isChecked():
            was = ai.enabled
            ai.enabled = False                       # pass audio through while the new model loads
            ok = ai.load(name)
            ai.enabled = was and ok
            if not ok:
                self.chk_ai.blockSignals(True)
                self.chk_ai.setChecked(False)
                self.chk_ai.blockSignals(False)
                self.lbl_ai.setText("Could not start: " + ai.error)
                return
        self._ai_status()

    def _ai_status(self):
        ai = self.rx.demod.ai
        if ai.enabled and ai.active:
            t = "Running on CPU"
            if ai.ms_per_frame:
                t += " - %.2f ms per %.0f ms frame" % (ai.ms_per_frame, ai.frame_ms)
            if ai.auto_level:
                t += "\nvoice level makeup %+.1f dB" % (20 * math.log10(ai.gain))
            self.lbl_ai.setText(t)
        elif ai.error and ainr.available()[0]:
            self.lbl_ai.setText("Could not start: " + ai.error)

    def _tick(self):
        if self.rx.demod.ai.enabled:
            self._ai_status()
        sp = self.rx.spectrum
        if sp is not None and sp["seq"] != self._last_seq:
            self._last_seq = sp["seq"]
            self._last_spec = sp
            self.pan.set_spectrum(sp)
        if self.rx.running:
            self.smeter.set_value(self.rx.smeter_dbm(), self.freq)
            if self.rx.cw_enabled:
                t = self.rx.cw.take_text()
                if t:
                    self.txt_cw.moveCursor(self.txt_cw.textCursor().MoveOperation.End)
                    self.txt_cw.insertPlainText(t)
                    self.txt_cw.ensureCursorVisible()
                self.lbl_wpm.setText("%.0f WPM" % self.rx.cw.wpm)
        else:
            self.smeter.set_value(-130, self.freq)

    def _hwagc_toggled(self, on):
        dev = self.rx.device
        if not dev:
            return
        dev.set_agc(on, -50)
        if not on:
            # the radio keeps whatever gain the AGC last settled on: put the manual gain back
            self._gain_changed()
            QTimer.singleShot(300, self._gain_changed)

    def _update_auto_gain_label(self):
        self.lbl_auto_gain.setText("Auto gain: the radio's AGC sets the IF gain and the app steps the LNA state.\n"
                                   "Now: IF gain reduction %d dB, LNA state %d.  Untick Auto gain to set them by hand."
                                   % (self.sl_gr.value(), self.sl_lna.value()))
        self.lbl_auto_gain.setWordWrap(True)

    def _auto_gain(self):
        """Fully automatic gain.  The RSP's hardware AGC looks after the IF gain reduction; the LNA state it
        leaves alone, so it is stepped here: more reduction on overload, or when the AGC is running out of
        range at the strong end; less when the AGC has been stuck at maximum gain for a while."""
        dev = self.rx.device
        if dev is None or not getattr(dev, "realtime", True):
            return
        now = time.time()
        gr = getattr(dev, "agc_gr", None)
        if gr is not None:                                  # mirror what the AGC is doing
            gmin, gmax = self.sl_gr.minimum(), self.sl_gr.maximum()
            if self.sl_gr.value() != gr and gmin <= gr <= gmax:
                self.sl_gr.blockSignals(True)
                self.sl_gr.setValue(int(gr))
                self.sl_gr.blockSignals(False)
                self.lbl_gr.setText("%d dB" % gr)
                self._update_auto_gain_label()
        lna, top = self.sl_lna.value(), self.sl_lna.maximum()
        if self.rx.overload:
            self._ag_ovl_t = now
        since_change = now - getattr(self, "_ag_change_t", 0.0)
        since_ovl = now - getattr(self, "_ag_ovl_t", 0.0)
        probe_wait = getattr(self, "_ag_probe_wait", 20.0)
        step = 0
        if self.rx.overload and since_change > 1.0:
            step = 1
            if getattr(self, "_ag_probing", False):              # the last step down didn't hold:
                self._ag_probe_wait = min(120.0, probe_wait * 2)  # wait longer before trying again
            self._ag_probing = False
        elif gr is not None and lna < top and since_change > 5.0 and gr >= self.sl_gr.maximum() - 2:
            # the AGC has run out of reduction: the front end is too hot, so take some LNA gain off (after a
            # few seconds, so a short burst doesn't count)
            if getattr(self, "_ag_hi_t", None) is None:
                self._ag_hi_t = now
            elif now - self._ag_hi_t >= 4.0:
                step = 1
                if getattr(self, "_ag_probing", False):
                    self._ag_probe_wait = min(120.0, probe_wait * 2)
                self._ag_probing = False
        elif lna > 0 and since_change > 5.0 and since_ovl >= probe_wait and since_change >= probe_wait:
            step = -1                                            # quiet for a while: try a bit more gain
            self._ag_probing = True
        elif gr is not None and lna > 0 and since_change > 5.0 and since_ovl >= 10.0 \
                and gr <= self.sl_gr.minimum() + 2:
            if getattr(self, "_ag_edge_t", None) is None:
                self._ag_edge_t = now
            elif now - self._ag_edge_t >= 4.0:                   # the AGC is out of gain: give it more
                step = -1
                self._ag_probing = True
        else:
            self._ag_edge_t = None
        if getattr(self, "_ag_probing", False) and since_change > probe_wait * 2 and not self.rx.overload:
            self._ag_probing = False                              # that level held: probe quickly again later
            self._ag_probe_wait = 20.0
        if gr is None or gr < self.sl_gr.maximum() - 2:
            self._ag_hi_t = None
        if step and 0 <= lna + step <= top:
            self._ag_change_t = now
            self._ag_edge_t = None
            self._ag_hi_t = None
            self.sl_lna.blockSignals(True)
            self.sl_lna.setValue(lna + step)
            self.sl_lna.blockSignals(False)
            self.lbl_lna.setText(str(lna + step))
            self._update_auto_gain_label()
            self.rx.set_gain(self.sl_gr.value(), self.sl_lna.value())
            self.statusBar().showMessage("Auto gain: LNA state %d" % (lna + step), 4000)

    def _overload_backoff(self):
        """With the hardware AGC off nothing stops the front end overloading (the saved gain can be the most
        sensitive setting).  Step the gain down - IF gain reduction first, then the LNA state - until the
        overload clears; the user can still set any gain by hand afterwards."""
        now = time.time()
        if now - getattr(self, "_ovl_step_t", 0.0) < 1.0:
            return
        self._ovl_step_t = now
        if self.sl_gr.value() < self.sl_gr.maximum():
            self.sl_gr.setValue(min(self.sl_gr.maximum(), self.sl_gr.value() + 10))
        elif self.sl_lna.value() < self.sl_lna.maximum():
            self.sl_lna.setValue(self.sl_lna.value() + 1)
        else:
            return
        self.statusBar().showMessage("Overload - gain reduced to GR %d dB, LNA %d (hardware AGC is off)"
                                     % (self.sl_gr.value(), self.sl_lna.value()), 6000)

    def _slow_tick(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.lbl_utc.setText(now.strftime("%H:%M:%S UTC"))
        self.lbl_local.setText(dt.datetime.now().strftime("%a %d %b  %H:%M local"))
        st = self.rx.stats
        self.lbl_ovl.setText("<b style='color:#ff5050'>OVERLOAD - raise gain reduction</b>" if self.rx.overload else "")
        if self.rx.running:
            if self.chk_hwagc.isChecked():
                self._auto_gain()
            elif self.rx.overload:
                self._overload_backoff()
        if self.rx.running:
            self.lbl_load.setText("DSP %d%%  drops %d  %.3f MS/s" % (st["load"] * 100, st["drops"], self.rx.fs / 1e6))
        else:
            self.lbl_load.setText("")
        if self.rx.errors:
            self.statusBar().showMessage(str(self.rx.errors[-1]).strip().splitlines()[-1], 4000)
            self.rx.errors.clear()

    # ---- window layout ----------------------------------------------------------------------------
    def _set_fullscreen(self, on):
        """F11: show only the core SDR display (frequency, meter, modes, bands, spectrum/waterfall)."""
        if on:
            self._fs_was_max = self.isMaximized()
            self._fs_docks = [d for d in self.findChildren(QDockWidget) if d.isVisible()]
            for d in self._fs_docks:
                d.hide()
            self.menuBar().hide()
            self.statusBar().hide()
            self.showFullScreen()
        else:
            self.menuBar().show()
            self.statusBar().show()
            for d in getattr(self, "_fs_docks", []):
                d.show()
            self._fs_docks = []
            if getattr(self, "_fs_was_max", False):
                self.showMaximized()
            else:
                self.showNormal()

    def _restore_layout(self) -> bool:
        """Restore window size/position and which docks are open/where (saved on exit)."""
        w = self.cfg.get("window") or {}
        try:
            ok = self.restoreGeometry(base64.b64decode(w["geometry"]))
            ok = self.restoreState(base64.b64decode(w["state"])) and ok
            return bool(ok)
        except Exception:
            return False

    def _save_layout(self):
        self.cfg["window"] = {"geometry": base64.b64encode(bytes(self.saveGeometry())).decode("ascii"),
                              "state": base64.b64encode(bytes(self.saveState())).decode("ascii")}

    def closeEvent(self, e):
        if self.act_full.isChecked():                  # restore docks/geometry so the saved layout is the normal one
            self.act_full.setChecked(False)
        if not self.persist_device:                    # test launches (--sim) must not overwrite saved settings
            self.rx.detach()
            super().closeEvent(e)
            return
        running = bool(self.rx.running)
        self._save_layout()
        c = self.cfg
        c.update({"freq": self.freq, "mode": self.mode, "sample_rate": int(self.cmb_rate.currentData()),
                  "gr": self.sl_gr.value(), "lna": self.sl_lna.value(), "volume": self.sl_vol.value() / 100,
                  "omnirig": {"enabled": self.chk_rig.isChecked(), "rig": self.cmb_rig.currentIndex() + 1,
                              "follow": self.chk_rig_follow.isChecked(), "control": self.chk_rig_ctl.isChecked()},
                  "region": self.plan, "license": self.license, "lock_tuning": self.lock_tuning, "cw_pitch": self.sp_pitch.value(), "cal_db": self.sp_cal.value(),
                  "dx": {"hide_us": self.chk_dx_us.isChecked(), "band_only": self.chk_dx_band.isChecked()}, "split": self.sp_split.value(), "autoscale_band": self.chk_autoscale.isChecked(), "focus": dict(self.focus), "ref_db": self.sp_ref.value(), "range_db": self.sp_range.value(), "base_frac": self.pan.base_frac, "wf_off": list(self.pan.wf_off), "noise_clip_db": self.sl_clip.value(),
                  "fft_size": self.cmb_fft.currentData(), "avg_mode": self.cmb_avg.currentData(), "avg_n": self.sl_avg.value(), "agc": self.cmb_agc.currentText(), "agc_target_db": self.sl_agct.value(), "wf_palette": self.cmb_pal.currentText(), "trace_color": self.cmb_trace.currentText(), "theme": self.theme_mode, "rec_dir": self.cfg.get("rec_dir", ""), "trace_smooth": self.sl_smooth.value(),
                  "ai_nr": {"enabled": self.chk_ai.isChecked(), "strength": self.sl_ai.value(), "model": self.cmb_ai.currentText(),
                            "auto_level": self.chk_ai_lvl.isChecked()},
                  "device": getattr(self, "_missing_dev", None) or self.cmb_dev.currentData() or "", "ui": self._collect_ui()})
        c["was_running"] = running
        try:
            config.save(c)
        except Exception:
            pass
        self.rx.detach()
        super().closeEvent(e)

"""Spectrum + band-plan strip + waterfall, built on pyqtgraph."""
from __future__ import annotations
import math, time
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal, QObject, QRectF, QTimer
from PySide6.QtGui import QColor, QBrush, QPen, QPainter
from PySide6.QtWidgets import QWidget, QVBoxLayout, QGraphicsRectItem, QFrame

from ..ham import bands, licenses
from . import theme as _theme

pg.setConfigOptions(imageAxisOrder="row-major", antialias=False, background="#0a0e13", foreground="#9fb3c8")

WF_ROWS = 320
WF_COLS = 2048


PALETTES = {
    # name: color stops (position 0..1, (r, g, b)), weakest signal first
    "Classic": [(0.0, (0, 0, 0)), (0.12, (0, 0, 90)), (0.30, (0, 60, 220)), (0.48, (0, 200, 220)),
                (0.62, (40, 220, 60)), (0.78, (240, 240, 0)), (0.90, (255, 90, 0)), (1.0, (255, 255, 255))],
    "Viridis": [(0.0, (68, 1, 84)), (0.125, (71, 44, 122)), (0.25, (59, 81, 139)), (0.375, (44, 113, 142)),
                (0.5, (33, 144, 141)), (0.625, (39, 173, 129)), (0.75, (92, 200, 99)), (0.875, (170, 220, 50)),
                (1.0, (253, 231, 37))],
    "Inferno": [(0.0, (0, 0, 4)), (0.125, (31, 12, 72)), (0.25, (85, 15, 109)), (0.375, (136, 34, 106)),
                (0.5, (186, 54, 85)), (0.625, (227, 89, 51)), (0.75, (249, 140, 10)), (0.875, (249, 201, 50)),
                (1.0, (252, 255, 164))],
    "Ice": [(0.0, (0, 0, 0)), (0.25, (0, 10, 70)), (0.5, (0, 90, 200)), (0.75, (110, 215, 255)), (1.0, (255, 255, 255))],
    "Amber": [(0.0, (0, 0, 0)), (0.25, (60, 20, 0)), (0.5, (170, 75, 0)), (0.75, (255, 170, 40)), (1.0, (255, 240, 190))],
    "Grayscale": [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))],
    # green phosphor "digital rain": black, deep green, bright green, then a white-green glow for the strongest
    "Matrix": [(0.0, (0, 0, 0)), (0.18, (0, 22, 4)), (0.4, (0, 90, 20)), (0.62, (0, 190, 50)),
               (0.82, (40, 255, 90)), (0.93, (170, 255, 190)), (1.0, (235, 255, 240))],
}
PALETTE_NAMES = list(PALETTES)

# spectrum trace colors: name -> (color on dark themes, color on light themes)
TRACE_COLORS = {
    "Cyan": ((79, 209, 255), (10, 98, 166)),
    "Green": ((90, 235, 120), (20, 130, 50)),
    "Amber": ((255, 190, 60), (190, 105, 0)),
    "Magenta": ((255, 120, 230), (160, 30, 140)),
    "Red": ((255, 105, 100), (190, 30, 30)),
    "White": ((235, 240, 245), (50, 60, 70)),
}
TRACE_NAMES = list(TRACE_COLORS)


def make_lut(name="Classic"):
    pts = PALETTES.get(name, PALETTES["Classic"])
    xs = [p[0] for p in pts]
    lut = np.zeros((256, 3), np.uint8)
    for c in range(3):
        lut[:, c] = np.interp(np.linspace(0, 1, 256), xs, [p[1][c] for p in pts])
    return lut


class FreqAxis(pg.AxisItem):
    def tickStrings(self, values, scale, spacing):
        if not len(values):
            return []
        dec = max(0, min(6, int(math.ceil(-math.log10(max(spacing, 1) / 1e6)))))
        return [("%.*f" % (dec, v / 1e6)) for v in values]


class HamViewBox(pg.ViewBox):
    """Left-drag pans the view, wheel tunes; clicks are handled by the panadapter."""

    def __init__(self, owner, *a, **k):
        super().__init__(*a, **k)
        self.owner = owner
        self.setMouseEnabled(False, False)
        self.setMenuEnabled(False)

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
            w = self.width() or 1
            xr = self.viewRange()[0]
            dx = (ev.pos().x() - ev.lastPos().x()) * (xr[1] - xr[0]) / w
            self.owner.panRequested.emit(-dx)
        else:
            ev.ignore()

    def wheelEvent(self, ev, axis=None):
        d = ev.delta() if hasattr(ev, "delta") else 0
        mods = ev.modifiers() if hasattr(ev, "modifiers") else Qt.KeyboardModifier.NoModifier
        self.owner.wheelRequested.emit(1 if d > 0 else -1, bool(mods & Qt.KeyboardModifier.ControlModifier))
        ev.accept()


class BaseHandle(QWidget):
    """Narrow vertical control beside the spectrum.  Its handle sits at the height where the average
    noise floor is held on the display; drag it to move the floor up or down."""
    fracChanged = Signal(float)             # 0 = bottom of the scope, 1 = top

    LO, HI = 0.02, 0.95

    def __init__(self, parent=None, color=(79, 209, 255), tip=None, lo=None, hi=None):
        super().__init__(parent)
        self.frac = None
        self.color = color
        if lo is not None:
            self.LO = lo
        if hi is not None:
            self.HI = hi
        self.setFixedWidth(14)
        self.setCursor(Qt.SizeVerCursor)
        self.setToolTip(tip or "Noise floor height: the average base of the spectrum stays at the handle.\n"
                        "Drag up to raise it on the display, down to lower it.")

    def set_frac(self, f):
        self.frac = f
        self.update()

    def _from_y(self, y):
        h = max(self.height(), 1)
        self.fracChanged.emit(min(self.HI, max(self.LO, 1.0 - y / h)))

    def mousePressEvent(self, e):
        self._from_y(e.position().y())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._from_y(e.position().y())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(120, 140, 170, 90))
        p.drawRoundedRect(6, 0, 2, self.height(), 1, 1)
        if self.frac is not None:
            y = (1.0 - self.frac) * self.height()
            p.setBrush(QColor(*self.color, 230))
            p.drawRoundedRect(1, int(y) - 5, 12, 10, 3, 3)


class Panadapter(QWidget):
    tuneRequested = Signal(float)           # absolute Hz
    panRequested = Signal(float)            # delta Hz
    wheelRequested = Signal(int, bool)      # direction, ctrl held (zoom)
    passbandMoved = Signal(float)           # delta Hz applied to the tuned frequency
    passbandEdges = Signal(float, float)    # new absolute low/high edge
    hovered = Signal(float, float)          # freq, dB
    splitChanged = Signal(int)              # spectrum share of the height, percent
    baseDragged = Signal(float)             # user moved the noise-floor handle (0..1)
    wfTracked = Signal(int, int)            # waterfall min/max after following the noise floor
    levelsTracked = Signal(int, int)        # ref, range after the noise-floor tracker moved the scope

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 18, 0)       # right margin holds the base slider
        self.gl = pg.GraphicsLayoutWidget()
        lay.addWidget(self.gl)
        self.ref_db, self.range_db = -30.0, 90.0
        self.wf_min, self.wf_max = -110.0, -40.0
        self.step = 100
        self.plan = "US"
        self.license = licenses.ALL
        self.show_spots = True
        self.peak_hold = False
        self.smooth = 40                     # trace smoothing, 0..100
        self.theme = _theme.DARK
        self.palette_name = "Classic"
        self.trace_name = "Cyan"
        self._cx = None

        self.vb1 = HamViewBox(self)
        self.sp = self.gl.addPlot(row=0, col=0, viewBox=self.vb1, axisItems={"bottom": FreqAxis("bottom")})
        self.vb2 = HamViewBox(self)
        self.band = self.gl.addPlot(row=1, col=0, viewBox=self.vb2)
        self.vb3 = HamViewBox(self)
        self.wf = self.gl.addPlot(row=2, col=0, viewBox=self.vb3)
        self.split = 40                      # spectrum share of the height (percent)
        self.gl.ci.layout.setRowFixedHeight(1, 24)
        self._apply_split()
        # draggable divider just above the band strip
        self.handle = QFrame(self)
        self.handle.setCursor(Qt.SizeVerCursor)
        self.handle.setFixedHeight(6)
        self.handle.setStyleSheet("QFrame{background:rgba(120,140,170,90);border-radius:2px}"
                                  "QFrame:hover{background:rgba(79,209,255,200)}")
        self.handle.setToolTip("Drag to resize the spectrum and waterfall")
        self.handle.installEventFilter(self)
        self._dragging = False
        self.gl.ci.layout.setVerticalSpacing(0)
        # narrow handle beside the spectrum: the noise floor is held at the height you drag it to
        self.base_handle = BaseHandle(self)
        self.base_handle.fracChanged.connect(self._base_moved)
        # second handle beside the waterfall: its brightness ("gain"), independent of the RF gain
        self.wf_handle = BaseHandle(self, color=(255, 190, 70), lo=0.0, hi=1.0,
                                    tip="Waterfall gain: drag up for a brighter waterfall, down for a darker one.\n"
                                        "Independent of the RF gain.")
        self.wf_handle.fracChanged.connect(self._wf_moved)
        self.base_frac = None                       # where the noise floor is held (0 bottom .. 1 top)
        self.floor_est = None                       # slow running estimate of the average noise floor, dB
        self.locked = None                          # floor level the scale is currently pinned to
        self.wf_off = (-4.0, 40.0)                  # waterfall min/max relative to the locked noise floor
        self._wf_sent = None
        self.noise_clip_db = 0.0                    # trace below floor + this is drawn flat (transceiver-style scope)
        self._floor_t = 0.0
        self._gliding = False

        for pl in (self.sp, self.band, self.wf):
            pl.setMenuEnabled(False)
            pl.hideButtons()
            pl.getAxis("left").setWidth(52)
            pl.setContentsMargins(0, 0, 0, 0)
        self.sp.showGrid(x=True, y=True, alpha=0.18)
        self.sp.setLabel("left", "dBFS")
        self.sp.getAxis("bottom").setStyle(tickLength=-6)
        for pl in (self.band, self.wf):
            pl.hideAxis("bottom")
        self.band.getAxis("left").setStyle(showValues=False, tickLength=0)
        self.band.getAxis("left").setPen(None)
        self.wf.getAxis("left").setStyle(showValues=False)
        self.band.setYRange(0, 1, padding=0)
        self.band.setXLink(self.sp)
        self.wf.setXLink(self.sp)
        self.vb3.invertY(True)
        self.wf.setYRange(0, WF_ROWS, padding=0)
        self.sp.setDownsampling(auto=False)          # the trace is reduced to screen resolution ourselves
        self.sp.setClipToView(True)

        self.curve = pg.PlotCurveItem(pen=pg.mkPen("#4fd1ff", width=1), fillLevel=-200,
                                      brush=pg.mkBrush(30, 110, 170, 70))
        self.peak_curve = pg.PlotCurveItem(pen=pg.mkPen(255, 210, 60, 160, width=1))
        self.sp.addItem(self.curve)
        self.sp.addItem(self.peak_curve)
        self.peak_curve.setVisible(False)
        self.img = pg.ImageItem()
        self.lut = make_lut()
        self.img.setLookupTable(self.lut)
        self.wf.addItem(self.img)
        self.wfdata = None
        self.wf_geom = None
        self.wf_last = 0.0
        self.wf_interval = 1 / 15

        # tuned-frequency marker and passband regions (one per plot, kept in sync)
        self.cursors = []
        self.regions = []
        for pl in (self.sp, self.wf):
            line = pg.InfiniteLine(angle=90, pen=pg.mkPen(255, 60, 60, 220, width=1))
            reg = pg.LinearRegionItem(values=(7.0741e6, 7.0768e6), brush=pg.mkBrush(255, 255, 255, 38),
                                      pen=pg.mkPen(255, 255, 255, 140), movable=True)
            reg.setZValue(10)
            pl.addItem(reg)
            pl.addItem(line)
            reg.sigRegionChanged.connect(lambda r=reg: self._region_dragged(r))
            self.cursors.append(line)
            self.regions.append(reg)
        self.hover_line = pg.InfiniteLine(angle=90, pen=pg.mkPen(255, 255, 255, 70, style=Qt.PenStyle.DashLine))
        self.sp.addItem(self.hover_line)

        self.freq = 7.074e6
        self.pb = (self.freq + 300, self.freq + 2700)
        self._geom = None
        self._xcache = None
        self._strip_items = []
        self._strip_key = None
        self._guard = False
        self.gl.scene().sigMouseClicked.connect(self._clicked)
        self.gl.scene().sigMouseMoved.connect(self._moved)
        self.sp.setYRange(self.ref_db - self.range_db, self.ref_db, padding=0)

    # ---- configuration -----------------------------------------------------
    def set_theme(self, t):
        """Recolor the plots for a light or dark theme (t is a theme dict from gui.theme)."""
        self.theme = t
        self.gl.setBackground(t["plot_bg"])
        fg = pg.mkColor(t["plot_fg"])
        for pl in (self.sp, self.band, self.wf):
            for ax in ("left", "bottom"):
                a = pl.getAxis(ax)
                if pl is self.band and ax == "left":
                    continue                               # the band strip keeps its hidden axis
                a.setPen(fg)
                a.setTextPen(fg)
        self.sp.showGrid(x=True, y=True, alpha=t["grid"])
        tc = TRACE_COLORS[self.trace_name][1 if t["name"] == "light" else 0]
        self.curve.setPen(pg.mkPen(*tc, width=1))
        self.curve.setBrush(pg.mkBrush(*tc, t["trace_fill"][3]))
        peak = (120, 220, 255, 200) if self.trace_name == "Amber" else t["peak"]     # keep peak hold distinguishable
        self.peak_curve.setPen(pg.mkPen(*peak, width=1))
        for reg in self.regions:
            reg.setBrush(pg.mkBrush(*t["region_brush"]))
            for ln in reg.lines:
                ln.setPen(pg.mkPen(*t["region_pen"]))
        self.hover_line.setPen(pg.mkPen(*t["hover"], style=Qt.PenStyle.DashLine))
        self.handle.setStyleSheet("QFrame{background:%s;border-radius:2px}QFrame:hover{background:%s}"
                                  % (t["handle"], t["handle_hover"]))
        self._strip_key = None                              # redraw the band strip and spot markers

    def set_trace_color(self, name):
        self.trace_name = name if name in TRACE_COLORS else "Cyan"
        self.set_theme(self.theme)

    def set_palette(self, name):
        self.palette_name = name if name in PALETTES else "Classic"
        self.lut = make_lut(self.palette_name)
        self.img.setLookupTable(self.lut)

    def _apply_levels(self, ref_db, range_db):
        self.ref_db, self.range_db = ref_db, range_db
        self.sp.setYRange(ref_db - range_db, ref_db, padding=0)
        self.curve.setFillLevel(ref_db - range_db)
        self._strip_key = None

    def set_levels(self, ref_db, range_db):
        """Manual levels (spinboxes, auto-scale).  A range-only change keeps the floor where it is held;
        a new reference level re-derives where the floor sits."""
        keep = self.locked is not None and self.base_frac is not None and abs(ref_db - self.ref_db) < 1.0
        self._apply_levels(ref_db, range_db)
        if keep:
            self._hold_floor(force=True)
        elif self.locked is not None:
            self._set_frac((self._base_level() - (ref_db - range_db)) / range_db)

    def _set_frac(self, f):
        self.base_frac = min(BaseHandle.HI, max(BaseHandle.LO, f))
        self.base_handle.set_frac(self.base_frac)

    def set_base_frac(self, f):
        """Restore the saved floor height (None = take it from the current levels)."""
        if f is not None:
            self._set_frac(float(f))
            self._hold_floor(force=True)

    def _base_moved(self, f):
        self._set_frac(f)
        self._hold_floor(force=True)
        self.baseDragged.emit(self.base_frac)

    def _base_level(self):
        """dB level of the visible baseline: the locked noise floor plus the noise-clip offset."""
        return self.locked + self.noise_clip_db

    def set_noise_clip(self, db):
        self.noise_clip_db = float(db)
        self._hold_floor(force=True)             # keep the flat baseline at the handle

    def _clip_noise(self, y):
        """Flatten everything below the clip level onto the baseline (smooth knee), like a transceiver scope
        that shows signals standing up from a clean floor."""
        if self.noise_clip_db <= 0 or self.locked is None:
            return y
        c = self.locked + self.noise_clip_db
        d = y - c
        return (c + 0.5 * (d + np.sqrt(d * d + 2.25))).astype(np.float32)

    def _hold_floor(self, force=False):
        """Scroll the dB scale so the locked noise floor sits at the handle height."""
        if self.locked is None or self.base_frac is None:
            return
        bottom = self._base_level() - self.base_frac * self.range_db
        ref = round((bottom + self.range_db) * 10) / 10.0
        if force or abs(ref - self.ref_db) >= 0.1:
            self._apply_levels(ref, self.range_db)
            self.levelsTracked.emit(int(round(ref)), int(round(self.range_db)))

    def _track_floor(self, trace_db):
        """Hold the average noise floor at the handle.  The floor is measured as a robust low percentile of
        the trace, averaged over several seconds; the scale itself stays perfectly still while the floor is
        within a dead-band of its locked value, and only glides when the floor has really moved (gain change,
        new band)."""
        now = time.perf_counter()
        dt = min(max(now - self._floor_t, 0.0), 0.5) if self._floor_t else 0.0
        self._floor_t = now
        meas = float(np.percentile(trace_db, 30))
        if self.floor_est is None:
            self.floor_est = self.locked = meas
        else:
            tau = 0.3 if abs(meas - self.floor_est) > 6.0 else 4.0       # follow big moves fast, small ones slowly
            self.floor_est += (meas - self.floor_est) * (1.0 - math.exp(-dt / tau))
            err = self.floor_est - self.locked
            if abs(err) > 2.0:
                self._gliding = True
            if self._gliding:
                self.locked += err * (1.0 - math.exp(-dt / 0.6))
                if abs(self.floor_est - self.locked) < 0.4:
                    self._gliding = False
        if self.base_frac is None:
            self._set_frac((self._base_level() - (self.ref_db - self.range_db)) / self.range_db)
        self._hold_floor()
        self._follow_floor_wf()

    # -- spectrum / waterfall split ---------------------------------------
    def _apply_split(self):
        lay = self.gl.ci.layout
        lay.setRowStretchFactor(0, max(self.split, 1) * 10)
        lay.setRowStretchFactor(2, max(100 - self.split, 1) * 10)

    def set_split(self, pct, emit=False):
        self.split = int(min(85, max(15, pct)))
        self._apply_split()
        self._place_handle()
        QTimer.singleShot(30, self._place_handle)   # again once the plot layout has settled
        if emit:
            self.splitChanged.emit(self.split)

    def _place_handle(self):
        r = self.gl.geometry()
        rect = self.band.sceneBoundingRect()
        y = r.top() + int(rect.top()) - 3
        self.handle.setGeometry(r.left() + 52, y, max(r.width() - 52, 10), 6)
        self.handle.raise_()
        sp = self.vb1.sceneBoundingRect()
        self.base_handle.setGeometry(r.right() + 2, r.top() + int(sp.top()), 14, max(int(sp.height()), 40))
        self.base_handle.raise_()
        wf = self.vb3.sceneBoundingRect()
        self.wf_handle.setGeometry(r.right() + 2, r.top() + int(wf.top()), 14, max(int(wf.height()), 40))
        self.wf_handle.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._place_handle)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(50, self._place_handle)

    def eventFilter(self, obj, ev):
        if obj is self.handle:
            t = ev.type()
            if t == ev.Type.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._dragging = True
                return True
            if t == ev.Type.MouseMove and self._dragging:
                y = self.mapFromGlobal(ev.globalPosition().toPoint()).y() - self.gl.geometry().top()
                avail = max(self.gl.height() - 24, 50)
                self.set_split(round(100.0 * y / avail), emit=True)
                return True
            if t == ev.Type.MouseButtonRelease:
                self._dragging = False
                return True
        return super().eventFilter(obj, ev)

    def set_wf_levels(self, lo, hi):
        """Waterfall levels typed or auto-scaled by the user; remembered relative to the noise floor so the
        waterfall keeps its look when the floor moves (gain change, another band)."""
        self.wf_min, self.wf_max = lo, max(hi, lo + 5)
        if self.locked is not None:
            self.wf_off = (self.wf_min - self.locked, self.wf_max - self.locked)
            self._sync_wf_handle()

    def set_gpu(self, on):
        """Draw the spectrum and waterfall on the GPU (an OpenGL viewport) with anti-aliased lines.
        Returns False if OpenGL isn't available here; the display then stays on the normal CPU renderer."""
        def drop_gl_state():
            # PlotCurveItem keeps GPU buffers tied to the old viewport; a stale one makes the trace vanish
            # when the viewport is swapped, so throw it away and let it be rebuilt for the new viewport
            for c in (self.curve, self.peak_curve):
                st = getattr(c, "glstate", None)
                if st is not None:
                    try:
                        c.sigPlotChanged.disconnect(st.verticesChanged)
                    except Exception:
                        pass
                    try:
                        st.cleanup()
                    except Exception:
                        pass
                    c.glstate = None
        try:
            drop_gl_state()
            self.gl.useOpenGL(bool(on))
            drop_gl_state()
            for c in (self.curve, self.peak_curve):
                c.opts["antialias"] = bool(on)
                c.update()
            return True
        except Exception:
            try:
                self.gl.useOpenGL(False)
            except Exception:
                pass
            return False

    def set_wf_offsets(self, off):
        if off and len(off) == 2:
            self.wf_off = (float(off[0]), float(off[1]))
        self._sync_wf_handle()

    WF_LO_TOP, WF_LO_BOTTOM = -25.0, 20.0           # waterfall minimum, dB above the floor, at handle top / bottom

    def _sync_wf_handle(self):
        f = (self.WF_LO_BOTTOM - self.wf_off[0]) / (self.WF_LO_BOTTOM - self.WF_LO_TOP)
        self.wf_handle.set_frac(min(1.0, max(0.0, f)))

    def _wf_moved(self, f):
        span = max(self.wf_off[1] - self.wf_off[0], 5.0)
        lo = self.WF_LO_BOTTOM - f * (self.WF_LO_BOTTOM - self.WF_LO_TOP)
        self.wf_off = (lo, lo + span)
        self.wf_handle.set_frac(f)
        if self.locked is not None:
            self._follow_floor_wf()

    def _follow_floor_wf(self):
        lo = self.locked + self.wf_off[0]
        hi = self.locked + self.wf_off[1]
        self.wf_min, self.wf_max = lo, max(hi, lo + 5)
        key = (int(round(self.wf_min)), int(round(self.wf_max)))
        if key != self._wf_sent:
            self._wf_sent = key
            self.wfTracked.emit(*key)

    def set_plan(self, plan):
        self.plan = plan
        self._strip_key = None

    def set_license(self, cls):
        self.license = cls
        self._strip_key = None

    def clear_waterfall(self):
        if self.wfdata is not None:
            self.wfdata[:] = 0

    # ---- marker --------------------------------------------------------------
    def set_marker(self, freq, pb):
        if (freq, pb) == (self.freq, self.pb):
            return
        self.freq, self.pb = freq, pb
        self._guard = True
        for line, reg in zip(self.cursors, self.regions):
            line.setValue(freq)
            reg.setRegion(pb)
        self._guard = False

    def _region_dragged(self, reg):
        if self._guard:
            return
        a, b = reg.getRegion()
        pa, pb_ = self.pb
        if abs((b - a) - (pb_ - pa)) < 2.0:                    # whole region dragged -> retune
            self.passbandMoved.emit(a - pa)
        else:
            self.passbandEdges.emit(a, b)

    # ---- mouse -------------------------------------------------------------------
    def _which(self, scene_pos):
        for vb in (self.vb1, self.vb3, self.vb2):
            if vb.sceneBoundingRect().contains(scene_pos):
                return vb
        return None

    def _clicked(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton or ev.isAccepted() and False:
            return
        vb = self._which(ev.scenePos())
        if vb is None or vb is self.vb2:
            if vb is self.vb2:
                self._strip_click(ev)
            return
        f = vb.mapSceneToView(ev.scenePos()).x()
        st = max(self.step, 1)
        self.tuneRequested.emit(round(f / st) * st)

    def _strip_click(self, ev):
        f = self.vb2.mapSceneToView(ev.scenePos()).x()
        best = None
        for hz, label, mode in bands.SPOTS:
            if abs(hz - f) < max(self.vb2.viewRange()[0][1] - self.vb2.viewRange()[0][0], 1) * 0.004:
                best = hz
        self.tuneRequested.emit(best if best else f)

    def _moved(self, pos):
        vb = self._which(pos)
        if vb is None:
            return
        p = vb.mapSceneToView(pos)
        self.hover_line.setValue(p.x())
        self.hovered.emit(p.x(), p.y() if vb is self.vb1 else float("nan"))

    # ---- data ------------------------------------------------------------------------
    def set_spectrum(self, d):
        db, step, start = d["db"], d["step"], d["start"]
        n = len(db)
        k = max(1, -(-n // 8192))
        if k > 1:
            m = n // k * k
            db = db[:m].reshape(-1, k).max(axis=1)
            step *= k
            n = len(db)
        geom = (round(start, 1), round(step, 4), n)
        kw = max(1, -(-n // WF_COLS))                      # waterfall column pooling factor
        if geom != self._geom:
            self._geom = geom
            self._xcache = start + step * np.arange(n)
            self.sp.setXRange(self._xcache[0], self._xcache[-1], padding=0)
            nw = n // kw
            self.peak = None
            self.wfdata = np.zeros((WF_ROWS, nw), np.uint8)
            self.img.setImage(self.wfdata, autoLevels=False, levels=(0, 255))   # must precede setRect
            self.img.setRect(QRectF(self._xcache[0], 0, step * nw * kw, WF_ROWS))
            self._strip_key = None
        x = self._xcache
        cx, cdb = self._trace(d)
        self._track_floor(cdb)
        cdb = self._clip_noise(cdb)
        self.curve.setData(cx, cdb)
        if self.peak_hold:
            if getattr(self, "peak", None) is None or len(self.peak) != n:
                self.peak = db.copy()
            self.peak = np.maximum(self.peak - 0.15, db)
            self.peak_curve.setData(x, self.peak)
        self.peak_curve.setVisible(self.peak_hold)
        now = time.perf_counter()
        if now - self.wf_last >= self.wf_interval and self.wfdata is not None:
            self.wf_last = now
            wdb = db[:len(db) // kw * kw].reshape(-1, kw).max(axis=1) if kw > 1 else db
            v = (wdb - self.wf_min) / (self.wf_max - self.wf_min)
            row = (np.clip(v, 0, 1) * 255).astype(np.uint8)
            self.wfdata[1:] = self.wfdata[:-1]
            self.wfdata[0] = row
            self.img.setImage(self.wfdata, autoLevels=False, levels=(0, 255))
        self._update_strip(x[0], x[-1])

    def _trace(self, d):
        """Trace points for the spectrum curve: one point per screen pixel (power-averaged, like a
        transceiver display, rather than max-picked), then optional Gaussian smoothing."""
        dbf, step, start = d["db"], d["step"], d["start"]
        nf = len(dbf)
        px = max(int(self.vb1.width()), 400)
        k = max(1, nf // px)
        key = (round(start, 1), round(step, 4), nf, k)
        if key != getattr(self, "_cxkey", None):
            m = nf // k * k
            self._cxkey = key
            self._cm = m
            self._cx = start + step * (np.arange(0, m, k) + (k - 1) / 2.0)
        m = self._cm
        if k > 1:
            blk = dbf[:m].reshape(-1, k)
            ymax = blk.max(axis=1)                    # peak-preserving reference
            p = np.power(10.0, blk * 0.1, dtype=np.float32).mean(axis=1)
            y = 10 * np.log10(p + 1e-20)              # power-averaged: smooth, correct noise level
        else:
            ymax = y = dbf[:m]
        sig = self.smooth * 0.05                      # Gaussian sigma in trace points (0..5)
        if sig >= 0.3 and len(y) > 8:
            r = int(math.ceil(sig * 3))
            ker = np.exp(-0.5 * (np.arange(-r, r + 1) / sig) ** 2)
            ker /= ker.sum()
            ys = np.convolve(np.pad(y, r, mode="edge"), ker, mode="valid")
            # Keep real signals at full height: points that stand well above the smoothed
            # noise (more than noise fluctuation can explain) are blended back to their true value.
            e = ymax - ys
            w = np.clip((e - 8.0) / 8.0, 0.0, 1.0)
            w = w * w * (3 - 2 * w)                   # smoothstep: 0 below 8 dB, 1 above 16 dB
            y = ys + w * e
        return self._cx, y.astype(np.float32)

    def auto_scale(self, d):
        db = d["db"]
        floor = float(np.percentile(db, 8))
        top = float(np.percentile(db, 99.9))
        ref = math.ceil((top + 10) / 10) * 10
        rng = max(40, ref - (floor - 8))
        return ref, rng, floor - 3, floor + 45

    # ---- band-plan strip ---------------------------------------------------------------------
    def _update_strip(self, x0, x1):
        key = (round(x0), round(x1), self.plan, self.show_spots, round(self.ref_db), round(self.range_db), self.license)
        if key == self._strip_key:
            return
        self._strip_key = key
        for it in self._strip_items:
            it[1].removeItem(it[0])
        self._strip_items = []
        width_px = max(self.vb2.width(), 600)
        span = x1 - x0
        for b in bands.PLANS.get(self.plan, bands.US):
            for lo, hi, kind, label in b.segs:
                if hi < x0 or lo > x1:
                    continue
                c = bands.KIND_COLOR.get(kind, (120, 120, 120))
                any_ok = False
                for a, b2, ok in licenses.split(lo, hi, self.license, kind):
                    if b2 < x0 or a > x1:
                        continue
                    any_ok |= ok
                    r = QGraphicsRectItem(QRectF(max(a, x0), 0.12, min(b2, x1) - max(a, x0), 0.76))
                    r.setBrush(QBrush(QColor(*c, 170)) if ok else QBrush(QColor(70, 70, 76, 110)))
                    r.setPen(QPen(QColor(*self.theme["strip_border"]), 0))
                    self.vb2.addItem(r)
                    self._strip_items.append((r, self.vb2))
                if not any_ok:
                    continue
                if (hi - lo) / span * width_px > 7 * len(label) + 8:
                    t = pg.TextItem(label, color=(255, 255, 255), anchor=(0.5, 0.5))
                    t.setPos((max(lo, x0) + min(hi, x1)) / 2, 0.5)
                    self.vb2.addItem(t)
                    self._strip_items.append((t, self.vb2))
        if self.show_spots:
            ylo = self.ref_db - self.range_db
            for hz, label, mode in bands.SPOTS:
                if x0 < hz < x1:
                    ln = pg.InfiniteLine(pos=hz, angle=90, pen=pg.mkPen(*self.theme["spot"], 110, style=Qt.PenStyle.DotLine))
                    self.sp.addItem(ln)
                    self._strip_items.append((ln, self.sp))
                    t = pg.TextItem(label, color=self.theme["spot"], anchor=(0, 0))
                    t.setPos(hz, self.ref_db)
                    self.sp.addItem(t)
                    self._strip_items.append((t, self.sp))

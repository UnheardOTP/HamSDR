"""Custom widgets: big frequency readout, S-meter."""
from __future__ import annotations
import time
from PySide6.QtCore import Qt, Signal, QRectF, QPointF
from PySide6.QtGui import QPainter, QColor, QFont, QPen, QBrush, QLinearGradient
from PySide6.QtWidgets import QWidget, QSizePolicy

from ..ham.bands import smeter_text


class FrequencyDisplay(QWidget):
    """Click the upper/lower half of a digit (or use the wheel over it) to tune by that place value."""
    changed = Signal(float)
    NDIG = 10                               # up to 9.999.999.999 Hz

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 7074000
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self._font = QFont("Consolas", 34, QFont.Weight.Bold)
        self.hover = -1
        self.accent = QColor(120, 255, 160)
        self.setFixedWidth(self._cell_geometry()[2])

    def _cell_geometry(self):
        dw, sw = 30, 14
        x = 6
        cells = []
        for i in range(self.NDIG):
            place = self.NDIG - 1 - i
            cells.append((x, dw, place))
            x += dw
            if place % 3 == 0 and place > 0:
                x += sw
        return cells, dw, x + 6

    def set_value(self, hz):
        self.value = int(round(hz))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(8, 14, 12))
        p.setPen(QPen(QColor(50, 80, 70), 1))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 5, 5)
        p.setFont(self._font)
        cells, dw, _ = self._cell_geometry()
        s = "%0*d" % (self.NDIG, self.value)
        started = False
        for i, (x, w, place) in enumerate(cells):
            ch = s[i]
            if ch != "0":
                started = True
            if place == 0:
                started = True
            col = self.accent if started else QColor(40, 70, 55)
            if i == self.hover:
                p.fillRect(QRectF(x, 4, w, self.height() - 8), QColor(40, 70, 60))
            p.setPen(col)
            p.drawText(QRectF(x, 0, w, self.height()), Qt.AlignmentFlag.AlignCenter, ch)
            if place % 3 == 0 and place > 0:
                p.setPen(QColor(90, 140, 120))
                p.drawText(QRectF(x + w, 0, 14, self.height() - 4), Qt.AlignmentFlag.AlignCenter, ".")

    def _digit_at(self, x):
        for i, (cx, w, place) in enumerate(self._cell_geometry()[0]):
            if cx <= x < cx + w:
                return i, place
        return -1, 0

    def mouseMoveEvent(self, e):
        i, _ = self._digit_at(e.position().x())
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i, place = self._digit_at(e.position().x())
        if i < 0:
            return
        step = 10 ** place
        if e.button() == Qt.MouseButton.LeftButton:
            up = e.position().y() < self.height() / 2
            self.changed.emit(max(1000, self.value + (step if up else -step)))
        elif e.button() == Qt.MouseButton.RightButton:       # zero the digits below
            self.changed.emit(round(self.value / (step * 10)) * (step * 10) + 0)

    def wheelEvent(self, e):
        i, place = self._digit_at(e.position().x())
        if i < 0:
            return
        d = 1 if e.angleDelta().y() > 0 else -1
        self.changed.emit(max(1000, self.value + d * 10 ** place))


class SMeter(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 52)
        self.dbm = -130.0
        self.peak = -130.0
        self.peak_t = 0
        self.freq = 7e6
        self._smooth = -130.0

    def set_value(self, dbm, freq):
        a = 0.6 if dbm > self._smooth else 0.2
        self._smooth = (1 - a) * self._smooth + a * dbm
        self.dbm, self.freq = self._smooth, freq
        now = time.time()
        if self._smooth > self.peak or now - self.peak_t > 1.2:
            self.peak, self.peak_t = self._smooth, now
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(8, 14, 12))
        s9 = -73.0 if self.freq < 30e6 else -93.0
        lo, hi = s9 - 54, s9 + 60                 # S0 .. S9+60
        def xpos(dbm):
            return 8 + (w - 16) * (min(max(dbm, lo), hi) - lo) / (hi - lo)
        bar_y, bar_h = 8, 14
        p.fillRect(QRectF(8, bar_y, w - 16, bar_h), QColor(20, 30, 28))
        x9 = xpos(s9)
        v = xpos(self.dbm)
        g = QLinearGradient(8, 0, w - 8, 0)
        g.setColorAt(0, QColor(60, 200, 90)); g.setColorAt(x9 / w, QColor(230, 220, 60)); g.setColorAt(1, QColor(240, 60, 50))
        p.fillRect(QRectF(8, bar_y, v - 8, bar_h), QBrush(g))
        p.fillRect(QRectF(xpos(self.peak) - 1, bar_y, 2, bar_h), QColor(255, 255, 255))
        p.setFont(QFont("Segoe UI", 7))
        for n in range(0, 10, 2):
            x = xpos(s9 - (9 - n) * 6)
            p.setPen(QColor(150, 170, 160)); p.drawLine(QPointF(x, bar_y + bar_h), QPointF(x, bar_y + bar_h + 4))
            p.drawText(QRectF(x - 10, bar_y + bar_h + 3, 20, 12), Qt.AlignmentFlag.AlignCenter, str(n) if n else "1" if False else str(max(n, 1)))
        for db in (20, 40, 60):
            x = xpos(s9 + db)
            p.setPen(QColor(240, 120, 100)); p.drawLine(QPointF(x, bar_y + bar_h), QPointF(x, bar_y + bar_h + 4))
            p.drawText(QRectF(x - 14, bar_y + bar_h + 3, 28, 12), Qt.AlignmentFlag.AlignCenter, "+%d" % db)
        _, txt = smeter_text(self.dbm, self.freq)
        p.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
        p.setPen(QColor(120, 255, 160))
        p.drawText(QRectF(8, h - 18, w - 16, 16), Qt.AlignmentFlag.AlignLeft, txt)
        p.setPen(QColor(170, 190, 180))
        p.drawText(QRectF(8, h - 18, w - 16, 16), Qt.AlignmentFlag.AlignRight, "%.0f dBm" % self.dbm)

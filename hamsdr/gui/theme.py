"""Light / dark / system themes: Qt palette + stylesheet and the colors the spectrum display uses."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette

MODES = ["System", "Light", "Dark"]

DARK = dict(
    name="dark",
    window=(28, 32, 38), windowtext=(210, 220, 228), base=(18, 22, 27), alt=(28, 32, 38), button=(44, 50, 58),
    highlight=(40, 130, 190), highlighttext=(255, 255, 255), tipbase=(40, 44, 50), tiptext=(230, 230, 230),
    disabled=(110, 118, 126), group_border="#3a424c", group_title="#8fb8d8", dock_title="#2a3038",
    checked="#2a7fb8", dim="#8a98a6", tip_border="#555",
    plot_bg="#0a0e13", plot_fg="#9fb3c8", trace="#4fd1ff", trace_fill=(30, 110, 170, 70), peak=(255, 210, 60, 160),
    region_brush=(255, 255, 255, 38), region_pen=(255, 255, 255, 140), hover=(255, 255, 255, 70),
    spot=(255, 230, 120), strip_border=(10, 14, 19), grid=0.18,
    handle="rgba(120,140,170,90)", handle_hover="rgba(79,209,255,200)")

LIGHT = dict(
    name="light",
    window=(238, 241, 245), windowtext=(26, 32, 40), base=(255, 255, 255), alt=(232, 236, 241), button=(224, 229, 236),
    highlight=(30, 120, 190), highlighttext=(255, 255, 255), tipbase=(255, 255, 225), tiptext=(30, 30, 30),
    disabled=(150, 156, 164), group_border="#b4bdc8", group_title="#1f6196", dock_title="#d3dae3",
    checked="#2a7fb8", dim="#5b6875", tip_border="#999",
    plot_bg="#f6f8fb", plot_fg="#33404e", trace="#0a62a6", trace_fill=(30, 120, 200, 70), peak=(200, 105, 0, 210),
    region_brush=(20, 60, 120, 40), region_pen=(20, 60, 120, 160), hover=(0, 0, 0, 90),
    spot=(165, 95, 0), strip_border=(238, 241, 245), grid=0.28,
    handle="rgba(90,105,125,90)", handle_hover="rgba(30,120,190,200)")


def resolve(mode, app):
    """'System' / 'Light' / 'Dark' -> the theme dict to use."""
    if mode == "Light":
        return LIGHT
    if mode == "Dark":
        return DARK
    try:
        return LIGHT if app.styleHints().colorScheme() == Qt.ColorScheme.Light else DARK   # unknown -> dark
    except Exception:
        return DARK


def apply(app, mode):
    t = resolve(mode, app)
    app.setStyle("Fusion")
    c = QColor
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    p = QPalette()
    p.setColor(R.Window, c(*t["window"])); p.setColor(R.WindowText, c(*t["windowtext"]))
    p.setColor(R.Base, c(*t["base"])); p.setColor(R.AlternateBase, c(*t["alt"]))
    p.setColor(R.Text, c(*t["windowtext"])); p.setColor(R.Button, c(*t["button"]))
    p.setColor(R.ButtonText, c(*t["windowtext"])); p.setColor(R.Highlight, c(*t["highlight"]))
    p.setColor(R.HighlightedText, c(*t["highlighttext"])); p.setColor(R.ToolTipBase, c(*t["tipbase"]))
    p.setColor(R.ToolTipText, c(*t["tiptext"])); p.setColor(R.PlaceholderText, c(*t["disabled"]))
    p.setColor(G.Disabled, R.Text, c(*t["disabled"])); p.setColor(G.Disabled, R.ButtonText, c(*t["disabled"]))
    p.setColor(G.Disabled, R.WindowText, c(*t["disabled"]))
    app.setPalette(p)
    app.setStyleSheet("""
        QPushButton { padding: 3px 8px; }
        QPushButton:checked { background: %(checked)s; color: white; font-weight: bold; }
        QGroupBox { border: 1px solid %(group_border)s; border-radius: 4px; margin-top: 10px; padding-top: 6px; }
        QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 3px; color: %(group_title)s; }
        QDockWidget::title { background: %(dock_title)s; padding: 4px; }
        QToolTip { border: 1px solid %(tip_border)s; }
        QLabel[dim="true"] { color: %(dim)s; }
    """ % t)
    return t

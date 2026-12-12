"""HamSDR launcher:  python run_hamsdr.py [--sim] [--shot out.png]"""
import os
import sys

# Qt prints "fromIccProfile: Failed to parse description" for some monitor color profiles. Harmless.
os.environ.setdefault("QT_LOGGING_RULES", "qt.gui.icc=false")

from PySide6.QtWidgets import QApplication


def main():
    from hamsdr.gui.mainwindow import MainWindow, apply_dark
    app = QApplication(sys.argv)
    if sys.platform == "win32":                  # own taskbar identity so Windows shows our icon, not Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HamSDR.App")
        except Exception:
            pass
    apply_dark(app)
    from PySide6.QtGui import QIcon
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    icon = os.path.join(base, "assets", "hamsdr.png")
    if os.path.isfile(icon):
        app.setWindowIcon(QIcon(icon))
    w = MainWindow()
    if not w.layout_restored:
        w.resize(1500, 900)
    w.show()
    if "--sim" in sys.argv:
        w.persist_device = False          # a simulator test run must not overwrite the saved settings
        i = w.cmb_dev.findData("sim:0")
        w.cmb_dev.setCurrentIndex(i)
        w._start_device("sim:0")
    if "--shot" in sys.argv:
        from PySide6.QtCore import QTimer
        path = sys.argv[sys.argv.index("--shot") + 1]

        def shot():
            w.grab().save(path)
            w.close()
            app.quit()
        QTimer.singleShot(6000, shot)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

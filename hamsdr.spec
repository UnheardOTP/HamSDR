# PyInstaller spec for HamSDR.   Build with:  pyinstaller hamsdr.spec --noconfirm
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = collect_data_files("pyqtgraph") + collect_data_files("sounddevice") + collect_data_files("_sounddevice_data") + [("models", "models"), ("assets/hamsdr.png", "assets")]
hidden = (collect_submodules("hamsdr")
          + ["scipy.signal", "scipy.special._cdflib",
             # OmniRig rig control (only used if pywin32 is installed)
             "win32com", "win32com.client", "pythoncom", "pywintypes",
             # optional AI noise reduction
             "onnxruntime"])

a = Analysis(
    ["run_hamsdr.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtCharts"],
)
pyz = PYZ(a.pure)

# one-folder build: starts fast and is less likely to trip antivirus than a single self-extracting .exe
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="HamSDR", console=False, icon="assets/hamsdr.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="HamSDR")

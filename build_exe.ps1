# Builds dist\HamSDR\HamSDR.exe (a self-contained folder - zip it up to share).
# Usage:  .\build_exe.ps1            (add -OneFile for a single .exe)
param([switch]$OneFile)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m pip install --upgrade pyinstaller
python -m pip install -r requirements.txt

if ($OneFile) {
    python -m PyInstaller run_hamsdr.py --name HamSDR --onefile --windowed --noconfirm `
        --collect-data pyqtgraph --collect-data sounddevice --collect-data _sounddevice_data `
        --collect-submodules hamsdr --hidden-import win32com.client --hidden-import pythoncom `
        --exclude-module tkinter --exclude-module matplotlib
    Write-Host "Built dist\HamSDR.exe"
} else {
    python -m PyInstaller hamsdr.spec --noconfirm
    Write-Host "Built dist\HamSDR\HamSDR.exe"
}

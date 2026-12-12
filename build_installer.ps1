# Builds dist\installer\HamSDR-<version>-setup.exe
# Usage:  .\build_installer.ps1                  (rebuilds the app, then the installer)
#         .\build_installer.ps1 -SkipAppBuild    (package the existing dist\HamSDR)
# Needs Inno Setup 6.3+:  winget install --id JRSoftware.InnoSetup -e
param([string]$Version = "1.0.0", [switch]$SkipAppBuild)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Find the compiler first, so a missing Inno Setup fails before the slow app build.
$iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("${env:ProgramFiles(x86)}", $env:ProgramFiles, "$env:LOCALAPPDATA\Programs") |
        ForEach-Object { "$_\Inno Setup 6\ISCC.exe" } |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup 6 not found. Install it with: winget install --id JRSoftware.InnoSetup -e" }

if (-not $SkipAppBuild) {
    & "$PSScriptRoot\build_exe.ps1"
    if ($LASTEXITCODE -ne 0) { throw "App build failed" }
}
if (-not (Test-Path "dist\HamSDR\HamSDR.exe")) { throw "dist\HamSDR\HamSDR.exe is missing - run without -SkipAppBuild" }

& $iscc "/DAppVersion=$Version" installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Built dist\installer\HamSDR-$Version-setup.exe"

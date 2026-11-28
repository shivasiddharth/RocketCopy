# Builds dist\RocketCopy.exe: one file, no installer, no Python needed on the
# target PC. Installs PyInstaller into a private build environment (build\venv)
# so nothing is added to your normal Python.
#
#   powershell -ExecutionPolicy Bypass -File build.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venv = "build\venv"
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    python -m venv $venv
}
& "$venv\Scripts\python.exe" -m pip install --quiet --upgrade "pyinstaller>=6,<7"

# Full paths: with --specpath, PyInstaller resolves relative paths against the
# spec folder (build\), not this folder.
$icon = Join-Path $PSScriptRoot "rocketcopy\assets\app.ico"
& "$venv\Scripts\python.exe" -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name RocketCopy `
    --icon $icon `
    --add-data "$icon;rocketcopy\assets" `
    --distpath dist --workpath build\pyinstaller --specpath build `
    (Join-Path $PSScriptRoot "RocketCopy.pyw")

if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$exe = Get-Item dist\RocketCopy.exe
"Built {0} ({1:N1} MB)" -f $exe.FullName, ($exe.Length / 1MB)

# Builds dist\ParaCopy.exe: one file, no installer, no Python needed on the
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

& "$venv\Scripts\python.exe" -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name ParaCopy `
    --icon paracopy\assets\app.ico `
    --add-data "paracopy\assets\app.ico;paracopy\assets" `
    --distpath dist --workpath build\pyinstaller --specpath build `
    ParaCopy.pyw

if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$exe = Get-Item dist\ParaCopy.exe
"Built {0} ({1:N1} MB)" -f $exe.FullName, ($exe.Length / 1MB)

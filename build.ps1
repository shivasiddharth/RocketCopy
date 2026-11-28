# Builds, into dist\:
#   RocketCopy.exe                   the app: one file, runs without installing
#   RocketCopy-Setup-<version>.exe   installs it for the current user, with
#                                    Start menu shortcut, Explorer right-click
#                                    entries and an Uninstall entry in Settings
# No Python is needed on the PCs that run them. PyInstaller is installed into
# a private build environment (build\venv), so your normal Python is untouched.
#
#   powershell -ExecutionPolicy Bypass -File build.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venv = "build\venv"
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    python -m venv $venv
}
& "$venv\Scripts\python.exe" -m pip install --quiet --upgrade "pyinstaller>=6,<7"
$version = (& "$venv\Scripts\python.exe" -c "import rocketcopy; print(rocketcopy.__version__)").Trim()

# Full paths: with --specpath, PyInstaller resolves relative paths against the
# spec folder (build\), not this folder.
$assets = Join-Path $PSScriptRoot "rocketcopy\assets"
$icon = Join-Path $assets "app.ico"

function Build-Exe($name, $script, $description, $extra) {
    # Version details (Properties > Details, Task Manager, notifications).
    $versionFile = Join-Path $PSScriptRoot "build\version-$name.txt"
    & "$venv\Scripts\python.exe" tools\version_info.py $versionFile $description "$name.exe"
    & "$venv\Scripts\python.exe" -m PyInstaller `
        --noconfirm --clean --onefile --windowed `
        --name $name `
        --icon $icon `
        --version-file $versionFile `
        --add-data "$assets;rocketcopy\assets" `
        @extra `
        --distpath dist --workpath "build\pyinstaller\$name" --specpath build `
        (Join-Path $PSScriptRoot $script)
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed for $name" }
}

Build-Exe "RocketCopy" "RocketCopy.pyw" "RocketCopy" @()
$app = Join-Path $PSScriptRoot "dist\RocketCopy.exe"
Build-Exe "RocketCopy-Setup-$version" "RocketCopy-Setup.pyw" "RocketCopy Setup" @("--add-data", "$app;payload")

foreach ($f in @("dist\RocketCopy.exe", "dist\RocketCopy-Setup-$version.exe")) {
    $exe = Get-Item $f
    "Built {0} ({1:N1} MB)" -f $exe.FullName, ($exe.Length / 1MB)
}

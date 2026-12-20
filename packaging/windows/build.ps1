# Builds a wheel into dist\ on Windows. Does not install anything.
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Optional single-folder app (needs PyInstaller, which this script does not install):
#   powershell -File packaging\windows\build.ps1 -Bundle
# Signing is a separate, manual step with your own certificate (signtool sign /a dist\mickey\mickey.exe).
param([switch]$Bundle)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")
$pkg = (Select-String -Path mickey\__init__.py -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
$toml = (Select-String -Path pyproject.toml -Pattern '^version = "([^"]+)"').Matches[0].Groups[1].Value
if ($pkg -ne $toml) { throw "version mismatch: mickey\__init__.py $pkg vs pyproject.toml $toml" }
Write-Host "building mickey $pkg"
Remove-Item -Recurse -Force dist, build -ErrorAction SilentlyContinue
python -m pip wheel --no-deps --no-build-isolation -w dist .
if ($Bundle) {
  if (-not (Get-Command pyinstaller -ErrorAction SilentlyContinue)) { throw "PyInstaller not found; install it yourself first." }
  pyinstaller --noconfirm --name mickey --windowed --collect-submodules mickey --collect-data mickey packaging\windows\launcher.py
}
Get-ChildItem dist

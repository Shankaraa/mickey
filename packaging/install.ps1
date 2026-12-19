# Mickey's one-line installer for Windows (PowerShell 5.1 or 7, Python 3.10+):
#
#   irm https://github.com/Shankaraa/mickey/releases/latest/download/install.ps1 | iex
#
# What it does, and nothing more:
#   1. Downloads SHA256SUMS and the wheel from the same release.
#   2. Checks the wheel's SHA-256 against SHA256SUMS, and stops if it doesn't match.
#   3. Installs it (with the Windows extras) into its own virtual environment in %LOCALAPPDATA%\mickey-app.
#   4. Puts a `mickey` command in %LOCALAPPDATA%\mickey-app\bin and adds that folder to *your* PATH.
# No administrator rights, nothing outside those places.
#
# Settings (all optional, as environment variables): MICKEY_RELEASE_URL, MICKEY_INSTALL_DIR, MICKEY_EXTRAS
# (default "windows"; for example "windows,voice,ocr"), MICKEY_PYTHON, MICKEY_NO_PATH=1 (don't touch PATH).
# Uninstall: remove the %LOCALAPPDATA%\mickey-app folder and its bin entry from your PATH.
$ErrorActionPreference = "Stop"

function Fail($msg) { Write-Host "mickey install: $msg" -ForegroundColor Red; throw $msg }

$ReleaseUrl = if ($env:MICKEY_RELEASE_URL) { $env:MICKEY_RELEASE_URL } else { "https://github.com/Shankaraa/mickey/releases/latest/download" }
$InstallDir = if ($env:MICKEY_INSTALL_DIR) { $env:MICKEY_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA "mickey-app" }
$Extras = if ($null -ne $env:MICKEY_EXTRAS) { $env:MICKEY_EXTRAS } else { "windows" }

# --- Python 3.10+
$Py = $null
$PyArgs = @()
if ($env:MICKEY_PYTHON) { $Py = $env:MICKEY_PYTHON }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $Py = "py"; $PyArgs = @("-3") }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $Py = "python" }
if (-not $Py) { Fail "Python 3.10 or newer is needed. Install it from python.org (tick 'Add to PATH'), then run this again." }
& $Py @PyArgs -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) { Fail "Python 3.10 or newer is needed." }

# --- download and verify
$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("mickey-install-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $Tmp | Out-Null
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $web = New-Object System.Net.WebClient
    Write-Host "Downloading Mickey from $ReleaseUrl"
    $sums = Join-Path $Tmp "SHA256SUMS"
    try { $web.DownloadFile("$ReleaseUrl/SHA256SUMS", $sums) } catch { Fail "couldn't download SHA256SUMS from $ReleaseUrl" }
    $line = Get-Content $sums | Where-Object { $_ -match '^[0-9a-f]{64}\s+\*?(mickey_ai-\S+-py3-none-any\.whl)$' } | Select-Object -First 1
    if (-not $line) { Fail "the release has no Mickey wheel listed in SHA256SUMS" }
    $null = $line -match '^([0-9a-f]{64})\s+\*?(\S+)$'
    $want, $wheel = $Matches[1], $Matches[2]
    $wheelPath = Join-Path $Tmp $wheel
    try { $web.DownloadFile("$ReleaseUrl/$wheel", $wheelPath) } catch { Fail "couldn't download $wheel" }
    $got = (Get-FileHash -Algorithm SHA256 $wheelPath).Hash.ToLower()
    if ($got -ne $want) { Fail "checksum mismatch for $wheel (expected $want, got $got). Nothing was installed." }
    Write-Host "Checksum OK: $wheel"

    # --- install into its own venv
    $venv = Join-Path $InstallDir "venv"
    & $Py @PyArgs -m venv $venv
    if ($LASTEXITCODE -ne 0) { Fail "couldn't create a virtual environment in $InstallDir" }
    $vpy = Join-Path $venv "Scripts\python.exe"
    $spec = if ($Extras) { "$wheelPath[$Extras]" } else { $wheelPath }
    & $vpy -m pip install --quiet --disable-pip-version-check $spec
    if ($LASTEXITCODE -ne 0) { Fail "pip couldn't install $wheel" }

    # --- a `mickey` command on the user's PATH
    $bin = Join-Path $InstallDir "bin"
    New-Item -ItemType Directory -Force $bin | Out-Null
    $exe = Join-Path $venv "Scripts\mickey.exe"
    Set-Content -Path (Join-Path $bin "mickey.cmd") -Value "@echo off`r`n`"$exe`" %*" -Encoding ASCII
    if ($env:MICKEY_NO_PATH -ne "1") {
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if (-not (($userPath -split ";") -contains $bin)) {
            [Environment]::SetEnvironmentVariable("Path", (($userPath.TrimEnd(";"), $bin) -join ";").TrimStart(";"), "User")
            Write-Host "Added $bin to your PATH (open a new terminal to use it)."
        }
    }
    $version = & $exe --version
    Write-Host "Installed $version into $InstallDir"
    Write-Host "Next: run 'mickey setup'. It asks which model to use, says what leaves your computer, and tries a dry run that clicks nothing."
}
finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

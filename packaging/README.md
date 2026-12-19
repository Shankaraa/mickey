# Packaging

## One-line install (from a release)

```bash
# Linux (Python 3.10+, no sudo)
curl -fsSL https://github.com/Shankaraa/mickey/releases/latest/download/install.sh | sh
```

```powershell
# Windows (PowerShell, Python 3.10+, no administrator rights)
irm https://github.com/Shankaraa/mickey/releases/latest/download/install.ps1 | iex
```

Both download `SHA256SUMS` and the wheel from the same release, **refuse to install if the wheel's SHA-256 doesn't
match**, install into their own virtual environment (`~/.local/share/mickey-app`, `%LOCALAPPDATA%\mickey-app`) and add a
`mickey` command for your user only. Then run `mickey setup`. They work once the first release is tagged; before that,
install from source (below). CI runs both against a locally built release on every change, including a tampered wheel
that must be refused.

Settings: `MICKEY_EXTRAS` (e.g. `voice,ocr`), `MICKEY_INSTALL_DIR`, `MICKEY_RELEASE_URL`, `MICKEY_PYTHON`; on Windows
`MICKEY_NO_PATH=1` leaves your PATH alone.

## Releases

Pushing a `v*` tag runs `.github/workflows/release.yml`: it checks the tag matches the version in the code, builds the
wheel and sdist, writes `SHA256SUMS`, signs build provenance for every file, and opens a **draft** release. Nobody's
machine gets anything until a maintainer reads the draft and publishes it. Anyone can check a download came from this
repository's workflow:

```bash
gh attestation verify mickey_ai-0.1.0-py3-none-any.whl --repo Shankaraa/mickey
```

## Building it yourself

Build scripts only. None of them installs software or changes the system; installing the result is your call.

| Platform | Command | Output |
|----------|---------|--------|
| Linux | `packaging/linux/build.sh` | `dist/mickey_ai-<version>-py3-none-any.whl` (+ sdist if `build` is available) |
| Windows | `packaging\windows\build.ps1` | wheel in `dist\`; `-Bundle` adds a single-folder app via PyInstaller |

Both scripts refuse to build when `mickey/__init__.py` and `pyproject.toml` disagree on the version
(a unit test checks the same thing).

After building, per user:

- Linux: `pipx install dist/mickey_ai-*.whl`, then copy `linux/mickey.desktop` to `~/.local/share/applications/`.
  Run `mickey doctor --setup-hotkey` for the shortcut on GNOME/Wayland.
- Windows: `pip install --user dist\mickey_ai-*.whl` (add `[windows]` extras for UI Automation), or run the bundled
  `dist\mickey\mickey.exe`.

Not done yet (needs certificates or accounts): an Authenticode-signed Windows installer, a Linux AppImage, auto-update,
store listings. The provenance attestation above is signed today; it proves where a file was built, not who published it.

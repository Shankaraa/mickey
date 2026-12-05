# Packaging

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

Not done here (needs your accounts or certificates): code signing, notarisation, auto-update, store listings.

#!/usr/bin/env bash
# Builds a wheel and an sdist into dist/. Does not install anything and does not touch the system.
#   packaging/linux/build.sh            # wheel + sdist (needs the `build` package; falls back to pip wheel)
# Installing for one user afterwards (your choice, not done here):
#   pipx install dist/mickey_ai-*.whl   # or: pip install --user dist/mickey_ai-*.whl
#   install -Dm644 packaging/linux/mickey.desktop ~/.local/share/applications/mickey.desktop
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 - <<'PY'
import re, sys, pathlib
v_pkg = re.search(r'__version__ = "([^"]+)"', pathlib.Path("mickey/__init__.py").read_text()).group(1)
v_toml = re.search(r'^version = "([^"]+)"', pathlib.Path("pyproject.toml").read_text(), re.M).group(1)
if v_pkg != v_toml:
    sys.exit(f"version mismatch: mickey/__init__.py {v_pkg} vs pyproject.toml {v_toml}")
print(f"building mickey {v_pkg}")
PY
rm -rf dist build ./*.egg-info
if python3 -c "import build" 2>/dev/null; then
  python3 -m build --outdir dist .
else
  python3 -m pip wheel --no-deps --no-build-isolation -w dist .
fi
ls -l dist

#!/usr/bin/env bash
# mickey dev environment setup (Linux / macOS). Safe to re-run.
#   ./setup.sh            # core + OCR + dev checks
#   ./setup.sh --minimal  # core only (numpy, Pillow)
#   ./setup.sh --no-test  # skip running the test suite
set -euo pipefail
cd "$(dirname "$0")"

MINIMAL=0; RUN_TESTS=1
for a in "$@"; do
  case "$a" in
    --minimal) MINIMAL=1 ;;
    --no-test) RUN_TESTS=0 ;;
    -h|--help) sed -n 2,5p "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

# 1. Python >= 3.10
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3,10))' \
  || { echo "Python >= 3.10 required" >&2; exit 1; }

# 2. Virtualenv
[ -d .venv ] || "$PY" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install -q --upgrade pip

# 3. Install mickey (editable)
pip install -e .
if [ "$MINIMAL" = 0 ]; then
  # Optional extras: failures here are non-fatal (rapidocr has no wheels for Python 3.13+).
  pip install "rapidocr-onnxruntime>=1.3" || echo "warn: OCR not installed (needs Python <=3.12); mickey falls back to tesseract/off"
  pip install "scipy>=1.10" || echo "warn: scipy not installed"
fi

# 4. Optional Linux system libs (tkinter overlay, AT-SPI bridge). Only prints hints; never uses sudo.
if [ "$(uname -s)" = "Linux" ]; then
  python -c "import tkinter" 2>/dev/null \
    || echo "hint: overlay UI needs tkinter ->  sudo apt install python3-tk"
  python -c "import gi" 2>/dev/null \
    || echo "hint: AT-SPI (real desktop) needs PyGObject ->  sudo apt install python3-gi gir1.2-atspi-2.0"
fi
if [ "$(uname -s)" = "Darwin" ]; then
  python -c "import tkinter" 2>/dev/null \
    || echo "hint: overlay UI needs Tk ->  use python.org Python, or: brew install python-tk"
  echo "hint: macOS needs Screen Recording + Accessibility for the app you launch mickey from."
  echo "      Run: python -m mickey doctor --setup-permissions"
fi

# 5. Local config: use the simulated desktop by default (no real clicks)
mkdir -p "${MICKEY_HOME:-$HOME/.mickey}"
cat > .env.example <<'ENV'
# source this file (or export these) before running mickey
export MICKEY_PLATFORM=fake        # fake = simulated desktop; unset for real Windows/Linux/macOS
# export MICKEY_HOME=$HOME/.mickey # data dir
# export MICKEY_LLM_BASE_URL=http://localhost:8080/v1   # any OpenAI-compatible endpoint
# export MICKEY_LLM_MODEL=your-model
# export MICKEY_DECIDE_BASE_URL=...  MICKEY_DECIDE_MODEL=...   # optional logits backend
# export MICKEY_UINPUT=1           # Linux/Wayland clicks (user in 'input' group)
# export MICKEY_XWAYLAND=1
# export MICKEY_DEBUG=1
ENV

# 6. Sanity check
if [ "$RUN_TESTS" = 1 ]; then
  MICKEY_PLATFORM=fake python -m unittest discover -s tests -t .
fi

echo
echo "Done. Next:"
echo "  source .venv/bin/activate && source .env.example"
echo "  mickey --help"

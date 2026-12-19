#!/bin/sh
# Mickey's one-line installer for Linux (and any POSIX system with Python 3.10+):
#
#   curl -fsSL https://github.com/Shankaraa/mickey/releases/latest/download/install.sh | sh
#
# What it does, and nothing more:
#   1. Downloads SHA256SUMS and the wheel from the same release.
#   2. Checks the wheel's SHA-256 against SHA256SUMS, and stops if it doesn't match.
#   3. Installs it into its own virtual environment ($MICKEY_INSTALL_DIR, default ~/.local/share/mickey-app).
#   4. Links `mickey` into ~/.local/bin. No sudo, no system packages, no changes outside those two places.
#
# Settings (all optional): MICKEY_RELEASE_URL (where the release files are), MICKEY_INSTALL_DIR, MICKEY_BIN_DIR,
# MICKEY_EXTRAS (for example "voice,ocr"), MICKEY_PYTHON (the interpreter to use).
# Uninstall: rm -rf ~/.local/share/mickey-app ~/.local/bin/mickey
set -eu

RELEASE_URL="${MICKEY_RELEASE_URL:-https://github.com/Shankaraa/mickey/releases/latest/download}"
INSTALL_DIR="${MICKEY_INSTALL_DIR:-$HOME/.local/share/mickey-app}"
BIN_DIR="${MICKEY_BIN_DIR:-$HOME/.local/bin}"
EXTRAS="${MICKEY_EXTRAS:-}"

say() { printf '%s\n' "$*"; }
fail() { printf 'mickey install: %s\n' "$*" >&2; exit 1; }

PY="${MICKEY_PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
fi
[ -n "$PY" ] || fail "Python 3.10 or newer is needed. Install it from your package manager, then run this again."
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || fail "Python 3.10 or newer is needed ($("$PY" -V 2>&1) found)."
"$PY" -c 'import venv' 2>/dev/null || fail "Python's venv module is missing. On Debian/Ubuntu: sudo apt install python3-venv"

if command -v curl >/dev/null 2>&1; then
  fetch() { curl -fsSL "$1" -o "$2"; }
elif command -v wget >/dev/null 2>&1; then
  fetch() { wget -q "$1" -O "$2"; }
else
  fail "curl or wget is needed to download Mickey."
fi

if command -v sha256sum >/dev/null 2>&1; then
  sha() { sha256sum "$1" | cut -d' ' -f1; }
elif command -v shasum >/dev/null 2>&1; then
  sha() { shasum -a 256 "$1" | cut -d' ' -f1; }
else
  sha() { "$PY" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; }
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT INT TERM

say "Downloading Mickey from $RELEASE_URL"
fetch "$RELEASE_URL/SHA256SUMS" "$TMP/SHA256SUMS" || fail "couldn't download SHA256SUMS from $RELEASE_URL"
WHEEL="$(sed -n 's/^[0-9a-f]\{64\}[ *]*\(mickey_ai-[^ ]*-py3-none-any\.whl\)$/\1/p' "$TMP/SHA256SUMS" | head -n 1)"
[ -n "$WHEEL" ] || fail "the release has no Mickey wheel listed in SHA256SUMS"
WANT="$(grep " [*]*$WHEEL\$" "$TMP/SHA256SUMS" | cut -d' ' -f1)"
fetch "$RELEASE_URL/$WHEEL" "$TMP/$WHEEL" || fail "couldn't download $WHEEL"
GOT="$(sha "$TMP/$WHEEL")"
if [ "$GOT" != "$WANT" ]; then
  fail "checksum mismatch for $WHEEL (expected $WANT, got $GOT). Nothing was installed."
fi
say "Checksum OK: $WHEEL"

"$PY" -m venv "$INSTALL_DIR/venv" || fail "couldn't create a virtual environment in $INSTALL_DIR"
SPEC="$TMP/$WHEEL"
[ -n "$EXTRAS" ] && SPEC="$SPEC[$EXTRAS]"
"$INSTALL_DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check "$SPEC" \
  || fail "pip couldn't install $WHEEL"

mkdir -p "$BIN_DIR"
ln -sf "$INSTALL_DIR/venv/bin/mickey" "$BIN_DIR/mickey"
say "Installed $("$INSTALL_DIR/venv/bin/mickey" --version) into $INSTALL_DIR"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) say "Add $BIN_DIR to your PATH to run \`mickey\` from anywhere (for example in ~/.profile)." ;;
esac
say "Next: run \`mickey setup\`. It asks which model to use, says what leaves your computer, and tries a dry run that clicks nothing."

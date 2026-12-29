# Mickey + NVIDIA NOCA

[NOCA](https://github.com/NVIDIA/NOCA) (NVIDIA Open Computer Agent, Apache-2.0) ships a standalone **computer
controller**: a small local HTTPS service that takes screenshots, reads the accessibility tree and sends mouse and
keyboard input. Mickey can use it as its hands.

**Status:** 🧪 experimental and opt-in. Mickey's own Windows input stays the default. Tested on Windows 11 with
NOCA v0.0.1.

## Why use it

- **Mickey won't click on a screen that has changed.** Before each action, Mickey takes a fresh look through NOCA, and
  NOCA refuses the action if that look is stale, if another window covers the target, or if focus moved.
- **Every action reports what really happened.** NOCA separates "admitted", "dispatched", "refused" and "unknown", and
  Mickey treats anything other than "dispatched" as a failure instead of guessing.
- **A shared, well-tested input layer.** NOCA's controller handles held keys and buttons, cleanup, and multi-display
  geometry.

## What stays Mickey's own

| Through NOCA | Mickey's own code |
| --- | --- |
| click, double/right click, scroll, drag | hotkeys, kill switch, mouse lock (you stay in charge) |
| typing, key combos | drawing strokes (a held stroke can't span NOCA batches) |
| (opt-in) pressing buttons through UI Automation | screenshots and the accessibility tree that Mickey's memory is built on |
| | passwords and other secret text, typed key by key so they never leave the process |

Mickey only talks to NOCA over HTTP. No NOCA code is copied into this repo.

## Setup (Windows)

1. Download `noca-controllers-windows-<version>.zip` and `controller-checksums.txt` from the
   [NOCA releases](https://github.com/NVIDIA/NOCA/releases). Check the zip's SHA-256 against the checksum file, then
   unzip it into a folder of its own.

2. Create a local certificate and token (once). In **Git Bash**, which ships OpenSSL:

   ```bash
   C=~/.mickey/noca-creds; mkdir -p $C && cd $C
   MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:3072 -noenc -sha256 -days 30 \
     -keyout server-key.pem -out server-cert.pem -subj '/CN=localhost' \
     -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
     -addext 'basicConstraints=critical,CA:FALSE' -addext 'extendedKeyUsage=serverAuth'
   python -c "import secrets;open('service-auth-token','w').write(secrets.token_urlsafe(32)+'\n')"
   ```

   The certificate lasts 30 days; run this again when it expires.

3. Start the computer controller, **bound to localhost only**, from PowerShell in the unzipped folder:

   ```powershell
   $c="$env:USERPROFILE\.mickey\noca-creds"
   $env:NOCA_SERVICE_TLS_CERT_FILE="$c\server-cert.pem"; $env:NOCA_SERVICE_TLS_KEY_FILE="$c\server-key.pem"
   $env:NOCA_SERVICE_AUTH_TOKEN_FILE="$c\service-auth-token"; $env:NOCA_SERVICE_AUTH_PUBLIC_DOCS="false"
   $env:COMPUTER_INTERACTION_HOST="127.0.0.1"
   .\computer_controller.exe
   ```

   NOCA's default host is `0.0.0.0` (every network interface). Keep `127.0.0.1` unless you mean to control this PC
   from another machine.

4. Run Mickey with the NOCA backend:

   ```powershell
   $env:MICKEY_PLATFORM="noca"
   mickey
   ```

   Or set `"platform": "noca"` in Mickey's config file.

## Settings

| Variable | Default | What it does |
| --- | --- | --- |
| `MICKEY_NOCA_URL` | `https://127.0.0.1:8000` | Where the computer controller listens |
| `MICKEY_NOCA_TOKEN_FILE` | `~/.mickey/noca-creds/service-auth-token` | Bearer token file |
| `MICKEY_NOCA_CA_FILE` | `~/.mickey/noca-creds/server-cert.pem` | Certificate to trust |
| `MICKEY_NOCA_KEY_INTERVAL_MS` | `30` | Gap between typed keys (see known issues) |
| `MICKEY_NOCA_SEMANTIC` | `0` | `1` = click buttons through UI Automation "press" when NOCA offers it |

## How it works with the kill switch

NOCA's input is injected by another process, so it can't carry Mickey's own input stamp. Without help, Mickey's kill
switch would read NOCA's first click as you taking over. So for the length of each NOCA request (and no longer than 60
seconds), Mickey counts *injected* input as its own. *Physical* input (your real mouse and keyboard) is never counted as
Mickey's, so touching them still stops Mickey at once. Mickey checks the kill switch before and after every NOCA request.
A request already in flight (one click, or up to 64 typed characters) finishes before Mickey stops.

## Known issues (NOCA v0.0.1, Windows 11)

- **Windows 11 Notepad garbles fast typing.** With `interval_ms: 0`, everything after the first space came out as
  copies of the last character, while NOCA correctly reported the input as sent. The cause is Notepad, not NOCA: the
  same batch of Unicode key events sent without NOCA is garbled in Notepad too, and arrives intact in a plain text box.
  NOCA types with Unicode key packets, which Notepad and other XAML/RichEdit apps mishandle around word boundaries.
  (Mickey's own Windows input sends real key presses for this reason.) Mickey defaults to a 30 ms gap between keys
  (`MICKEY_NOCA_KEY_INTERVAL_MS`), which fixes nearly all of it. Rarely, the character right after a space can still
  be wrong in Notepad, so check typed text there. Details:
  [NVIDIA/NOCA#79](https://github.com/NVIDIA/NOCA/issues/79).
- **A frozen window can stall NOCA for about 10 seconds.** If any window on the desktop stops responding, NOCA's UI
  Automation discovery waits it out, and a screenshot queued behind it fails with `internal_error`. Mickey retries an
  observation once, which is safe because observing changes nothing. It never retries an action.
- **Slower than native input.** Every action takes a fresh full-screen observation first, about 0.5 s to 1 s each.
- **Mickey's overlay is fine.** A click on a point covered by an always-on-top window that is processing messages
  (as Mickey's own overlay does) was dispatched, not refused.
- **Each window shows up twice in NOCA's discovery**, once as a visual root and once as an accessibility (UI
  Automation) root, with different IDs. Mickey matches them by process ID and title.

## Watching NOCA for changes

NOCA is young and moving quickly. Maintainers can run the `noca-watch` Claude Code skill. It reports new releases and
commits since the version Mickey was last checked against, and flags changes to the controller API Mickey depends on.

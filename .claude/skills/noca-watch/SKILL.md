---
name: noca-watch
description: Check NVIDIA/NOCA (github.com/NVIDIA/NOCA) for new releases and commits since the version Mickey's NOCA backend (mickey/platform/noca.py) was last verified against, and judge whether any change breaks or improves the integration. Use when the user asks about NOCA updates, NOCA releases, "check noca", "is noca updated", or before changing mickey/platform/noca.py.
---

# NOCA watch

Mickey's optional NOCA backend (`mickey/platform/noca.py`, docs in `docs/noca.md`) talks to NOCA's computer
controller over HTTP. NOCA is young and changes fast. This skill keeps the integration in step with it.

The pinned NOCA version Mickey was last verified against is in `pin.json`, next to this file.

## Steps

1. Run the report (read-only, uses the logged-in `gh` CLI):

   ```bash
   python .claude/skills/noca-watch/noca_watch.py
   ```

   Use `--json` if you need the full commit list and release notes.

2. If nothing changed, say so in one line and stop.

3. If something changed, judge each item for Mickey. Don't just list it.
   - **New release.** Read its notes. Note any fix for the issues in `pin.json` under `known_upstream_issues`. Note
     any change to the Windows controller zip (`noca-controllers-windows-*.zip`).
   - **OpenAPI drift** in the routes or schemas listed. Open `mickey/platform/noca.py` and check every request body
     and response field it builds or reads against the new schema. Newly required fields, and removed fields Mickey
     reads, break the integration. New optional fields usually don't.
   - **Changes in watched paths.** Read the diffs that matter, e.g.
     `gh api repos/NVIDIA/NOCA/compare/<pinned>...<head> --jq '.files[] | select(.filename=="<path>") | .patch'`.
     Look for changes to: action names, target shapes, state TTL and freshness rules, outcome status values,
     auth or TLS environment variables, default host and port, and typing behaviour.
   - **Opportunities.** Note new controller features Mickey could use, such as semantic wait, verification,
     clipboard, or window activation.

4. Give the user a short verdict for each point: **breaks Mickey**, **needs a change**, **worth adopting**, or
   **no impact**. Point to the file and line in `mickey/platform/noca.py` each one touches.

5. Only if the user asks to upgrade:
   - Download the new Windows controllers zip into a new folder, check its SHA-256 against
     `controller-checksums.txt`, and run it bound to `127.0.0.1` as `docs/noca.md` describes.
   - Update `mickey/platform/noca.py` and `tests/test_noca.py`.
   - Run `python -m pytest tests/test_noca.py` and do one live run: type into a scratch Notepad file, never a file
     the user already has open. Read the text back through accessibility.
   - Then run `python .claude/skills/noca-watch/noca_watch.py --accept` to move the pin, and update `pin.json`'s
     `verified_with` and `known_upstream_issues` by hand.

Never move the pin without a passing live check. Never push, open issues, or comment on the NOCA repo unless the
user asks.

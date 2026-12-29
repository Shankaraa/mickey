"""Reports what changed in NVIDIA/NOCA since the version Mickey's NOCA backend was last checked against.

    python noca_watch.py            report (read-only)
    python noca_watch.py --json     same, machine-readable
    python noca_watch.py --accept   move the pin to NOCA's current HEAD and latest release (after Mickey is verified)

Needs the GitHub CLI (`gh`), logged in. Reads public data only; writes nothing except pin.json on --accept.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = "NVIDIA/NOCA"
HERE = Path(__file__).resolve().parent
PIN = HERE / "pin.json"

# Paths whose changes can break mickey/platform/noca.py
WATCHED = [
    "controllers/computer_controller/contracts/",
    "controllers/computer_controller/api/",
    "controllers/computer_controller/tests/fixtures/contracts/v1/openapi.json",
    "controllers/computer_controller/services/input_controller.py",
    "controllers/computer_controller/platforms/windows",
    "controllers/docs/computer.md",
    "controllers/docs/deployment.md",
    "controllers/docs/configuration.md",
    "controllers/service-transport.json",
    "controllers/http_auth/",
]
OPENAPI = "controllers/computer_controller/tests/fixtures/contracts/v1/openapi.json"
# Routes and schemas Mickey calls or reads (keep in step with mickey/platform/noca.py)
ROUTES = ["/actions", "/screenshot/", "/screenshot/screen", "/health/ready", "/accessibility/windows",
          "/accessibility/snapshot"]
SCHEMAS = ["ClickAction", "TypeTextAction", "KeyPressAction", "HotkeyAction", "ScrollAction", "DragAction",
           "PressAction", "FocusedTarget", "VisualPointTarget", "CoordinatePoint", "CoordinateSpace", "SemanticRefTarget",
           "VisualStateSummary", "StateHeader", "ScreenGeometryData", "DisplayGeometry", "SemanticNode", "MouseButton",
           "ScrollDirection"]


def gh(*args: str) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SystemExit(f"gh {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def gh_json(path: str):
    return json.loads(gh("api", path))


def file_at(path: str, ref: str):
    try:
        d = gh_json(f"repos/{REPO}/contents/{path}?ref={ref}")
    except SystemExit:
        return None
    if isinstance(d, dict) and d.get("encoding") == "base64":
        return base64.b64decode(d["content"]).decode("utf-8")
    if isinstance(d, dict) and d.get("download_url"):   # big files come without inline content
        return subprocess.run(["gh", "api", f"repos/{REPO}/contents/{path}?ref={ref}", "-H",
                               "Accept: application/vnd.github.raw"], capture_output=True, text=True,
                              encoding="utf-8").stdout
    return None


def openapi_drift(old_ref: str, new_ref: str) -> dict:
    a, b = file_at(OPENAPI, old_ref), file_at(OPENAPI, new_ref)
    if a is None or b is None:
        return {"error": "OpenAPI snapshot missing at one of the refs (moved or renamed?)"}
    a, b = json.loads(a), json.loads(b)
    out = {"routes": {}, "schemas": {}}
    for r in ROUTES:
        pa, pb = a.get("paths", {}).get(r), b.get("paths", {}).get(r)
        if pa != pb:
            out["routes"][r] = "removed" if pb is None else "added" if pa is None else "changed"
    sa, sb = a.get("components", {}).get("schemas", {}), b.get("components", {}).get("schemas", {})
    for s in SCHEMAS:
        if sa.get(s) != sb.get(s):
            if sb.get(s) is None:
                out["schemas"][s] = "removed"
            else:
                pa_, pb_ = set((sa.get(s) or {}).get("properties", {})), set(sb[s].get("properties", {}))
                ra, rb = set((sa.get(s) or {}).get("required", [])), set(sb[s].get("required", []))
                out["schemas"][s] = {"added_fields": sorted(pb_ - pa_), "removed_fields": sorted(pa_ - pb_),
                                     "newly_required": sorted(rb - ra)}
    return out


def main() -> None:
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    head = gh_json(f"repos/{REPO}/commits/main")
    head_sha = head["sha"]
    releases = gh_json(f"repos/{REPO}/releases?per_page=20")
    pinned_time = pin.get("release_published_at", "")
    new_releases = [{"tag": r["tag_name"], "published_at": r["published_at"], "url": r["html_url"],
                     "notes": (r.get("body") or "")[:1500]}
                    for r in releases if r["published_at"] > pinned_time and not r.get("draft")]

    if "--accept" in sys.argv:
        latest = releases[0] if releases else {}
        pin.update(commit=head_sha, release=latest.get("tag_name", pin.get("release")),
                   release_published_at=latest.get("published_at", pinned_time),
                   accepted_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        PIN.write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")
        print(f"Pinned NOCA at {head_sha[:12]} / release {pin['release']}.")
        return

    report = {"pinned": {"commit": pin["commit"], "release": pin.get("release")},
              "head": {"commit": head_sha, "date": head["commit"]["committer"]["date"]},
              "new_releases": new_releases, "commits": [], "watched_changes": [], "openapi": {}}
    if head_sha != pin["commit"]:
        cmp = gh_json(f"repos/{REPO}/compare/{pin['commit']}...{head_sha}")
        report["commits_ahead"] = cmp.get("ahead_by")
        report["commits"] = [{"sha": c["sha"][:12], "date": c["commit"]["committer"]["date"],
                              "message": c["commit"]["message"].splitlines()[0][:120]}
                             for c in cmp.get("commits", [])][-40:]
        files = cmp.get("files", [])
        report["files_truncated"] = len(files) >= 300
        # The compare file list stops at 300, so also ask per watched path which commits touched it since the pin.
        since = gh_json(f"repos/{REPO}/commits/{pin['commit']}")["commit"]["committer"]["date"]
        touched = {}
        for w in WATCHED:
            cs = gh_json(f"repos/{REPO}/commits?sha={head_sha}&path={w.rstrip('/')}&since={since}&per_page=100")
            cs = [c["sha"][:12] for c in cs if c["sha"] != pin["commit"]]
            if cs:
                touched[w] = cs
        report["watched_paths_touched"] = touched
        report["watched_changes"] = [{"file": f["filename"], "status": f["status"], "+": f["additions"],
                                      "-": f["deletions"]}
                                     for f in files if any(f["filename"].startswith(w) for w in WATCHED)]
        report["openapi"] = openapi_drift(pin["commit"], head_sha)

    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
        return
    print(f"NOCA pinned at {pin['commit'][:12]} (release {pin.get('release')}); "
          f"HEAD {head_sha[:12]} ({report['head']['date']})")
    if head_sha == pin["commit"] and not new_releases:
        print("No changes since the pin.")
        return
    print(f"\nNew releases: {', '.join(r['tag'] for r in new_releases) or 'none'}")
    print(f"Commits since pin: {report.get('commits_ahead', 0)}")
    for c in report["commits"][-15:]:
        print(f"  {c['sha']} {c['date'][:10]} {c['message']}")
    print(f"\nChanges in paths Mickey depends on: {len(report['watched_changes'])}")
    for f in report["watched_changes"]:
        print(f"  {f['status']:<9} {f['file']} (+{f['+']} -{f['-']})")
    if report.get("files_truncated"):
        print("  (GitHub's file list stops at 300; the per-path check below covers what it misses)")
    print(f"Watched paths touched by commits since the pin: {len(report.get('watched_paths_touched', {}))}")
    for w, cs in report.get("watched_paths_touched", {}).items():
        print(f"  {w}: {len(cs)} commit(s), e.g. {', '.join(cs[:5])}")
    o = report["openapi"]
    if o.get("error"):
        print(f"\nOpenAPI: {o['error']}")
    elif o:
        print(f"\nOpenAPI routes Mickey uses that changed: {o['routes'] or 'none'}")
        print(f"OpenAPI schemas Mickey uses that changed: {json.dumps(o['schemas']) if o['schemas'] else 'none'}")


if __name__ == "__main__":
    main()

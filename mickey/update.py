"""Is there a newer Mickey? A notice that links to the release notes and the checksums, and does nothing else.

    mickey update              # checks once and says what it found
    mickey config ui.check_updates=true      # also check when the app starts (off by default)

What it does, exactly:
  * One HTTPS request to GitHub's public "latest release" page for this project, with a plain client name and no cookies,
    no account and no identifiers. GitHub sees your IP address the way any website you visit does. Nothing else is sent.
  * It compares the version it finds with the one installed and prints a message. It NEVER downloads or installs anything.
    Installing a new version is always your decision: use the link, check the checksum, run the installer.
  * A check that fails (offline, rate limited) says so quietly and changes nothing.
Automatic installation is a later decision and is not here.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

REPO = "Shankaraa/mickey"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
TIMEOUT_S = 4.0


@dataclass
class Release:
    tag: str
    version: tuple
    notes_url: str
    checksums_url: str = ""
    assets: dict = field(default_factory=dict)      # file name -> download url
    prerelease: bool = False


def parse_version(s: str) -> tuple:
    """'v0.2.1' -> (0, 2, 1, 1); a pre-release such as '0.3.0rc1' sorts before '0.3.0': (0, 3, 0, 0, 1)."""
    m = re.match(r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?\s*(?:[-.]?(a|b|rc|alpha|beta|dev|pre)[.-]?(\d*))?", s or "", re.I)
    if not m:
        return (0, 0, 0, 0)
    major, minor, patch = (int(x or 0) for x in m.group(1, 2, 3))
    if m.group(4):
        return (major, minor, patch, 0, int(m.group(5) or 0))
    return (major, minor, patch, 1)


def _fetch(url: str, timeout: float = TIMEOUT_S) -> bytes:
    import urllib.request
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "mickey-update-check"})
    with urllib.request.urlopen(req, timeout=timeout) as r:         # noqa: S310 -- a fixed https URL
        return r.read()


def latest_release(fetch: Optional[Callable[[str], bytes]] = None) -> Optional[Release]:
    """The latest published (not draft) release, or None if it can't be read."""
    try:
        data = json.loads((fetch or _fetch)(API))
        tag = str(data["tag_name"])
        assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", []) if a.get("name") and a.get("browser_download_url")}
        return Release(tag=tag, version=parse_version(tag), notes_url=str(data.get("html_url") or f"https://github.com/{REPO}/releases"),
                       checksums_url=assets.get("SHA256SUMS", ""), assets=assets, prerelease=bool(data.get("prerelease")))
    except Exception:  # noqa: BLE001 -- offline, rate limited, malformed: no news is not an error
        return None


def newer(current: str, release: Optional[Release]) -> bool:
    return release is not None and not release.prerelease and release.version > parse_version(current)


def message(current: str, release: Optional[Release]) -> str:
    if release is None:
        return "Couldn't check for updates (no connection, or GitHub didn't answer). Nothing was changed."
    if not newer(current, release):
        return f"Mickey {current} is up to date."
    lines = [f"Mickey {release.tag} is available (you have {current}).", f"  Release notes: {release.notes_url}"]
    if release.checksums_url:
        lines.append(f"  Checksums:     {release.checksums_url}")
    lines.append("  Nothing was downloaded or installed. Check the checksum, then install it yourself when you like.")
    return "\n".join(lines)


def check(current: str, fetch: Optional[Callable[[str], bytes]] = None) -> tuple[bool, str]:
    """(is a newer version out, the message to show)."""
    rel = latest_release(fetch)
    return newer(current, rel), message(current, rel)

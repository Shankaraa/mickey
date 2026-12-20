# Launch checklist

How a launch works, what is already in place, and what still needs a person. Nothing here publishes anything by itself: a
maintainer pushes a tag, reads the draft release, and clicks Publish.

Legend: ✅ in the repository and tested · 🧪 written but not yet run where it matters · ⬜ needs a person, a machine or an account

## The pipeline, from a tag to the website

| Step | Status | What there is |
|---|---|---|
| Tests on Linux and Windows before any build | ✅ | `release.yml` runs the full suite on both first; nothing builds if it fails |
| Wheel, sdist and the one-line installers | ✅ | Built and checked on every change by CI (`package` job); `install.sh` and `install.ps1` verify the SHA-256 and refuse a tampered file |
| Windows installer (`.exe`) and zip | 🧪 | `packaging/windows/mickey.iss` and the PyInstaller bundle. Written, never run on GitHub. Per-user, no administrator rights |
| Linux AppImage | 🧪 | `packaging/linux/appimage/`. Written, never run. Allowed to fail without blocking the release |
| macOS download | ⬜ | Not built, on purpose: listed only after someone has run Mickey on a real Mac and written the result in `docs/HARDWARE_TESTS.md` |
| `SHA256SUMS` over every file | ✅ | Written in the `publish` job, so it covers everything, including the installers |
| Signed build provenance | ✅ | `gh attestation verify <file> --repo Shankaraa/mickey` |
| Windows code signing | ⬜ | Needs a certificate. The workflow signs only if `WINDOWS_CERT_PFX` and `WINDOWS_CERT_PASSWORD` exist in the `release` environment; otherwise the release notes say the installer is unsigned |
| A draft release with notes | ✅ | Created on a tag, never published by the workflow |
| Try it without a tag | ✅ | Actions > Release > Run workflow builds everything and returns it as one downloadable artifact; nothing is published |
| Website that reads the latest release | ✅ | `site/` asks GitHub for the latest published release in the visitor's browser; buttons, version, notes and checksums update by themselves |
| Website deploys itself | 🧪 | `pages.yml`. Needs Settings > Pages > Source: GitHub Actions, once |
| "New version available" in the app | ✅ | `mickey update`, and a startup notice if `ui.check_updates` is on (off by default). Links only: it never downloads or installs anything |

## Before the first tag (in this order)

1. Merge the weekend pull requests and get CI green on every platform.
2. **Settings > Pages > Source: GitHub Actions.** Push to main. Open the site and check it with no release (it says so honestly).
3. **Run the Release workflow by hand** (no tag). Download the `release-candidate` artifact. On a clean Windows machine run the
   installer and the zip. On Ubuntu run the AppImage. Fix whatever breaks. This is the first time those two builds run anywhere.
4. Optional: create the `release` environment and add the signing secrets.
5. Run `install.ps1` and `install.sh` against the candidate (`MICKEY_RELEASE_URL=file://...`), the way CI does with the wheel.
6. Set the version in `mickey/__init__.py` and `pyproject.toml` (a test keeps them equal), commit, and tag `vX.Y.Z`. Weekends only.
7. Open the **draft** release. Read the notes. Check the file list and `SHA256SUMS`. **Publish.** The website's buttons update on their own.
8. Open the website and the README from a clean browser. Download from each button. Verify a checksum.

## The launch day list

- [ ] The site is live and every listed download works on Windows and Linux (macOS stays "Not yet" until it is real).
- [ ] The README, the site and the release notes say the same thing, and say it is an alpha.
- [ ] A **real** demo recording on real hardware, with the model named in the caption. The pictures on the site and in the README
      are drawn illustrations and are labelled as such; a recording must not be passed off as one, or the other way round.
- [ ] The models page: every row says "Not tested by a report yet" until a report exists. Change a row only when one does.
- [ ] The security page and `SECURITY.md` are current, including what leaves the computer.
- [ ] Issue templates and the "Report a problem" link work.
- [ ] Someone other than the author has followed the install steps on a clean machine.

## Rolling back a bad release (minutes)

The site and `mickey update` both read "the latest published release", so pulling a release fixes both.

1. Open the release on GitHub and **Edit > tick "Set as a pre-release"** (or delete the release). The latest *stable* release is then
   the previous one, and the site's buttons point to it within a minute. `mickey update` stops announcing the bad one at the same time.
2. If the files themselves are dangerous (not just broken), **delete the release and its tag** (`git push --delete origin vX.Y.Z`),
   and say what happened in a pinned issue.
3. Fix forward with a new patch version. Never re-use a tag.
4. People who already installed the bad version are told to install the new one; `mickey update` shows the notes and checksums.

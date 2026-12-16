# Security Policy

## Supported Versions

This project is a pre-release prototype. There is no stable release yet, so security fixes land on
`main` only.

## Reporting a Vulnerability

**Please do not open a public GitHub issue for a security vulnerability.**

Use GitHub's private reporting flow instead: go to the
[Security tab](../../security/advisories/new) of this repository and click
**"Report a vulnerability"**. This opens a private advisory visible only to
you and the maintainer, so the issue can be discussed and fixed before
anyone else can act on it.

## What's worth reporting here

This project runs as a background process with OS-wide reach — it reads
the accessibility tree, captures screenshots, and moves/clicks the real
cursor (in Act Mode). Anything that lets an attacker do more than the
current design intends is in scope, including but not limited to:

- A way for Act Mode to execute a click/drag without the confirm gate
- A way for the global mouse hook or hotkey registration to be hijacked by
  another process
- A way for content the model reads off-screen to escalate into an action
  neither Guide Mode nor a confirmed Act Mode plan intended (prompt
  injection into a real action)
- Credential/API key handling issues (e.g. `.env` values leaking into logs)

## What Mickey can do on your machine (so you can judge the risk)

Mickey controls a real mouse and keyboard, so please read this before running it on a machine you care about.

- **Global input hooks (Windows).** It installs low-level mouse and keyboard hooks so the kill switch and the mouse
  lock work. The hooks only watch for "did a human touch this" (and, while the mouse is locked, block mouse events that
  Mickey didn't send). They don't record or store what you type.
- **macOS permissions.** Phase 1 asks for Screen Recording (screenshots), Accessibility (mouse/keyboard) and, later,
  Input Monitoring (instant stop, recording, hotkey). macOS grants these to the app that launches Mickey, not to
  Python, so Terminal/iTerm/VS Code gets the permission. Nothing is sent anywhere; the screenshots stay local.
- **Mouse lock.** During a long drawing run, your mouse is ignored. **Pressing any key unlocks it and stops the run.**
  The lock also expires on its own at a deadline.
- **Stop controls.** On Windows, Linux and macOS the event tap stops on any physical key or click. On macOS phase 3
  that same event tap also powers recording, the global hotkey and the mouse lock. Plans are shown before they run.
- **No step cap by default.** `safety.max_steps_per_task` is `0` (unlimited). A stuck loop is still caught and the kill switch,
  the safety gate and plan approval all still apply. Set a number if you want a hard ceiling.
- **Safety gate.** Typing secrets, opening system-level tools, answering confirmation dialogs, and anything that looks
  irreversible are blocked or need your confirmation. Password managers are blocked by default.
- **Auto-approve (`safety.auto_approve_programs`, `safety.auto_run_safe_plans`).** Off by default. If you turn it on,
  plans run without a prompt; blocked actions are still blocked.
- **Screenshots and the cloud.** Nothing is sent anywhere unless you configure a model. Screenshots are sent to a
  remote vision model only if you set `send_screenshots_to_cloud` to true.
- **Local files.** What Mickey learns lives in your user cache folder (`MICKEY_HOME`). Delete it to forget everything.
- **Voice (experimental).** `mickey listen` records the microphone only while you run it, transcribes locally with
  faster-whisper, shows you the text, and asks before running it. No audio is uploaded.

If you find a way around any of these, that is exactly what we want reported (see above).

## Response

This is a solo-maintained project. There's no formal SLA, but security
reports get priority over feature work. You'll get an acknowledgment and,
where possible, an estimate of when a fix will land.

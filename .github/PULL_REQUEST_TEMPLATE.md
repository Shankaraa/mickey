**What does this change, and why?**

**How was this verified?**
(Silently failing "fixes" have hidden real bugs in this project before. Prefer
"I did X against a real window and observed Y" over "it doesn't throw.")

**Does this touch Act Mode, the mouse hook, or hotkey registration?**
(If yes: these run with OS-wide reach and can affect input outside this
app. Please describe how you tested it in isolation before it touched
anything live.)

**Checklist**
- [ ] I read `CONTRIBUTING.md`
- [ ] I tested this against a real window/app, not just "no exception raised"
- [ ] The tests pass on the simulated desktop (`MICKEY_PLATFORM=fake python -m unittest discover -s tests -t .`)

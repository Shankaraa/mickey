# Launch drafts (nothing here is posted)

*Drafts for you to edit and send yourself. Companion to [MARKETING_TARGETS.md](MARKETING_TARGETS.md). Every claim below is one the README or site already makes. Before posting, check the **Fill in before posting** list at the bottom.*

---

## 1. Show HN

**Title** (keep under 80 characters)

> Show HN: Mickey – open-source voice and screen agent for Windows and Linux

**Text** (put it in the post, not only in a comment)

> Hi HN. Mickey is an open-source (Apache-2.0) agent that does things on your screen when you ask. You hold a key, say "export invoice INV-1003 as PDF", and it looks at the screen, shows you its plan, and clicks through it. It works like a person does, so the app doesn't need an API.
>
> What I care most about is that it stays in your hands. It asks before it deletes, sends, pays or overwrites, and if you move the mouse or press Esc everything stops. Any model works: hosted, or one running on your own computer through Ollama, llama.cpp, vLLM or LM Studio. Your key stays yours, and nothing leaves your machine that you didn't choose to send.
>
> It is an early alpha. It runs on Windows and Linux today. A Mac port is in review and not merged. There is no installer yet, so you run it from source (`python -m mickey demo` needs no key and no real app). The speech part is experimental, and most of the model providers are written but not yet tested by anyone's report.
>
> One experiment I would like feedback on: "muscle memory". Controls Mickey clicks again and again can become reflexes, which skip the full screen read. On one laptop, in Windows Calculator, one click went from about 2.9 s to about 0.67 s. That is one machine and one app, off by default, and it never clicks again on its own if it can't confirm the result. How I measured it: docs/MUSCLE_MEMORY.md.
>
> Repo: https://github.com/Shankaraa/mickey
> I'll be here all day. The most useful thing you can do is run it on an app you use and tell me what went wrong.

**If someone asks "how is this different from Freefall / Skydive?"** (be ready, be kind)

> Skydive is OpenAI's, closed source, and runs on a Mac. Freefall is MIT and also Mac-first. Mickey's difference today is Windows and Linux, plus the safety gate and the "runs on your own model" path. I haven't run either of them myself, so the comparison on our site is from their own pages and press coverage, dated. Please correct me if I got something wrong.

---

## 2. r/LocalLLaMA

**Title**

> I built an open-source voice and screen agent that runs on a local model (Windows and Linux, early alpha)

**Body**

> Disclosure: I'm the author.
>
> Mickey looks at your screen, shows a plan, and clicks through it. It works with any model, including one on your own machine through Ollama, llama.cpp, vLLM or LM Studio. With a local model nothing leaves your computer.
>
> I'd like to know which local vision models actually work for this. The Ollama and llama.cpp paths are written but I haven't had a report for most models yet, so the table on the site says "Not tested by a report yet" instead of guessing. If you try one, a short report (model, GPU, what worked, what didn't) is the most useful thing you can send.
>
> It asks before anything risky (delete, send, pay, overwrite) and Esc stops everything. Early alpha, Apache-2.0: https://github.com/Shankaraa/mickey

---

## 3. Awesome-list entries (one pull request per list)

Read each list's README first and match its format. Suggested entries:

**ranpox/awesome-computer-use** (plain list: name, link, one line)

```
- [Mickey](https://github.com/Shankaraa/mickey) - Open-source voice and screen agent for Windows and Linux. Any model, local or hosted, and it asks before it deletes, sends or pays.
```

**philfung/awesome-computer-use** (it adds stars and tags, so check its guidelines for the exact format; add the star count only when it is real at the time of the PR)

```
* **[Mickey](https://github.com/Shankaraa/mickey)** - Voice and screen agent for Windows and Linux with a safety gate that asks before risky actions; works with hosted or local models.
```

**PR description** (same for each)

> Adds Mickey, an open-source (Apache-2.0) voice and screen agent for Windows and Linux. I'm the author. It's an early alpha. Happy to change the wording or placement to match the list.

---

## 4. Newsletter blurbs (about 60 words, plain)

**PyCoder's Weekly / Changelog News**

> **Mickey** is an open-source (Apache-2.0) agent written in Python that does tasks on your screen when you ask by voice. It shows its plan first, asks before anything risky, and works with hosted or local models. It also has an experiment where controls it clicks often become reflexes that skip the full screen read. Early alpha for Windows and Linux. https://github.com/Shankaraa/mickey

**Console.dev** (email; they review maturity, so say what is real)

> Subject: Mickey, open-source voice and screen agent (early alpha, Windows and Linux)
>
> Hello, I'm the author of Mickey. It's an Apache-2.0 agent that looks at the screen, shows a plan, and clicks through it, for apps that have no API. Any model, including local ones. It asks before it deletes, sends or pays. It is an early alpha with no installer yet, so I understand if it's too early for Console. I'd value your view on what it would need to be a fit. https://github.com/Shankaraa/mickey

---

## 5. dev.to article outline: "A desktop agent that gets faster the more you use it"

1. The problem: an agent reads the whole screen on every step, about 1.3 s of reading before any model call (our measurement, one laptop).
2. The idea: a hand finds the TV remote in the dark. A reflex remembers where a control is and what it looks like.
3. When it earns trust: about five clean uses, same place, same look, 95% success. If the control moves, the count restarts.
4. The safety rules: grab one small patch, check before and after, never click again on its own if it can't confirm.
5. The result: 2.9 s to 0.67 s, one click, one laptop, Windows Calculator. Then: what this does not prove.
6. Try it: `MICKEY_REFLEX=1`, then `python -m mickey reflex`. Ask readers to report what became a reflex.

---

## Fill in before posting

- [ ] The website is live (push on a weekend, Pages deploys, the URL returns 200) and linked from the README.
- [ ] A first release exists, or the `pip install` path works for a stranger. Show HN needs something to try.
- [ ] The Mac status is up to date. If the port merged and ran on a real Mac, say so. If not, keep "in review".
- [ ] Benchmarks: only mention them once the numbers exist.
- [ ] The star count in any awesome-list entry is the real count that day.
- [ ] Reread each community's current rules. Disclose that you are the author everywhere.
- [ ] Do not ask anyone to upvote or star. Do not post the same text in several places on the same day.

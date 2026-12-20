"""Builds the extra website pages (comparisons, platforms, privacy) plus llms.txt, sitemap.xml, robots.txt and 404.html.

Run: python assets/build/make_pages.py

Every claim about another product carries a date and a source. Anything not checked says "Not checked", never "No".
"""
import html
import json
from pathlib import Path

SITE = Path(__file__).resolve().parents[2] / "site"
BASE = "https://shankaraa.github.io/mickey/"
GH = "https://github.com/Shankaraa/mickey"
ASOF = "17 Dec 2026"

STAR = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l2.9 6.2 6.6.8-4.9 4.6 1.3 6.7L12 17.5 6.1 20.8l1.3-6.7L2.5 9.5l6.6-.8z" fill="currentColor"/></svg>'
E = html.escape


def table(head, rows):
    h = "".join(f"<th scope='col'>{c}</th>" for c in head)
    b = "".join("<tr>" + f"<th scope='row'>{r[0]}</th>" + "".join(f"<td data-l='{E(head[i + 1], quote=True)}'>{c}</td>" for i, c in enumerate(r[1:])) + "</tr>" for r in rows)
    return f'<div class="cmp"><table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'


def faq_html(items):
    return "".join(f"<details><summary>{q}</summary><p>{a}</p></details>" for q, a in items)


def strip(t):
    import re
    return html.unescape(re.sub(r"<[^>]+>", "", t))


PAGES = [
    {
        "slug": "vs-openai-skydive",
        "title": "Mickey vs OpenAI Skydive",
        "h1": "Mickey vs OpenAI Skydive",
        "desc": "An honest side by side of Mickey, an open-source voice and screen agent for Windows and Linux, and OpenAI Skydive, which runs on a Mac.",
        "lead": f"Updated {ASOF}. Every fact about Skydive is from press coverage of its launch on 14 Dec 2026, and anything we could not check says so.",
        "verdict": "Skydive is the simpler choice if you have a Mac and already pay for ChatGPT Pro or Business Premium. Mickey is for people on Windows or Linux, people who want to read the code, and people who want to choose their own model.",
        "table": (["", "Mickey", "OpenAI Skydive"], [
            ["What it is", "Open-source voice and screen agent (Python)", "A mode of the ChatGPT desktop app"],
            ["Licence", "Apache-2.0", "Closed source"],
            ["Platforms", "Windows and Linux (run on real desktops). Mac: not yet", "macOS. Windows is planned, no date"],
            ["Models", "Any OpenAI-compatible server, hosted or on your computer", "OpenAI's models"],
            ["Price", "Free. You pay only your own model usage, or nothing with a local model", "Included with ChatGPT Pro and Business Premium, per press coverage"],
            ["Availability", "Anywhere you can run Python", "Not for the EEA, UK or Switzerland on Pro at launch, per press coverage"],
            ["Asks before risky actions", "Yes: delete, send, pay, submit and overwrite always ask", "Not checked"],
            ["Shows the plan first", "Yes, for anything beyond a click", "Not checked"],
            ["Stop button", "Esc, or move the mouse", "Not checked"],
            ["Runs a model on your own computer", "Yes", "Not checked"],
            ["Speed claims", "None. Mickey has not been timed against it", "OpenAI reports about 2 minutes per task on a benchmark; not independently verified"],
            ["Maturity", "Early alpha. A handful of real apps tried", "Shipped by OpenAI"],
        ]),
        "wins": ["Works on Windows and Linux today.", "Your model, your bill, including one running on your own machine.", "Readable code under Apache-2.0, so you can check what it does.", "One gate for every action: risky steps ask, with the exact control named."],
        "loses": ["No setup: Skydive is already inside an app you may use.", "It is a company product with a company's polish. Mickey is an early alpha.", "Speed and accuracy are OpenAI's to show; Mickey has made no such claim.", "Mac support. Mickey has none yet."],
        "faq": [
            ("Is Mickey a Skydive clone?", "No. Both let you talk to your computer and have it act, but Mickey is a separate open-source project with its own approach: it reads the accessibility tree first and looks at pixels only when it has to."),
            ("Does Mickey run on a Mac?", "Not yet. The code is in review, but nobody has run it on a real Mac, so there is no Mac download."),
            ("Is Mickey free?", "Yes. It is Apache-2.0. With a hosted model you pay that provider; with a local model you pay nothing per request."),
        ],
    },
    {
        "slug": "vs-freefall",
        "title": "Mickey vs Freefall",
        "h1": "Mickey vs Freefall",
        "desc": "Two open-source answers to OpenAI Skydive, compared fairly: Mickey for Windows and Linux, Freefall for macOS.",
        "lead": f"Updated {ASOF}. Facts about Freefall come from its own website and README, which we read on this date. We have not run it, so we only repeat what it says about itself.",
        "verdict": "On a Mac, try Freefall: it is further along and has more users. On Windows or Linux, try Mickey. Both are open source, so you can try both.",
        "table": (["", "Mickey", "Freefall"], [
            ["Licence", "Apache-2.0", "MIT"],
            ["Main platform", "Windows and Linux. Mac: not yet", "macOS 14+. Windows and Linux in preview, per its README"],
            ["Models", "Any OpenAI-compatible server: DeepSeek, OpenAI, OpenRouter, Ollama, vLLM, llama.cpp, LM Studio", "OpenAI, Anthropic, Google Gemini, OpenRouter, Ollama, LM Studio, per its website"],
            ["Acts without moving your pointer", "No. The pointer visibly moves, and a lock box can stop you bumping it", "Yes, a background mode, per its website"],
            ["Safety gate", "One gate for every action; risky steps ask first", "Confirmation before sending, deleting, buying or paying, per its website"],
            ["Shows what it will do", "A plan you approve before anything beyond a click", "Not checked"],
            ["Other agents can drive it", "Yes, an MCP server (<code>mickey mcp</code>)", "Yes, an MCP server, per its website"],
            ["Learns a task once", "Experimental: replays an approved run with no model call", "Not checked"],
            ["Automated tests", "550 passing in the last full run, 18 skipped", "&ldquo;Over 300&rdquo;, per its website"],
            ["Community", "New", "Over a thousand stars, per its website"],
            ["Maturity", "Early alpha", "Early"],
        ]),
        "wins": ["Runs on real Windows and Linux desktops today.", "Shows a plan first and asks before anything risky, with the control named.", "Reads the accessibility tree before pixels, which keeps most steps fast and cheap.", "Can remember an approved task and replay it (experimental)."],
        "loses": ["Mac support: Freefall has it, Mickey does not.", "Background mode: Freefall can work without moving your pointer.", "Model presets for Anthropic and Gemini; Mickey reaches them only through an OpenAI-compatible endpoint, which we have not tried.", "Community and momentum. Freefall has many more users and contributors."],
        "faq": [
            ("Are you competing with Freefall?", "We are working on the same problem on different platforms. If you are on a Mac, we would point you at Freefall."),
            ("Can I use both?", "Yes. They do not conflict. Both are open source."),
        ],
    },
    {
        "slug": "skydive-alternatives",
        "title": "Open-source alternatives to OpenAI Skydive",
        "h1": "Open-source alternatives to OpenAI Skydive",
        "desc": "Open-source and local options if you want a voice and screen agent like OpenAI Skydive but not on a Mac or not tied to one company's model.",
        "lead": f"Updated {ASOF}. We build one of these, so we say so, and we keep the others' facts to what they publish about themselves.",
        "verdict": "No single answer fits everyone. Pick by your computer: Windows or Linux points to Mickey, a Mac points to Freefall, and building your own agent points to a model provider's computer-use API.",
        "table": (["", "Platform", "Open source", "Note"], [
            ["Mickey", "Windows, Linux", "Yes, Apache-2.0", "By us. Early alpha. Any OpenAI-compatible model, local or hosted"],
            ["Freefall", "macOS (Windows and Linux in preview)", "Yes, MIT", "Not by us. Per its own website: any major model, background mode"],
            ["OpenAI Skydive", "macOS", "No", "The product the others are compared to. Needs ChatGPT Pro or Business Premium"],
            ["A model provider's computer-use API", "Wherever you run your agent", "Not by itself", "For developers who want to build their own agent"],
        ]),
        "wins": ["Mickey: the Windows and Linux option, with a plan you approve and a gate for risky actions.", "Freefall: the Mac option, with a larger community.", "Skydive: the no-setup option on a Mac if you already pay for ChatGPT."],
        "loses": ["None of the open-source options is as polished as a company product yet.", "Mickey's list of real apps tried is short, and the README says which."],
        "faq": [
            ("Which one should I pick?", "Match your computer. Windows or Linux: Mickey. Mac: Freefall, or Skydive if you already pay for ChatGPT."),
            ("Is there a fully local option?", "Mickey can use a model running on your own machine through Ollama, vLLM, llama.cpp or LM Studio, so your request never leaves your computer. It has not been tested against a published list of local models yet."),
        ],
    },
    {
        "slug": "windows",
        "title": "A voice and screen agent for Windows",
        "h1": "An open-source voice and screen agent for Windows",
        "desc": "Mickey runs on Windows 10 and 11: hold a key, say what you want, and it works in your apps with the accessibility tree, asking before anything risky.",
        "lead": f"Updated {ASOF}. This is what runs today, not what is planned.",
        "verdict": "Windows is Mickey's first platform. It has run on a real Windows 11 desktop in Notepad, Paint and Chrome. The first installer arrives with the first release; until then you run it from source in a few commands.",
        "table": (["", "On Windows today"], [
            ["Perception", "Windows accessibility (UI Automation), then OCR, then a screenshot only if needed"],
            ["Voice", "Experimental. Turned into text on your computer. Not yet tried with a real microphone"],
            ["Safety", "Delete, send, pay, submit and overwrite always ask. Esc stops everything"],
            ["Mouse lock", "Works on Windows: a visible box, any key unlocks"],
            ["Apps run as administrator", "Not controllable unless Mickey also runs as administrator"],
            ["Installer", "Arrives with the first release. Unsigned unless the release notes say otherwise"],
        ]),
        "wins": ["Real Windows 11 runs in Notepad, Paint and Chrome.", "The pointer, plan, ask-first card and lock box are all shown in the real screenshots on the home page."],
        "loses": ["A handful of apps tried so far.", "No packaged installer yet.", "Voice is untested with a real microphone."],
        "faq": [
            ("How do I try it without risk?", "Run <code>python -m mickey demo</code>. It plays a whole request on a made-up desktop and needs no key and no real app."),
            ("Will Windows warn me about the installer?", "Probably. It is unsigned unless the release notes say otherwise, so Windows may show an unknown publisher. Each release has a SHA256SUMS file and a build attestation so you can check it."),
        ],
    },
    {
        "slug": "linux",
        "title": "A voice and screen agent for Linux",
        "h1": "An open-source voice and screen agent for Linux",
        "desc": "Mickey runs on Linux with X11: it reads the accessibility tree first and asks before anything risky. Wayland is limited.",
        "lead": f"Updated {ASOF}. This is what runs today, not what is planned.",
        "verdict": "Linux is Mickey's second platform. It has run on real X11 desktops in xcalc and LibreOffice Calc. Wayland is limited, and some features are X11-only.",
        "table": (["", "On Linux today"], [
            ["Perception", "AT-SPI accessibility, then OCR, then a screenshot only if needed"],
            ["Display server", "X11 works best. Wayland is limited"],
            ["Mouse lock", "Experimental and X11-only, and only tested against a fake <code>xinput</code>"],
            ["Chromium and Electron apps", "Expose accessibility lazily, so Mickey falls back to OCR"],
            ["Installer", "An AppImage arrives with the first release"],
        ]),
        "wins": ["Runs on real X11 desktops.", "Any OpenAI-compatible model, including one on your own machine."],
        "loses": ["Wayland cannot do the mouse lock, and input is limited there.", "Few apps tried so far."],
        "faq": [
            ("Does it work on Wayland?", "Partly. Wayland restricts what any program can do to others, so some features are limited. X11 works best."),
        ],
    },
    {
        "slug": "what-leaves-your-computer",
        "title": "What leaves your computer",
        "h1": "What leaves your computer",
        "desc": "Exactly what Mickey sends, to whom, and when: voice, requests, screenshots, update checks and what it remembers.",
        "lead": f"Updated {ASOF}. The longer version is SECURITY.md in the repository.",
        "verdict": "With a model on your own computer, nothing about your request leaves it. With a hosted model, your request and the names of on-screen controls go to the provider you chose, and nothing else unless you turn it on.",
        "table": (["", "Local model", "Hosted model"], [
            ["Your voice", "Turned into text on your computer", "Turned into text on your computer"],
            ["Your request and control names", "Stays on your computer", "Sent to the provider you chose"],
            ["Screenshots", "Off by default", "Off by default; sent only if you turn them on"],
            ["What it learns about your apps", "Stored in its folder; <code>mickey forget</code> deletes it", "Stored in its folder; <code>mickey forget</code> deletes it"],
            ["Update checks", "Off unless you switch them on. One request to GitHub, nothing about you", "Off unless you switch them on. One request to GitHub, nothing about you"],
            ["Your API key", "Not needed", "Stays on your computer and goes only to your provider"],
        ]),
        "wins": ["Screenshots are off by default.", "Risky actions always ask first.", "The code is open, so every claim here can be checked."],
        "loses": ["We have not had an independent security review. Treat it as an early alpha."],
        "faq": [
            ("Does this website track me?", "No. It sets no cookies and loads no scripts, fonts or trackers from other sites. It asks GitHub for the latest release and star count from your own browser, and nothing else."),
        ],
    },
]


def nav(base):
    return f'''<header class="top">
  <div class="wrap bar">
    <a class="brand" href="{base}" aria-label="Mickey home">
      <img class="mark" src="{base}assets/icon-256.png" alt="" width="36" height="36">
      <img class="word only-light" src="{base}assets/mickey-word-ink.png" alt="Mickey" height="34">
      <img class="word only-dark" src="{base}assets/mickey-word-cream.png" alt="" height="34">
    </a>
    <nav aria-label="Main">
      <a href="{base}#features">Features</a>
      <a href="{base}skydive-alternatives/">Alternatives</a>
      <a href="{base}what-leaves-your-computer/">Privacy</a>
      <a href="{base}#start">Download</a>
      <a class="pill" href="{GH}">{STAR}Star<span class="stars" data-stars></span></a>
      <button class="theme" id="theme" type="button" aria-label="Switch between light and dark"><span aria-hidden="true"></span></button>
    </nav>
  </div>
</header>'''


def foot(base):
    links = "".join(f'<a href="{base}{p["slug"]}/">{E(p["title"])}</a>' for p in PAGES)
    return f'''<footer class="foot">
  <div class="wrap foot-in">
    <div>
      <p class="foot-brand">Mickey</p>
      <p>Apache-2.0. Not affiliated with OpenAI, Freefall or any model provider. Names belong to their owners. This page sets no cookies and loads nothing from other sites. It asks GitHub for the latest release and star count from your own browser.</p>
    </div>
    <nav aria-label="Footer">
      {links}
      <a href="{GH}">GitHub</a>
      <a href="{base}llms.txt">llms.txt</a>
    </nav>
  </div>
</footer>'''


def page(p):
    base = "../"
    url = f"{BASE}{p['slug']}/"
    head, rows = p["table"]
    faq = faq_html(p["faq"])
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "Article", "headline": p["title"], "description": p["desc"], "dateModified": "2026-12-17", "mainEntityOfPage": url,
         "author": {"@type": "Organization", "name": "Mickey", "url": BASE}},
        {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": strip(a)}} for q, a in p["faq"]]},
    ]}
    wins = "".join(f"<li>{x}</li>" for x in p["wins"])
    loses = "".join(f"<li>{x}</li>" for x in p["loses"])
    others = "".join(f'<li><a href="{base}{q["slug"]}/"><b>{E(q["title"])}</b></a></li>' for q in PAGES if q is not p)
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>{E(p["title"])} | Mickey</title>
  <meta name="description" content="{E(p["desc"], quote=True)}">
  <link rel="canonical" href="{url}">
  <link rel="icon" href="{base}assets/favicon.ico">
  <meta property="og:title" content="{E(p["title"], quote=True)}">
  <meta property="og:description" content="{E(p["desc"], quote=True)}">
  <meta property="og:type" content="article">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="{BASE}assets/social-preview.png">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="stylesheet" href="{base}style.css">
  <script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>
</head>
<body>
<a class="skip" href="#main">Skip to the content</a>
{nav(base)}
<main id="main" class="wrap article">
  <p class="eyebrow">{ASOF} &nbsp;·&nbsp; Every fact dated</p>
  <h1 class="a-h1">{p["h1"]}</h1>
  <p class="lead">{p["lead"]}</p>
  <div class="verdict"><b>The short answer.</b> {p["verdict"]}</div>
  <div class="cta">
    <a class="btn primary" href="{base}#start">Get Mickey</a>
    <a class="btn ghost" href="{GH}">{STAR}Star on GitHub<span class="stars" data-stars></span></a>
  </div>
  <h2>Side by side</h2>
  {table(head, rows)}
  <p class="small">&ldquo;Not checked&rdquo; means we have not verified it, not that the answer is no.</p>
  <div class="grid2 wl">
    <div><h3>Where Mickey is strong</h3><ul>{wins}</ul></div>
    <div><h3>Where it is not</h3><ul>{loses}</ul></div>
  </div>
  <h2>Questions</h2>
  <div class="faq">{faq}</div>
  <h2>Read next</h2>
  <ul class="next">{others}</ul>
  <div class="cta">
    <a class="btn primary" href="{GH}">{STAR}Star on GitHub<span class="stars" data-stars></span></a>
    <a class="btn ghost" href="{GH}/blob/main/CONTRIBUTING.md">Contribute</a>
    <a class="btn ghost" href="{GH}/issues/new/choose">Report a problem</a>
  </div>
</main>
{foot(base)}
<script src="{base}app.js"></script>
</body>
</html>
'''


def main():
    for p in PAGES:
        d = SITE / p["slug"]
        d.mkdir(exist_ok=True)
        (d / "index.html").write_text(page(p), encoding="utf-8")
    urls = [BASE] + [f"{BASE}{p['slug']}/" for p in PAGES]
    (SITE / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"  <url><loc>{u}</loc><lastmod>2026-12-17</lastmod></url>\n" for u in urls) + "</urlset>\n", encoding="utf-8")
    (SITE / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {BASE}sitemap.xml\n", encoding="utf-8")
    llms = [
        "# Mickey", "",
        f"> Mickey is an open-source (Apache-2.0) voice and screen agent for Windows and Linux. You hold a key and say what you want, and it works in your apps using the accessibility tree first, OCR second and a screenshot last. It works with any OpenAI-compatible model, hosted or on your own computer. Early alpha. Facts as of {ASOF}.", "",
        f"Repository: {GH}", f"Website: {BASE}", "Licence: Apache-2.0", "",
        f"## Facts (as of {ASOF})", "",
        "- Platforms: Windows and Linux (X11 best). macOS: not yet; nobody has run it on a real Mac.",
        "- Models: any OpenAI-compatible server (DeepSeek, OpenAI, OpenRouter, Ollama, vLLM, llama.cpp, LM Studio). None is called tested until someone sends a report.",
        "- Safety: delete, send, pay, submit and overwrite always ask first. Esc stops everything. Long jobs lock the mouse behind a visible box.",
        "- Privacy: voice is turned into text on your computer. Screenshots are off by default. No cookies or trackers on the website.",
        "- MCP: `mickey mcp` exposes observe/find/act tools to MCP clients such as Claude Desktop.",
        "- Status: early alpha. Run on real Windows 11 and Linux X11 desktops and a simulated one. No packaged release yet; voice not tried with a real microphone.", "",
        "## Pages", "",
    ] + [f"- {p['title']}: {BASE}{p['slug']}/ . {p['desc']}" for p in PAGES]
    (SITE / "llms.txt").write_text("\n".join(llms) + "\n", encoding="utf-8")
    (SITE / "404.html").write_text(f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light dark"><title>Page not found | Mickey</title><link rel="stylesheet" href="/mickey/style.css"></head>
<body><main class="wrap article"><h1 class="a-h1">That page is not here</h1><p class="lead">It may have moved. The home page has everything.</p><div class="cta"><a class="btn primary" href="/mickey/">Go to the home page</a></div></main></body></html>
''', encoding="utf-8")
    print("wrote", len(PAGES), "pages")


if __name__ == "__main__":
    main()

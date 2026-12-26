"""The website (site/): it works offline, loads nothing from other sites, tracks nothing, and says only what is true."""
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class Scan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.imgs, self.external_loads, self.text = [], [], [], []
        self.title = ""
        self._t = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for k in ("src", "href", "srcset"):
            if a.get(k):
                self.refs.append((tag, k, a[k]))
                if k != "href" or tag == "link":
                    if tag in ("script", "img", "source", "link", "iframe") and a[k].startswith(("http://", "https://", "//")) and a.get("rel") != "canonical":
                        self.external_loads.append((tag, a[k]))
        if tag == "img":
            self.imgs.append(a)
        if tag == "title":
            self._t = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._t = False

    def handle_data(self, d):
        if self._t:
            self.title += d
        self.text.append(d)


def served(path: str) -> bool:
    """Is this path on the published site? site/assets/ is assets/web/, copied in by the Pages workflow."""
    if path.startswith("assets/"):
        return (ROOT / "assets" / "web" / path[len("assets/"):]).is_file()
    return (SITE / path).is_file() or (SITE / path / "index.html").is_file() or (path in ("", ".") and (SITE / "index.html").is_file())


def scan():
    p = Scan(); p.feed((SITE / "index.html").read_text(encoding="utf-8")); return p


class SiteTest(unittest.TestCase):
    def test_every_local_file_it_points_at_exists(self):
        for tag, k, v in scan().refs:
            if v.startswith(("http://", "https://", "mailto:", "#")):
                continue
            for part in v.split(","):
                path = part.strip().split(" ")[0].split("?")[0].split("#")[0]   # a link to a tab (#freefall) is the page itself
                if path:
                    self.assertTrue(served(path), f"<{tag} {k}={v!r}> is missing")

    def test_it_loads_nothing_from_other_sites_and_tracks_nothing(self):
        self.assertEqual(scan().external_loads, [])
        everything = (SITE / "index.html").read_text(encoding="utf-8") + (SITE / "app.js").read_text(encoding="utf-8") + (SITE / "style.css").read_text(encoding="utf-8")
        for bad in ("googletagmanager", "google-analytics", "gtag(", "plausible", "hotjar", "facebook.net", "fonts.googleapis", "@import url(http"):
            self.assertNotIn(bad, everything, bad)
        self.assertNotIn("document.cookie", everything)
        self.assertNotIn("localStorage", everything)

    def test_the_script_talks_only_to_githubs_release_api_and_sends_no_identifiers(self):
        js = (SITE / "app.js").read_text(encoding="utf-8")
        urls = set(re.findall(r"https?://[^\"'\s)]+", js))
        self.assertTrue(all(u.startswith(("https://api.github.com/repos/", "https://github.com/")) for u in urls), urls)
        self.assertIn("credentials: \"omit\"", js)
        self.assertIn("no-referrer", js)

    def test_images_have_alt_text_and_the_page_has_one_h1(self):
        p = scan()
        for a in p.imgs:
            self.assertIn("alt", a, a.get("src"))
        html = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"<h1[ >]", html)), 1)

    def test_it_says_only_what_is_true_today(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        import html as _h
        text = _h.unescape(re.sub(r"<[^>]+>", " ", html))
        # no model is called tested until someone sends a report
        for cell in re.findall(r'<span class="nt">([^<]+)</span>', html):
            self.assertTrue(cell.lower().startswith("not tested"), cell)
        # macOS has no download until it has been run on a real Mac
        i = html.index("macOS</h3>")
        mac = html[i - 200: i + 900]
        self.assertIn("No Mac build yet", mac)
        self.assertNotIn("<a class=\"btn primary\"", mac)
        self.assertIn("illustration", text.lower())
        self.assertIn("not a screen recording", text.lower())
        for hype in ("fastest", "best-in-class", "#1", "beats"):
            self.assertNotIn(hype, text.lower())

    def test_the_download_buttons_start_on_the_releases_page_so_they_work_without_javascript(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        cards = re.findall(r'<article class="card" data-os="(\w+)">.*?data-link href="([^"]+)"', html, re.S)
        self.assertEqual({o for o, _ in cards}, {"windows", "linux"})
        for _, href in cards:
            self.assertEqual(href, "https://github.com/Shankaraa/mickey/releases/latest")
        self.assertEqual(html.count('href="https://github.com/Shankaraa/mickey/releases">All releases</a>'), 2)

    def test_every_extra_page_is_dated_links_home_loads_nothing_external_and_never_says_no_when_it_means_not_checked(self):
        pages = sorted(SITE.glob("*/index.html"))
        self.assertGreaterEqual(len(pages), 6)
        for f in pages:
            html = f.read_text(encoding="utf-8")
            p = Scan(); p.feed(html)
            self.assertEqual(p.external_loads, [], f)
            self.assertEqual(len(re.findall(r"<h1[ >]", html)), 1, f)
            self.assertIn("Dec 2026", html, f)
            self.assertIn('rel="canonical"', html, f)
            for tag, k, v in p.refs:
                if v.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target = (f.parent / v.split("#")[0].split("?")[0]).resolve()
                rel = target.relative_to(SITE.resolve()).as_posix() if target.is_relative_to(SITE.resolve()) else None
                self.assertTrue(served(rel) if rel is not None else target.exists(), f"{f.parent.name}: {v}")
            low = re.sub(r"<[^>]+>", " ", html).lower()
            for hype in ("fastest", "best-in-class", "#1", "beats", "trusted by"):
                self.assertNotIn(hype, low, f"{f.parent.name}: {hype}")

    def test_sitemap_lists_every_page_and_llms_txt_exists(self):
        sm = (SITE / "sitemap.xml").read_text(encoding="utf-8")
        for f in SITE.glob("*/index.html"):
            if 'http-equiv="refresh"' in f.read_text(encoding="utf-8"):
                self.assertNotIn(f"/mickey/{f.parent.name}/", sm)   # an old address that now sends you on
            else:
                self.assertIn(f"/mickey/{f.parent.name}/", sm)
        self.assertTrue((SITE / "llms.txt").read_text(encoding="utf-8").startswith("# Mickey"))
        self.assertIn("Sitemap:", (SITE / "robots.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

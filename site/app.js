/* Fills the download buttons from the latest published GitHub release, in the visitor's own browser.
   One request to api.github.com, no cookies, no tracking, nothing sent but the request itself.
   If there is no release yet, or the request fails, the page says so and the links go to the releases page. */
(function () {
  "use strict";
  var REPO = "Shankaraa/mickey";
  var RELEASES = "https://github.com/" + REPO + "/releases";
  var line = document.getElementById("release-line");
  var main = document.getElementById("cta-main");
  var note = document.getElementById("cta-note");
  if (!line && !main) return; // pages without download buttons do not need the release

  function platform() {
    var p = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || navigator.userAgent || "").toLowerCase();
    if (p.indexOf("win") !== -1) return "windows";
    if (p.indexOf("mac") !== -1) return "macos";
    if (p.indexOf("linux") !== -1 || p.indexOf("x11") !== -1) return "linux";
    return "other";
  }
  function size(bytes) { return bytes ? " (" + (bytes / 1048576).toFixed(0) + " MB)" : ""; }
  function pick(assets, res) {
    for (var i = 0; i < res.length; i++) {
      for (var j = 0; j < assets.length; j++) if (res[i].test(assets[j].name)) return assets[j];
    }
    return null;
  }

  function none(why) {
    if (line) line.textContent = why;
  }

  fetch("https://api.github.com/repos/" + REPO + "/releases/latest", { headers: { Accept: "application/vnd.github+json" }, referrerPolicy: "no-referrer", credentials: "omit" })
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (rel) {
      var assets = rel.assets || [];
      var win = pick(assets, [/windows.*setup\.exe$/i, /windows.*\.zip$/i]);
      var lin = pick(assets, [/\.AppImage$/i]);
      var sums = pick(assets, [/^SHA256SUMS$/]);
      var cards = document.querySelectorAll("#downloads .card[data-os]");
      var box = document.getElementById("downloads");
      if (box) box.hidden = false;
      for (var i = 0; i < cards.length; i++) {
        var os = cards[i].getAttribute("data-os");
        var a = os === "windows" ? win : os === "linux" ? lin : null;
        var link = cards[i].querySelector("[data-link]");
        var meta = cards[i].querySelector("[data-meta]");
        if (a && link) {
          link.href = a.browser_download_url;
          link.textContent = "Download latest stable" + size(a.size);
          if (meta) meta.textContent = a.name;
        } else if (link) {
          link.href = rel.html_url || RELEASES;
          link.textContent = "See this release";
          if (meta) meta.textContent = "No " + (os === "windows" ? "Windows" : "Linux") + " file in " + rel.tag_name + " yet.";
        }
      }
      if (line) {
        line.innerHTML = "";
        line.appendChild(document.createTextNode("Latest release: " + rel.tag_name + ". "));
        var n = document.createElement("a"); n.href = rel.html_url; n.textContent = "Release notes"; line.appendChild(n);
        if (sums) { line.appendChild(document.createTextNode(" · ")); var c = document.createElement("a"); c.href = sums.browser_download_url; c.textContent = "Checksums"; line.appendChild(c); }
      }
      var os = platform(), best = os === "windows" ? win : os === "linux" ? lin : null;
      if (main) {
        if (best) { main.href = best.browser_download_url; main.textContent = "Download for " + (os === "windows" ? "Windows" : "Linux"); }
        else { main.href = "#start"; main.textContent = os === "macos" ? "Not on Mac yet" : "Get started"; }
      }
      if (note) note.textContent = rel.tag_name + (rel.prerelease ? " (pre-release)" : "") + ". Early alpha. It will meet apps it can't handle yet.";
    })
    .catch(function (e) {
      if (String(e && e.message) !== "404") none("The latest release could not be read just now. The releases page has it.");
    });

  // Small touches. None of them stores anything or sends anything.
  var theme = document.getElementById("theme");
  if (theme) theme.addEventListener("click", function () {
    var root = document.documentElement;
    var dark = root.getAttribute("data-theme") === "dark";
    root.setAttribute("data-theme", dark ? "light" : "dark");
  });
  var copy = document.querySelector("[data-copy]");
  if (copy) copy.addEventListener("click", function () {
    var text = copy.parentNode.querySelector("code").innerText.replace(/\s+#.*$/gm, "");
    var done = function () { copy.textContent = "Copied"; setTimeout(function () { copy.textContent = "Copy"; }, 1600); };
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () {}); else done();
  });
  if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { threshold: 0.12 });
    document.querySelectorAll(".tile, .steps li, .faces figure, .shots, .table, .code, .col, .card, .glowbox, .chips, .faq").forEach(function (el) { el.classList.add("reveal"); io.observe(el); });
  }
})();
/* Shows the live GitHub star count next to the Star buttons. One request to api.github.com from the visitor's own browser.
   Nothing is shown if it fails or the count is zero. */
(function () {
  "use strict";
  var els = document.querySelectorAll("[data-stars]");
  if (!els.length) return;
  fetch("https://api.github.com/repos/Shankaraa/mickey", { headers: { Accept: "application/vnd.github+json" }, referrerPolicy: "no-referrer", credentials: "omit" })
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (repo) {
      var n = repo && repo.stargazers_count;
      if (!n) return;
      var t = n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "k" : String(n);
      for (var i = 0; i < els.length; i++) els[i].textContent = t;
    })
    .catch(function () {});
})();

/* Contributors: names only (no avatars, so nothing else is loaded), straight from GitHub; bots left out. */
(function () {
  var ul = document.getElementById("people");
  if (!ul) return;
  fetch("https://api.github.com/repos/Shankaraa/mickey/contributors?per_page=60", { headers: { Accept: "application/vnd.github+json" }, referrerPolicy: "no-referrer", credentials: "omit" })
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (list) {
      list.forEach(function (c) {
        if (!c || c.type !== "User" || !/^[A-Za-z0-9-]+$/.test(c.login || "")) return;
        var li = document.createElement("li"), a = document.createElement("a");
        a.href = "https://github.com/" + c.login; a.textContent = c.login; a.rel = "noopener";
        li.appendChild(a); ul.appendChild(li);
      });
    })
    .catch(function () {});
})();

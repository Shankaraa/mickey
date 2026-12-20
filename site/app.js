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
    var os = platform();
    if (main) {
      main.textContent = "Install from source";
      main.href = "https://github.com/" + REPO + "#get-started";
    }
    var ghost = document.getElementById("cta-ghost");
    if (ghost) ghost.style.display = "none";
    if (note) note.textContent = "There is no download yet: " + why.toLowerCase().replace(/\.$/, "") + ". Early alpha.";
  }

  fetch("https://api.github.com/repos/" + REPO + "/releases/latest", { headers: { Accept: "application/vnd.github+json" }, referrerPolicy: "no-referrer", credentials: "omit" })
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (rel) {
      var assets = rel.assets || [];
      var win = pick(assets, [/windows.*setup\.exe$/i, /windows.*\.zip$/i]);
      var lin = pick(assets, [/\.AppImage$/i]);
      var sums = pick(assets, [/^SHA256SUMS$/]);
      var cards = document.querySelectorAll("#downloads .card[data-os]");
      for (var i = 0; i < cards.length; i++) {
        var os = cards[i].getAttribute("data-os");
        var a = os === "windows" ? win : os === "linux" ? lin : null;
        var link = cards[i].querySelector("[data-link]");
        var meta = cards[i].querySelector("[data-meta]");
        if (a && link) {
          link.href = a.browser_download_url;
          link.textContent = "Download" + size(a.size);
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
        else { main.href = "#download"; main.textContent = os === "macos" ? "Not on Mac yet" : "Download"; }
      }
      if (note) note.textContent = rel.tag_name + (rel.prerelease ? " (pre-release)" : "") + ". Early alpha. It will meet apps it can't handle yet.";
    })
    .catch(function (e) {
      none(String(e && e.message) === "404" ? "No release has been published yet." : "The latest release could not be read just now.");
    });
})();

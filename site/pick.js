/* The live pick. Its body is a picture; the lens light and the symbol are drawn on top. All the symbols sit together inside an SVG
   "goo" filter (blur, then a sharp cut), so when one fades out as the next fades in they melt into each other like liquid: the M
   flows into the microphone, and the microphone into the bars, the ring, the tick. Nothing here is stored or sent anywhere. */
(function () {
  "use strict";
  var FACES = {
    off: { g: "m" }, idle: { g: "mic", c: "#ffffff", dark: 1 }, listening: { g: "bars", c: "#ffffff", dark: 1 },
    thinking: { g: "ring", c: "#ffffff", dark: 1 }, stopped: { g: "square", c: "#ffffff", dark: 1 },
    asking: { g: "bang", c: "#ff8a4c" }, locked: { g: "lock", c: "#ff8a4c" }, done: { g: "tick", c: "#4cc38a" },
    error: { g: "cross", c: "#e85a5a" }, fast: { g: "bolt", c: "#3a86ff" }, eye: { g: "eye", c: "#2dd4bf" }, heart: { g: "heart", c: "#ef5b7a" }
  };
  var LABEL = {
    off: ["Off", "Black glass, waiting"], idle: ["Awake", "The M flows into a microphone"], listening: ["Listening", "Four bars follow your voice"],
    thinking: ["Thinking", "A ring turns while it plans"], asking: ["Asking you", "Orange: it needs your OK"], done: ["Done", "Green: finished and checked"],
    error: ["Went wrong", "Red, with a plain message"], stopped: ["Stopped", "You pressed Esc or moved the mouse"],
    locked: ["Mouse locked", "For a long drawing; any key unlocks"], fast: ["Fast mode", "Blue: a practised reflex fired"],
    eye: ["Third eye", "Teal: your webcam hints where you look"]
  };
  var GLYPHS = ["m", "mic", "bars", "ring", "tick", "cross", "bang", "square", "lock", "bolt", "eye", "heart"];
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var NS = "http://www.w3.org/2000/svg";
  // pictures are found next to this script, so a page in a folder (demo/) gets the same pick
  var BASE = (function () { var sc = document.currentScript; return sc && sc.src ? sc.src.replace(/[^\/]*$/, "") : ""; })();

  function build(el) {
    el.innerHTML = "";
    var body = document.createElement("img");
    body.className = "pk-body"; body.src = BASE + "assets/pick-body.png?v=3"; body.alt = "";
    var lens = document.createElement("span"); lens.className = "pk-lens";
    var lit = document.createElement("span"); lit.className = "pk-lit";
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "pk-sym"); svg.setAttribute("viewBox", "0 0 100 100"); svg.setAttribute("aria-hidden", "true");
    var g = document.createElementNS(NS, "g");        // the goo filter goes on only while a symbol is changing (see set)
    GLYPHS.forEach(function (n) {
      var im = document.createElementNS(NS, "image");
      im.setAttribute("href", BASE + "assets/glyph/" + n + ".png"); im.setAttribute("data-g", n);
      im.setAttribute("x", "0"); im.setAttribute("y", "0"); im.setAttribute("width", "100"); im.setAttribute("height", "100");
      g.appendChild(im);
    });
    svg.appendChild(g); lens.appendChild(lit); lens.appendChild(svg);
    el._goo = g;
    el.appendChild(body); el.appendChild(lens);
    el._timer = 0;
  }

  function set(el, face) {
    var f = FACES[face] || FACES.off, prev = el.getAttribute("data-face");
    if (prev === face && el._built) return;
    el._built = true;
    el.setAttribute("data-face", face);
    clearTimeout(el._timer);
    // melt: switch the liquid on for the change, then off again so the resting symbol stays crisp
    if (el._goo && prev && !reduced) {
      el._goo.setAttribute("filter", "url(#goo)");
      clearTimeout(el._gooT);
      el._gooT = setTimeout(function () { el._goo.removeAttribute("filter"); }, 950);
    }
    var glyphs = el.querySelectorAll("image");
    for (var i = 0; i < glyphs.length; i++) glyphs[i].classList.toggle("on", glyphs[i].getAttribute("data-g") === f.g);
    var light = function () {
      if (f.c) el.style.setProperty("--c", f.c);
      el.classList.toggle("lit", !!f.c);
      el.classList.toggle("darkg", !!f.dark);
    };
    // waking from off: the symbol melts first, on the dark lens; then the light blooms from the middle
    if (prev === "off" && f.c && !reduced) { el.classList.remove("lit", "darkg"); el._timer = setTimeout(light, 750); }
    else light();
  }

  window.mickeyPick = { set: set, build: build };      // lets a test page drive a pick; it stores and sends nothing
  var picks = document.querySelectorAll("[data-pick]");
  for (var i = 0; i < picks.length; i++) { build(picks[i]); set(picks[i], picks[i].getAttribute("data-pick")); }

  // the hero pick walks through the states in the order Mickey would: wake, listen, think, done, fast, and back to sleep
  var hero = document.querySelector("[data-cycle]");
  if (hero && !reduced) {
    var seq = hero.getAttribute("data-cycle").split(" "), k = 0;
    var hold = { off: 2400, idle: 2000, listening: 1900, thinking: 1700, done: 1800, fast: 1800 };
    (function next() { set(hero, seq[k]); var h = hold[seq[k]] || 1800; k = (k + 1) % seq.length; setTimeout(next, h); })();
  } else if (hero) set(hero, "idle");

  // the companion: pick a state from the list, or let it walk through them
  var big = document.getElementById("big-pick"), list = document.getElementById("states"), now = document.getElementById("now");
  if (big && list) {
    var btns = list.querySelectorAll("button[data-face]"), auto = !reduced, n = 0;
    var show = function (face) {
      set(big, face);
      for (var j = 0; j < btns.length; j++) btns[j].classList.toggle("on", btns[j].getAttribute("data-face") === face);
      if (now && LABEL[face]) {
        now.innerHTML = "";
        var b = document.createElement("b"); b.textContent = LABEL[face][0];
        now.appendChild(b); now.appendChild(document.createTextNode(" " + LABEL[face][1]));
      }
    };
    var pickIt = function () { auto = false; show(this.getAttribute("data-face")); };
    for (var j = 0; j < btns.length; j++) { btns[j].addEventListener("click", pickIt); btns[j].addEventListener("mouseenter", pickIt); }
    show("off");
    if (auto) (function walk() { if (!auto) return; n = (n + 1) % btns.length; show(btns[n].getAttribute("data-face")); setTimeout(walk, 2100); })();
  }

  // the illustrated request: type, listen, think, fly to Export PDF, click, done
  var stage = document.getElementById("stage"), sp = document.getElementById("stage-pick"), typed = document.getElementById("typed"),
      target = document.getElementById("target"), toast = document.getElementById("toast");
  if (stage && sp && typed && target) {
    var full = typed.textContent;
    var at = function (x, y) { sp.style.transform = "translate(" + x + "px," + y + "px)"; };
    var home = function () {
      var bar = typed.getBoundingClientRect(), s = stage.getBoundingClientRect();
      return [bar.right - s.left + 16, bar.top - s.top - 4];
    };
    var aim = function () {
      var t = target.getBoundingClientRect(), s = stage.getBoundingClientRect(), w = sp.offsetWidth;
      return [t.left - s.left + t.width * 0.5 - w * 0.42, t.top - s.top + t.height * 0.5 - w * 0.11];
    };
    if (reduced) {
      var p = aim(); sp.style.transition = "none"; at(p[0], p[1]); set(sp, "done"); if (toast) toast.classList.add("show");
    } else {
      var run = function () {
        if (toast) toast.classList.remove("show");
        target.classList.remove("press");
        sp.style.transition = "none"; typed.textContent = "";
        var h = home(); at(h[0], h[1]); set(sp, "off");
        setTimeout(function () { set(sp, "listening"); }, 500);
        var c = 0;
        setTimeout(function type() {
          typed.textContent = full.slice(0, ++c);
          var hh = home(); sp.style.transition = "none"; at(hh[0], hh[1]);
          if (c < full.length) { setTimeout(type, 55); return; }
          setTimeout(function () { set(sp, "thinking"); }, 300);
          setTimeout(function () { sp.style.transition = ""; set(sp, "idle"); var a = aim(); at(a[0], a[1]); }, 1600);
          setTimeout(function () { target.classList.add("press"); set(sp, "done"); if (toast) toast.classList.add("show"); }, 2900);
          setTimeout(function () { target.classList.remove("press"); }, 3200);
          setTimeout(run, 6600);
        }, 1500);
      };
      if ("IntersectionObserver" in window) {
        var started = false;
        new IntersectionObserver(function (es) { if (!started && es[0].isIntersecting) { started = true; run(); } }, { threshold: 0.25 }).observe(stage);
      } else run();
    }
  }

  // the mouse pointer: a live pick follows the mouse; over anything you can click it wakes, and a click is a tick
  if (!reduced && window.matchMedia("(pointer: fine)").matches) {
    var cur = document.createElement("div");
    cur.className = "pick cursor-pick away"; cur.setAttribute("aria-hidden", "true");
    build(cur); set(cur, "off"); document.body.appendChild(cur);
    document.documentElement.classList.add("live-cursor");
    var HX = 0.4219 * 44, HY = 0.11 * 44, hot = false, clickT = 0;
    window.addEventListener("pointermove", function (e) {
      cur.classList.remove("away");
      cur.style.transform = "translate(" + (e.clientX - HX) + "px," + (e.clientY - HY) + "px)";
      var t = e.target && e.target.closest ? e.target.closest("a, button, summary, [data-face]") : null;
      hot = !!t;
      if (!clickT) set(cur, hot ? "idle" : "off");
    }, { passive: true });
    window.addEventListener("pointerdown", function () {
      set(cur, "done"); clearTimeout(clickT);
      clickT = setTimeout(function () { clickT = 0; set(cur, hot ? "idle" : "off"); }, 650);
    });
    document.documentElement.addEventListener("mouseleave", function () { cur.classList.add("away"); });
    window.addEventListener("blur", function () { cur.classList.add("away"); });
  }
})();

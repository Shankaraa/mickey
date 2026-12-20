/* The demo's scenes. Everything is simulated on this page: no microphone, no network, nothing stored. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var desk = $("desk"), pointer = $("pointer"), caption = $("caption");
  var P = window.mickeyPick || { set: function () {} };
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var run = 0, auto = true, current = "type", speaking = false;
  var ORDER = ["type", "talk", "safe", "always"];
  if (/[?&]still\b/.test(location.search)) document.documentElement.classList.add("x-still");

  // ------------------------------------------------------------------------------------------------ helpers
  function wait(ms, t) {
    return new Promise(function (ok, no) { setTimeout(function () { t === run ? ok() : no("cancelled"); }, reduced ? Math.min(ms, 600) : ms); });
  }
  function say(s) { caption.textContent = s; }
  function face(el, f) { P.set(el, f); }
  function show(el) { el.hidden = false; void el.offsetWidth; el.classList.add("x-show"); }
  function hide(el) {
    el.classList.remove("x-show", "x-glow", "x-aurora");
    setTimeout(function () { if (!el.classList.contains("x-show")) el.hidden = true; }, 280);
  }
  function hideNow(el) { el.classList.remove("x-show", "x-glow", "x-aurora"); el.hidden = true; }
  function rel(el) {
    var d = desk.getBoundingClientRect(), r = el.getBoundingClientRect();
    return { x: r.left - d.left, y: r.top - d.top, w: r.width, h: r.height, cx: r.left - d.left + r.width / 2, cy: r.top - d.top + r.height / 2 };
  }
  var at = { x: 0, y: 0 };
  function pointTo(x, y, instant) {
    var w = pointer.offsetWidth;
    at = { x: x, y: y };
    if (instant) pointer.style.transition = "none";
    pointer.style.transform = "translate(" + (x - 0.4219 * w) + "px," + (y - 0.11 * w) + "px)";
    if (instant) { void pointer.offsetWidth; pointer.style.transition = ""; }
  }
  function pointAt(el, instant) { var r = rel(el); pointTo(r.cx, r.cy, instant); }
  function ring(el, warn) {
    var r = rel(el), g = $("ring");
    g.hidden = false; g.style.left = r.cx + "px"; g.style.top = r.cy + "px";
    g.classList.toggle("x-warn", !!warn); g.classList.remove("x-go"); void g.offsetWidth; g.classList.add("x-go");
  }
  function press(el) { el.classList.add("x-press"); setTimeout(function () { el.classList.remove("x-press"); }, 260); }
  function place(el, x, y) {
    var dw = desk.clientWidth, dh = desk.clientHeight, w = el.offsetWidth, h = el.offsetHeight;
    el.style.left = Math.max(12, Math.min(dw - w - 12, x)) + "px";
    el.style.top = Math.max(12, Math.min(dh - h - 12, y)) + "px";
  }
  function nearPointer(el, dx, dy) { place(el, at.x + (dx || 18), at.y + (dy || 22)); }

  // the pill
  var pill = $("pill");
  function pillShow(text, state) {
    $("pill-text").textContent = text;
    pill.className = "x-g x-pill x-show x-" + state + (state === "acting" || state === "thinking" ? " x-busy" : "");
    if (state === "listening") pill.classList.add("x-glow");
    face($("pill-pick"), { acting: "idle", thinking: "thinking", listening: "listening", stopped: "stopped", asking: "asking", done: "done", locked: "locked", fast: "fast" }[state] || "idle");
    pill.hidden = false;
    nearPointer(pill);
  }

  // the bar
  var bar = $("bar"), typed = $("typed"), ftext = typed.parentNode, send = $("send"), shine = $("shine");
  function barReset(ctx, heard) {
    typed.textContent = ""; ftext.classList.remove("x-has"); send.classList.remove("x-on"); $("hint").textContent = "";
    $("bar-ctx").textContent = ctx; bar.querySelector(".x-bar-chip").classList.toggle("x-heard", !!heard);
    bar.classList.toggle("x-compact", !!heard);
    face($("bar-pick"), heard ? "listening" : "idle");
  }
  function shineGo() {
    var f = bar.querySelector(".x-field"), r = f.offsetTop + f.offsetHeight - 1;
    shine.style.top = r + "px"; shine.style.left = (f.offsetLeft + 30) + "px";
    shine.classList.remove("x-go"); void shine.offsetWidth; shine.classList.add("x-go");
  }
  async function typeIt(text, t) {
    ftext.classList.add("x-has");
    for (var i = 1; i <= text.length; i++) {
      typed.textContent = text.slice(0, i);
      send.classList.add("x-on");
      if (i % 3 === 0) shineGo();
      await wait(48 + Math.random() * 40, t);
    }
  }
  async function flowIn(text, t) {
    ftext.classList.add("x-has");
    var words = text.split(" ");
    for (var i = 0; i < words.length; i++) {
      var s = document.createElement("span"); s.className = "x-word"; s.textContent = (i ? " " : "") + words[i];
      typed.appendChild(s); send.classList.add("x-on"); shineGo();
      await wait(120, t);
    }
  }
  function expandFrom(src, el) {
    // the bar grows out of the pill (or the capsule): its glass opens from the source's shape, then what is on it appears
    var a = src.getBoundingClientRect();
    el.hidden = false; el.style.transition = "none"; el.classList.add("x-show");
    var b = el.getBoundingClientRect();
    var r = a.height / 2;
    var from = "inset(" + (a.top - b.top) + "px " + (b.right - a.right) + "px " + (b.bottom - a.bottom) + "px " + (a.left - b.left) + "px round " + r + "px)";
    var kids = Array.prototype.slice.call(el.children);
    kids.forEach(function (k) { k.style.opacity = "0"; k.style.transition = "opacity .25s ease"; });
    if (!reduced && el.animate) el.animate([{ clipPath: from }, { clipPath: "inset(0 0 0 0 round 28px)" }], { duration: 420, easing: "cubic-bezier(.2,.8,.2,1)" });
    setTimeout(function () { kids.forEach(function (k) { k.style.opacity = ""; }); el.style.transition = ""; }, reduced ? 0 : 300);
  }

  // a voice: the bars follow a made-up level
  function voice() {
    var t = performance.now() / 1000;
    [["pill-bars", "pill"], ["aura-bars", "aura"]].forEach(function (pair) {
      var bars = $(pair[0]).children;
      for (var i = 0; i < bars.length; i++) {
        var lv = speaking ? 0.35 + 0.6 * Math.abs(Math.sin(t * 6.3 + i * 1.3)) * (0.55 + 0.45 * Math.sin(t * 2.1 + i)) : 0.12 + 0.06 * Math.sin(t * 3 + i);
        bars[i].style.height = Math.round(20 + 80 * Math.max(0, Math.min(1, lv))) + "%";
      }
    });
    requestAnimationFrame(voice);
  }
  function youSay(text) { var s = $("said"); s.textContent = "“" + text + "”"; show(s); }

  function reset() {
    ["bar", "pill", "plan", "confirm", "offer", "lockbox", "snack", "aura", "said"].forEach(function (id) { hideNow($(id)); });
    ["r1001", "r1003", "r1004"].forEach(function (id) { $(id).classList.remove("x-sel", "x-gone"); });
    var sg = $("sign"); sg.classList.remove("x-drawing"); void sg.offsetWidth;
    var steps = document.querySelectorAll("#plan li"); for (var i = 0; i < steps.length; i++) steps[i].classList.remove("x-done");
    speaking = false;
    face(pointer, "off");
  }

  // ------------------------------------------------------------------------------------------------ the scenes
  var SCENES = {
    type: async function (t) {
      reset();
      pointTo(desk.clientWidth * 0.36, desk.clientHeight * 0.36, true);
      say("Press the hotkey where you are working. The bar opens at your pointer.");
      await wait(700, t);
      face(pointer, "idle");
      barReset("Acme Billing · pointing at “INV-1003”", false);
      nearPointer(bar, -40, 24); show(bar);
      await wait(900, t);
      say("Type what you want. The send button lights up, and Enter runs it.");
      await typeIt("export invoice 1003 as pdf", t);
      $("hint").textContent = "You'll see the plan before anything risky.";
      await wait(900, t);
      press(send); await wait(250, t); hide(bar);
      pillShow("Thinking…", "thinking"); face(pointer, "thinking");
      say("It reads the screen and works out the steps.");
      await wait(1500, t);
      hide(pill); show($("plan"));
      say("More than one step? You see the plan first. Run, or Cancel.");
      await wait(2300, t);
      press($("run")); await wait(250, t); hide($("plan"));
      var steps = document.querySelectorAll("#plan li");
      face(pointer, "idle"); pointAt($("r1003"));
      pillShow("Selecting INV-1003", "acting");
      say("Now it works: the pick moves the real mouse, and a ring marks each click.");
      await wait(1100, t); ring($("r1003")); $("r1003").classList.add("x-sel"); steps[1].classList.add("x-done");
      await wait(700, t);
      pointAt($("t-export")); face(pointer, "fast");
      pillShow("Clicking “Export PDF”  ·  from memory", "acting");
      await wait(1150, t); ring($("t-export")); press($("t-export"));
      say("Blue means a reflex: it has done this before, so it doesn't need the model.");
      await wait(1200, t);
      hide(pill); face(pointer, "done");
      $("snack-text").textContent = "Exported INV-1003 as a PDF"; $("snack-meta").textContent = "3 steps · 1.2 s"; show($("snack"));
      say("Done. A thumbs up teaches it; next time it runs from memory.");
      await wait(3200, t);
      hide($("snack")); face(pointer, "off");
      await wait(800, t);
    },

    talk: async function (t) {
      reset();
      pointTo(desk.clientWidth * 0.3, desk.clientHeight * 0.42, true);
      await wait(500, t);
      face(pointer, "listening");
      pillShow("Listening…", "listening"); speaking = true;
      say("Hold the talk key and say it. The bars follow your voice, and the edge lights up.");
      youSay("Open the March report and email it to finance");
      await wait(2800, t);
      speaking = false; hide($("said"));
      pillShow("Writing it down…", "thinking"); pill.classList.add("x-glow"); pill.classList.remove("x-busy");
      face(pointer, "thinking");
      say("Let go. It writes down what you said, on your computer.");
      await wait(1300, t);
      barReset("Heard you · Enter to run it, or fix it first", true);
      place(bar, parseFloat(pill.style.left) - 10, parseFloat(pill.style.top) - 10);
      expandFrom(pill, bar); hideNow(pill); bar.classList.add("x-glow");
      face(pointer, "idle");
      say("No new box: the pill grows into the text box, and your words flow in.");
      await wait(350, t);
      await flowIn("open the March report and email it to finance", t);
      await wait(700, t); bar.classList.remove("x-glow");
      say("Check it, fix a word if it misheard, press Enter. Nothing runs on a mishearing.");
      await wait(3000, t);
      hide(bar); face(pointer, "off");
      await wait(700, t);
    },

    safe: async function (t) {
      reset();
      pointTo(desk.clientWidth * 0.3, desk.clientHeight * 0.3, true);
      await wait(400, t);
      face(pointer, "idle");
      pillShow("Finding INV-1001", "acting");
      say("Ask it to delete an invoice.");
      pointAt($("t-delete"));
      await wait(1200, t);
      ring($("t-delete"), true); face(pointer, "asking"); hide(pill);
      var c = $("confirm"); show(c); place(c, at.x - c.offsetWidth * 0.55, at.y + 26);
      say("Anything that can't be undone asks first, names the exact button, and paints it red.");
      await wait(3000, t);
      press($("cancel")); await wait(250, t); hide(c);
      face(pointer, "stopped"); pillShow("Stopped. Nothing was deleted.", "stopped");
      say("Cancel, Esc, or a nudge of the mouse stops it at once.");
      await wait(2400, t);
      hide(pill); face(pointer, "off");
      await wait(600, t);
    },

    always: async function (t) {
      reset();
      var sg = $("sign");
      pointTo(desk.clientWidth * 0.2, desk.clientHeight * 0.74, true);
      await wait(400, t);
      face(pointer, "locked");
      pillShow("Signing the invoice", "acting"); show($("lockbox"));
      say("A long drawing locks the mouse, so a bump can't spoil it. Any key unlocks.");
      sg.classList.add("x-drawing");
      var path = $("sig"), len = path.getTotalLength(), svg = path.ownerSVGElement;
      for (var i = 0; i <= 24; i++) {
        var p = path.getPointAtLength(len * i / 24), m = svg.getScreenCTM(), d = desk.getBoundingClientRect();
        pointTo(p.x * m.a + m.e - d.left, p.y * m.d + m.f - d.top, true);
        await wait(100, t);
      }
      hide($("lockbox")); hide(pill); face(pointer, "done");
      $("snack-text").textContent = "Signed INV-1004"; $("snack-meta").textContent = "1 step · 2.4 s"; show($("snack"));
      await wait(1500, t); hide($("snack"));
      var o = $("offer"); show(o); o.classList.add("x-glow", "x-aurora"); face(pointer, "idle");
      say("When the lock ends, Mickey offers to keep listening. Say yes, press Enter, or click.");
      await wait(2000, t);
      youSay("Yes"); await wait(900, t); press($("keep")); await wait(250, t);
      hide(o); hide($("said"));
      var a = $("aura"); show(a); a.classList.add("x-glow", "x-aurora"); face($("aura-pick"), "listening"); face(pointer, "off");
      say("Always listen: the edge drifts purple, blue, pink and green while it waits for you.");
      await wait(2600, t);
      speaking = true; youSay("Export invoice 1004 as PDF");
      await wait(2200, t); speaking = false; hide($("said"));
      barReset("Heard you", true);
      var ar = rel(a);
      bar.hidden = false; place(bar, (desk.clientWidth - bar.offsetWidth) / 2, ar.y - bar.offsetHeight - 14);
      expandFrom(a, bar); bar.classList.add("x-glow", "x-aurora");
      say("Each sentence grows out of the capsule into the text box, and runs.");
      await wait(350, t);
      await flowIn("export invoice 1004 as pdf", t);
      await wait(1000, t); hide(bar);
      face(pointer, "fast"); pointAt($("t-export"));
      pillShow("Clicking “Export PDF”  ·  from memory", "acting");
      await wait(1150, t); ring($("t-export")); press($("t-export"));
      await wait(800, t); hide(pill); face(pointer, "done");
      $("snack-text").textContent = "Exported INV-1004 as a PDF"; $("snack-meta").textContent = "2 steps · 0.9 s";
      $("snack").classList.add("x-up"); show($("snack"));
      await wait(2400, t); hide($("snack")); setTimeout(function () { $("snack").classList.remove("x-up"); }, 300);
      say("The talk key, or the close button, turns it off.");
      await wait(1200, t); press($("aura-close")); await wait(300, t); hide(a); face(pointer, "off");
      await wait(1000, t);
    }
  };

  // ------------------------------------------------------------------------------------------------ the player
  var tabs = document.querySelectorAll("[data-scene]");
  function mark(name) { for (var i = 0; i < tabs.length; i++) tabs[i].setAttribute("aria-selected", tabs[i].getAttribute("data-scene") === name ? "true" : "false"); }
  async function play(name) {
    var t = ++run;
    current = name; mark(name);
    try {
      await SCENES[name](t);
      if (auto && t === run) play(ORDER[(ORDER.indexOf(name) + 1) % ORDER.length]);
    } catch (e) { if (e !== "cancelled") throw e; }
  }
  for (var i = 0; i < tabs.length; i++) tabs[i].addEventListener("click", function () { auto = true; setPlay(true); play(this.getAttribute("data-scene")); });
  var playBtn = $("play");
  function setPlay(on) {
    playBtn.setAttribute("aria-label", on ? "Pause" : "Play");
    playBtn.querySelector("use").setAttribute("href", on ? "#d-pause" : "#d-play");
  }
  playBtn.addEventListener("click", function () {
    auto = !auto; setPlay(auto);
    if (auto) play(current); else run++;
  });

  // the look: dark or light, for the desk and the page together
  var looks = document.querySelectorAll("[data-look]");
  function look(name) {
    desk.setAttribute("data-look", name);
    for (var i = 0; i < looks.length; i++) if (looks[i].tagName === "BUTTON") looks[i].classList.toggle("x-on", looks[i].getAttribute("data-look") === name);
  }
  for (var j = 0; j < looks.length; j++) if (looks[j].tagName === "BUTTON") looks[j].addEventListener("click", function () {
    var n = this.getAttribute("data-look"); look(n); document.documentElement.setAttribute("data-theme", n);
  });
  function pageLook() {
    var a = document.documentElement.getAttribute("data-theme");
    return a || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  }
  look(pageLook());
  new MutationObserver(function () { look(pageLook()); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  voice();
  // start when the desk comes into view (or straight away if it already is)
  var started = false;
  function start() { if (!started) { started = true; play("type"); } }
  var r0 = desk.getBoundingClientRect();
  if (r0.top < window.innerHeight * 0.8 && r0.bottom > 0) start();
  else if ("IntersectionObserver" in window) {
    new IntersectionObserver(function (es) { if (es[0].isIntersecting) start(); }, { threshold: 0.3 }).observe(desk);
  } else start();
})();

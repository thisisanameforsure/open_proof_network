// F38-T4 (R8; D-36 v3.54), F36-T8: the settled page's video, and the switch between it and the paper.
//
// The page carries one section.watch[data-manifest] whose attribute is the SHA-256 the merged
// explanation record names for the video's manifest. The manifest lives in the site's own media store
// at /media/<sha256>.json; this script fetches it, hashes the bytes it received and compares. Only
// when they match does it use the manifest's times ({id, start, rows: [{id, start}]}, in seconds): on
// the listed parts, the transcript's lines and the paper's labels, each of which then moves the video
// there. When the fetch fails, the browser cannot hash, or the bytes hash to anything else, the player
// is hidden and the page says "The video is unavailable." Nothing from the manifest is ever read as
// markup: every value is set as text or as a number.
//
// The switch shows one of the two views and changes nothing else: no load, no jump. It keeps the
// reader's place both ways, and the address says #video while the video is shown. Without this script
// both views are on the page, the paper first, and the switch is not shown.
(function () {
  "use strict";
  var section = document.querySelector("section.watch[data-manifest]");
  if (!section) { return; }
  var want = section.getAttribute("data-manifest") || "";
  var player = section.querySelector(".watch-player");
  var video = section.querySelector("video");
  var gone = section.querySelector(".watch-unavailable");

  function unavailable() {
    if (video) {
      video.pause();
      video.removeAttribute("src");
      video.load();
    }
    if (player) { player.hidden = true; }
    if (gone) { gone.hidden = false; }
    each(".watch-card, .watch-segments, .watch-caption", function (e) { e.hidden = true; }, section);
  }

  function hex(buffer) {
    var bytes = new Uint8Array(buffer);
    var out = "";
    for (var i = 0; i < bytes.length; i++) {
      out += (bytes[i] < 16 ? "0" : "") + bytes[i].toString(16);
    }
    return out;
  }

  function clock(seconds) {
    var s = Math.floor(seconds);
    var m = Math.floor(s / 60);
    var r = s % 60;
    return m + ":" + (r < 10 ? "0" : "") + r;
  }

  // A time set before the video knows its own length is dropped by the browser, so a jump taken
  // that early waits for the metadata and then moves.
  function seek(start) {
    moved = true;
    function go() {
      video.currentTime = start;
      var playing = video.play();
      if (playing && typeof playing.catch === "function") { playing.catch(function () {}); }
    }
    if (video.readyState >= 1) { go(); return; }
    video.addEventListener("loadedmetadata", go, { once: true });
  }

  function each(q, f, root) { Array.prototype.forEach.call((root || document).querySelectorAll(q), f); }

  // -- the two views ---------------------------------------------------------------------------------

  var bar = document.querySelector(".view-switch");
  var tabs = { paper: document.getElementById("tab-paper"), video: document.getElementById("tab-video") };
  var views = { paper: document.getElementById("paper"), video: document.getElementById("video") };
  var says = document.querySelector(".switch-says");
  var shown = null;
  var place = null;       // where the paper was left: {y, part}
  var starts = [];        // the checked manifest's parts, in order: {id, start, li}
  var current = null;     // the part the video stands in
  var played = false;     // whether it has played since the reader left the paper
  var moved = false;      // whether the reader has put the video anywhere yet

  function partAt(t) {
    var found = null;
    starts.forEach(function (p) { if (t >= p.start - 0.05) { found = p; } });
    return found;
  }

  // The passage in view: the last label with a part whose passage starts above the middle of the
  // window. At the top of the paper there is none, and the video stays where it is.
  function passageInView() {
    var found = null;
    each("#paper .mk-wrap", function (w) {
      var a = w.querySelector("a.mk-time");
      var row = w.closest(".p-row") || w;
      if (a && row.checkVisibility() && row.getBoundingClientRect().top < window.innerHeight * 0.5) { found = a; }
    });
    return found && found.getBoundingClientRect().bottom > -window.innerHeight * 2 ? found : null;
  }

  function tint(part) {
    each("#paper .mk-wrap", function (w) {
      var a = w.querySelector("a.mk-time");
      w.classList.toggle("told", Boolean(part && a && a.getAttribute("href") === "#part-" + part));
    });
  }

  function show(name) {
    if (!bar || name === shown) { return; }
    shown = name;
    ["paper", "video"].forEach(function (k) {
      views[k].hidden = k !== name;
      tabs[k].setAttribute("aria-selected", k === name ? "true" : "false");
      tabs[k].tabIndex = k === name ? 0 : -1;
    });
    if (says) { says.textContent = says.getAttribute("data-" + name); }
    history.replaceState(null, "", name === "video" ? "#video" : location.pathname + location.search);
  }

  // The bar's own place in the page, so a view can start beneath it: while it is stuck, its box says
  // where the window is, not where the bar belongs.
  function barTop() {
    var fence = document.querySelector(".views > .fence");
    return fence.getBoundingClientRect().bottom + window.scrollY;
  }

  function toVideo(part) {
    if (shown === "paper") { played = false; place = { y: window.scrollY, part: current ? current.id : null }; }
    var stuck = window.scrollY > barTop();
    show("video");
    if (stuck) { window.scrollTo(0, barTop()); }
    if (part) { seek(part.start); }
  }

  function toPaper(gid) {
    if (video) { video.pause(); }
    show("paper");
    var now = current ? current.id : null;
    var first = now ? document.querySelector('#paper a.mk-time[href="#part-' + now + '"]') : null;
    var target = gid ? document.getElementById("group-" + gid) : null;
    if (now && (played || moved)) { tint(now); }
    if (!target && place && (!played || place.part === now)) { window.scrollTo(0, place.y); return; }
    if (!target && first) { target = first; }
    if (target) {
      var fold = target.closest("details.fold");
      if (fold) { fold.open = true; }
      (target.closest(".p-row") || target.closest(".mk-wrap") || target).scrollIntoView({ block: "start" });
    } else if (place) {
      window.scrollTo(0, place.y);
    }
  }

  if (bar && tabs.paper && tabs.video && views.paper && views.video) {
    bar.hidden = false;
    tabs.paper.addEventListener("click", function () { if (shown !== "paper") { toPaper(null); } });
    tabs.video.addEventListener("click", function () {
      if (shown === "video") { return; }
      var a = passageInView();
      var id = a ? a.getAttribute("href").slice("#part-".length) : null;
      var part = starts.filter(function (p) { return p.id === id; })[0] || null;
      // in the part the video already stands in there is nothing to move to
      var go = part && !(current && current.id === part.id) ? part : null;
      toVideo(null);
      if (go) { stand(go.start); if (place) { place.part = go.id; } }
    });
    bar.addEventListener("keydown", function (ev) {
      if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft") { return; }
      var other = shown === "paper" ? "video" : "paper";
      tabs[other].click();
      tabs[other].focus();
    });
    document.addEventListener("click", function (ev) {
      var a = ev.target.closest ? ev.target.closest("a") : null;
      var href = a ? a.getAttribute("href") || "" : "";
      if (href.indexOf("#part-") === 0) {
        ev.preventDefault();
        var id = href.slice("#part-".length);
        toVideo(starts.filter(function (p) { return p.id === id; })[0] || null);
        if (place) { place.part = id; }
      } else if (a && href.indexOf("#group-") === 0 && views.video.contains(a)) {
        ev.preventDefault();
        toPaper(href.slice("#group-".length));
      } else if (href === "#paper") {
        ev.preventDefault();
        toPaper(null);
        bar.scrollIntoView({ block: "start" });
      }
    });
    var asked = location.hash;
    show(asked === "#video" || asked.indexOf("#part-") === 0 ? "video" : "paper");
    if (asked && asked !== "#video") { history.replaceState(null, "", asked); }
    if (asked === "#video") { bar.scrollIntoView({ block: "start" }); }
    window.addEventListener("hashchange", function () {
      if (location.hash === "#video") { toVideo(null); }
    });
  }

  // -- the player ------------------------------------------------------------------------------------

  // Move without playing: the reader switched views and has not asked for sound.
  function stand(start) {
    moved = true;
    function go() { video.currentTime = start; mark(start); }
    if (video.readyState >= 1) { go(); return; }
    video.addEventListener("loadedmetadata", go, { once: true });
  }

  function mark(t) {
    var part = partAt(t);
    if (part !== current) {
      if (current) { current.li.classList.remove("now"); current.li.removeAttribute("aria-current"); }
      current = part;
      if (part) { part.li.classList.add("now"); part.li.setAttribute("aria-current", "true"); }
    }
    starts.forEach(function (p) {
      var done = Math.max(0, Math.min(1, (t - p.start) / (p.end - p.start)));
      if (p.bar) { p.bar.style.width = (done * 100).toFixed(1) + "%"; }
    });
  }

  function timeButton(start, label) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "watch-jump";
    button.textContent = clock(start);
    button.setAttribute("aria-label", "Play from " + clock(start) + (label ? ": " + label : ""));
    button.addEventListener("click", function () { seek(start); });
    return button;
  }

  function isTime(v) { return typeof v === "number" && isFinite(v) && v >= 0; }

  function partItem(id) {
    var items = section.querySelectorAll(".watch-parts > li[data-part]");
    for (var i = 0; i < items.length; i++) {
      if (items[i].getAttribute("data-part") === id) { return items[i]; }
    }
    return null;
  }

  function rowItem(id) {
    var items = section.querySelectorAll(".watch-transcript li[data-row]");
    for (var i = 0; i < items.length; i++) {
      if (items[i].getAttribute("data-row") === id) { return items[i]; }
    }
    return null;
  }

  function jumps(manifest) {
    var parts = manifest && Array.isArray(manifest.parts) ? manifest.parts : [];
    parts.forEach(function (p) {
      if (!p || typeof p.id !== "string" || !isTime(p.start)) { return; }
      var li = partItem(p.id);
      if (!li || li.querySelector(".watch-jump")) { return; }
      var head = li.querySelector(".watch-part-head") || li;
      var title = li.querySelector(".watch-part-title");
      head.insertBefore(timeButton(p.start, title ? title.textContent : ""), head.firstChild);
      starts.push({ id: p.id, start: p.start, li: li });
      (Array.isArray(p.rows) ? p.rows : []).forEach(function (r) {
        var row = r && typeof r.id === "string" && isTime(r.start) ? rowItem(r.id) : null;
        if (row && !row.querySelector(".watch-jump")) {
          row.insertBefore(document.createTextNode(" "), row.firstChild);
          row.insertBefore(timeButton(r.start, ""), row.firstChild);
        }
      });
    });
    starts.sort(function (a, b) { return a.start - b.start; });
    var line = section.querySelector(".watch-segments");
    starts.forEach(function (p, i) {
      p.end = i + 1 < starts.length ? starts[i + 1].start : Math.max(p.start + 1, lasts());
      if (!line) { return; }
      var seg = document.createElement("span");
      seg.style.flexGrow = String(Math.max(0.1, p.end - p.start));
      p.bar = document.createElement("i");
      seg.appendChild(p.bar);
      line.appendChild(seg);
    });
    if (line && starts.length) { line.hidden = false; }
    each("a.mk-time", function (a) {
      var id = a.getAttribute("href").slice("#part-".length);
      var part = starts.filter(function (p) { return p.id === id; })[0];
      if (part) { a.querySelector(".mk-at").textContent = clock(part.start); }
    });
    section.classList.add("times-ready");
    if (moved || video.currentTime > 0) { mark(video.currentTime); }
  }

  function lasts() { return isFinite(video.duration) ? video.duration : Number(section.getAttribute("data-seconds")) || 0; }

  function controls() {
    var card = section.querySelector(".watch-card");
    if (card) {
      card.hidden = false;
      card.addEventListener("click", function () { seek(video.currentTime); video.focus(); });
      video.addEventListener("play", function () { card.hidden = true; });
    }
    video.addEventListener("play", function () { played = true; });
    video.addEventListener("timeupdate", function () { if (!video.paused || moved) { mark(video.currentTime); } });
    video.addEventListener("seeked", function () {
      moved = true;
      mark(video.currentTime);
      if (card && video.currentTime > 0) { card.hidden = true; }
    });
    // The caption stands under the picture, whose foot carries drawings; in full screen there is no
    // page under it, so the browser's own captions take over.
    var caption = section.querySelector(".watch-caption");
    var track = video.textTracks && video.textTracks[0];
    if (!caption || !track) { return; }
    function say() {
      var cues = track.activeCues ? Array.prototype.slice.call(track.activeCues) : [];
      caption.textContent = cues.map(function (c) { return c.text.replace(/<[^>]*>/g, ""); }).join(" ");
    }
    function where(full) { track.mode = full ? "showing" : "hidden"; say(); }
    track.addEventListener("cuechange", say);
    document.addEventListener("fullscreenchange", function () { where(document.fullscreenElement === video); });
    video.addEventListener("webkitbeginfullscreen", function () { where(true); });
    video.addEventListener("webkitendfullscreen", function () { where(false); });
    caption.hidden = false;
    where(false);
  }

  if (!/^[0-9a-f]{64}$/.test(want) || !video || !window.crypto || !window.crypto.subtle) {
    unavailable();
    return;
  }
  controls();
  var ready = fetch("/media/" + want + ".json")
    .then(function (r) {
      if (!r.ok) { throw new Error("manifest " + r.status); }
      return r.arrayBuffer();
    })
    .then(function (buffer) {
      return window.crypto.subtle.digest("SHA-256", buffer).then(function (digest) {
        if (hex(digest) !== want) { throw new Error("manifest differs from the record"); }
        return JSON.parse(new TextDecoder("utf-8").decode(buffer));
      });
    })
    .then(function (manifest) { jumps(manifest); return manifest; });
  ready.catch(unavailable);

  // F39-T5: what the questions script (questions.js, loaded after this one) may use. `ready`
  // settles once the manifest above is checked and its times are on the page; it rejects when the
  // video is unavailable, and then that script does nothing. Nothing else of this file is shared.
  window.OPNWatch = {
    section: section,
    video: video,
    ready: ready,
    seek: seek,
    clock: clock,
    hex: hex,
    current: function () { return current; },
    length: lasts
  };
})();

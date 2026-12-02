// F38-T4 (R8; D-36 v3.54): the Watch section's manifest check. The problem page carries one
// section.watch[data-manifest] whose attribute is the SHA-256 the merged explanation record names
// for the video's manifest. The manifest lives in the site's own media store at
// /media/<sha256>.json; this script fetches it, hashes the bytes it received and compares. Only
// when they match does it read the manifest's parts[] ({id, start} in seconds) and put a time
// button on each listed part, which moves the video to that time. When the fetch fails, the
// browser cannot hash, or the bytes hash to anything else, the player is hidden and the page says
// "The video is unavailable." Nothing from the manifest is ever read as markup: every value is set
// as text or as a number.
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
    function go() {
      video.currentTime = start;
      var playing = video.play();
      if (playing && typeof playing.catch === "function") { playing.catch(function () {}); }
    }
    if (video.readyState >= 1) { go(); return; }
    video.addEventListener("loadedmetadata", go, { once: true });
  }

  function partItem(id) {
    var items = section.querySelectorAll(".watch-parts > li[data-part]");
    for (var i = 0; i < items.length; i++) {
      if (items[i].getAttribute("data-part") === id) { return items[i]; }
    }
    return null;
  }

  function jumps(manifest) {
    var parts = manifest && Array.isArray(manifest.parts) ? manifest.parts : [];
    parts.forEach(function (p) {
      if (!p || typeof p.id !== "string" || typeof p.start !== "number") { return; }
      if (!isFinite(p.start) || p.start < 0) { return; }
      var li = partItem(p.id);
      if (!li || li.querySelector(".watch-jump")) { return; }
      var head = li.querySelector(".watch-part-head") || li;
      var title = li.querySelector(".watch-part-title");
      var button = document.createElement("button");
      button.type = "button";
      button.className = "watch-jump";
      button.textContent = clock(p.start);
      button.setAttribute(
        "aria-label",
        "Play from " + clock(p.start) + (title ? ": " + title.textContent : "")
      );
      button.addEventListener("click", function () { seek(p.start); });
      head.insertBefore(button, head.firstChild);
    });
    section.classList.add("watch-checked");
  }

  if (!/^[0-9a-f]{64}$/.test(want) || !video || !window.crypto || !window.crypto.subtle) {
    unavailable();
    return;
  }
  fetch("/media/" + want + ".json")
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
    .then(jumps)
    .catch(unavailable);
})();

// F39-T5 (R9-R13; D-36 v3.56): questions on the video.
//
// The page already lists, with no script, every answer on the record under its part (settled.py):
// the question, who asked, who signed it or that nobody has, the prose, the clip's words and a
// plain link to the clip. This script turns that list into three things, and adds viewers'
// questions to it:
//
//   marks   a "?n" on the player's bar where questions are pinned;
//   panel   the questions of the part that is playing (every part's, before anything has played),
//           each with its time, who asked, and "Watch answer" / "Read" or "Not answered yet";
//   pop-in  the answer's clip in the player's place, under a line that says where the video was
//           left and a control that goes back there.
//
// Nothing here starts until watch.js has checked the video's manifest against the record
// (window.OPNWatch.ready); if that fails this script does nothing and the page stays as it reads
// without script. An answer's own times (its length, which line is being spoken) are used only
// after its manifest's SHA-256 is checked the same way; otherwise the answer is offered as prose
// only (R11). Viewers' questions come from the network service; when it does not answer, the
// record's answers, the marks and the pop-in all still work and the ask area says so (R9).
//
// Every string a viewer wrote, and every string the service sent, is set as text. The only markup
// reused is the page's own: a question, its prose and its lines are copied from the server-rendered
// list by cloning those elements.
(function () {
  "use strict";
  var W = window.OPNWatch;
  var panel = document.getElementById("questions");
  if (!W || !W.ready || !panel) { return; }
  var section = W.section;
  var video = W.video;
  var main = section.querySelector(".watch-main");
  if (!main) { return; }
  var target = panel.getAttribute("data-target") || "";
  var head = panel.getAttribute("data-explanation") || "";

  var CANNOT = "Questions cannot be asked right now.";
  // F40 (D-36 v3.57): a question may start a draft answer, which a model writes from the question
  // and the record, without the asker's name, for the problem's stewards to review.
  var FINE = "Posted under your GitHub name. A steward or curator can hide a question. " +
    "An AI system may read your question, without your name, to draft an answer for the " +
    "stewards to review.";
  var DRAFTING = "A draft answer is being made for this problem's stewards to review.";
  // A refusal is shown as the service says it: its messages are written for a reader, and it
  // knows what the page does not (how long the question was, which limit was met). These are
  // the page's words for a refusal that comes with none.
  var REFUSALS = {
    "question-invalid": "A question is 10 to 300 characters on one line.",
    "rate-limited": "You have asked as many questions as one person may for now. Try again later.",
    "row-unknown": "The video has changed since this page loaded. Reload the page and ask again.",
    "no-explanation": "The video has changed since this page loaded. Reload the page and ask again.",
    "answer-unknown": "This answer is no longer shown. Reload the page.",
    "question-unknown": "That question is no longer listed. Reload the page.",
    "not-yours": "Only the person who asked, a steward or a curator can hide a question."
  };
  // A refusal of what the page sent, not of what the viewer wrote: the service's message names
  // a field of the request, which is no use to a reader.
  var MALFORMED = "This could not be sent as the page had it. Reload the page and try again.";

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }
  function button(cls, text, on) {
    var b = el("button", cls, text);
    b.type = "button";
    b.addEventListener("click", on);
    return b;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function each(q, f, root) { Array.prototype.forEach.call(root.querySelectorAll(q), f); }
  function isTime(v) { return typeof v === "number" && isFinite(v) && v >= 0; }
  function quiet(p) { if (p && typeof p.catch === "function") { p.catch(function () {}); } }
  function service() {
    var O = window.OPN;
    return O && typeof O.call === "function" ? O : null;
  }

  // -- the video's parts and lines, from the manifest watch.js checked ---------------------------------

  var parts = [];   // {id, start, title}, in order
  var rows = [];    // {id, start, part}, in order

  function partById(id) { return parts.filter(function (p) { return p.id === id; })[0] || null; }
  function rowById(id) { return rows.filter(function (r) { return r.id === id; })[0] || null; }
  function rowAt(t) {
    var found = rows.length ? rows[0] : null;
    rows.forEach(function (r) { if (t >= r.start - 0.05) { found = r; } });
    return found;
  }

  function readManifest(manifest) {
    var titles = {};
    each(".watch-parts > li[data-part]", function (li) {
      var title = li.querySelector(".watch-part-title");
      titles[li.getAttribute("data-part")] = title ? title.textContent : "";
    }, section);
    (manifest && Array.isArray(manifest.parts) ? manifest.parts : []).forEach(function (p) {
      if (!p || typeof p.id !== "string" || !isTime(p.start) || !(p.id in titles)) { return; }
      parts.push({ id: p.id, start: p.start, title: titles[p.id] });
      (Array.isArray(p.rows) ? p.rows : []).forEach(function (r) {
        if (r && typeof r.id === "string" && isTime(r.start)) {
          rows.push({ id: r.id, start: r.start, part: p.id });
        }
      });
    });
    parts.sort(function (a, b) { return a.start - b.start; });
    rows.sort(function (a, b) { return a.start - b.start; });
  }

  // -- the answers on the record, from the page's own list ---------------------------------------------

  var answers = [];   // {hash, part, row, want, video, captions, li, t, ok, times, seconds}
  var byHash = {};

  function readAnswers() {
    each(".q-static .q-item[data-answer]", function (li) {
      var a = {
        hash: li.getAttribute("data-answer") || "",
        part: li.getAttribute("data-part") || "",
        row: li.getAttribute("data-row") || "",
        want: li.getAttribute("data-manifest") || "",
        video: li.getAttribute("data-video") || "",
        captions: li.getAttribute("data-captions") || "",
        li: li,
        t: null,
        ok: null,       // null while its manifest is being checked, then true or false
        times: [],      // its lines' starts, from the checked manifest: {id, start}
        seconds: null   // its length, from the checked manifest
      };
      var row = rowById(a.row);
      var part = partById(a.part);
      a.t = row ? row.start : part ? part.start : null;
      answers.push(a);
      byHash[a.hash] = a;
    }, section);
  }

  // R11: an answer's times are used only when the bytes of its manifest hash to what the record
  // names. A manifest that is missing, differs or cannot be read leaves the answer as prose.
  function check(a) {
    if (!/^[0-9a-f]{64}$/.test(a.want)) { a.ok = false; return Promise.resolve(); }
    return fetch("/media/" + a.want + ".json")
      .then(function (r) {
        if (!r.ok) { throw new Error("manifest " + r.status); }
        return r.arrayBuffer();
      })
      .then(function (buffer) {
        return window.crypto.subtle.digest("SHA-256", buffer).then(function (digest) {
          if (W.hex(digest) !== a.want) { throw new Error("manifest differs from the record"); }
          return JSON.parse(new TextDecoder("utf-8").decode(buffer));
        });
      })
      .then(function (m) {
        var times = [];
        (m && Array.isArray(m.parts) ? m.parts : []).forEach(function (p) {
          (p && Array.isArray(p.rows) ? p.rows : []).forEach(function (r) {
            if (r && typeof r.id === "string" && isTime(r.start)) { times.push({ id: r.id, start: r.start }); }
          });
        });
        times.sort(function (x, y) { return x.start - y.start; });
        a.times = times;
        a.seconds = m && isTime(m.seconds) ? m.seconds : null;
        a.ok = true;
      })
      .catch(function () { a.ok = false; });
  }

  // -- viewers' questions, from the service ----------------------------------------------------------

  var svc = { state: "loading", login: "", mod: false, verdicts: {}, questions: [] };

  // One question as the page will use it, or null when it cannot be placed. Its part is the
  // manifest's for its line, never the service's word; its time is its own only when it was asked
  // on the video this page plays, else its line's start.
  function clean(q) {
    if (!q || typeof q.id !== "string" || typeof q.text !== "string") { return null; }
    var row = typeof q.row === "string" ? rowById(q.row) : null;
    var part = row ? partById(row.part) : typeof q.part === "string" ? partById(q.part) : null;
    if (!part) { return null; }
    var t = q.explanation === head && isTime(q.t) ? q.t : row ? row.start : part.start;
    return {
      id: q.id,
      text: q.text,
      by: typeof q.by === "string" ? q.by : "",
      part: part.id,
      t: t,
      same: typeof q.same === "number" && isFinite(q.same) ? q.same : 1,
      iSame: q.i_same === true,
      mine: q.mine === true,
      answer: typeof q.answer === "string" ? q.answer : null
    };
  }

  function load() {
    var O = service();
    if (!O) { svc.state = "down"; return Promise.resolve(); }
    return O.call("GET", "/explanations/questions?target_id=" + encodeURIComponent(target)).then(function (r) {
      var d = r.data;
      if (r.status !== 200 || !d || typeof d.signed_in !== "boolean" || !Array.isArray(d.questions)) {
        svc.state = "down";
        return;
      }
      svc.state = d.signed_in ? "in" : "out";
      svc.login = typeof d.login === "string" ? d.login : "";
      svc.mod = d.may_moderate === true;
      svc.verdicts = d.verdicts && typeof d.verdicts === "object" ? d.verdicts : {};
      svc.questions = d.questions.map(clean).filter(Boolean);
    }, function () { svc.state = "down"; });
  }

  function refuse(out, result) {
    var data = result && result.data && typeof result.data === "object" ? result.data : {};
    var code = typeof data.error === "string" ? data.error : "";
    var field = data.details && typeof data.details.field === "string" ? data.details.field : "";
    var signedOut = result && result.status === 401;
    if (!signedOut && (code === "arguments-invalid" || code === "unknown-field" ||
        (code === "question-invalid" && field && field !== "text"))) {
      out.textContent = MALFORMED;
      return;
    }
    if (!signedOut && typeof data.message !== "string" &&
        Object.prototype.hasOwnProperty.call(REFUSALS, code)) {
      out.textContent = REFUSALS[code];
      return;
    }
    var O = service();
    if (O && typeof O.refusal === "function") { O.refusal(out, result); return; }
    out.textContent = CANNOT;
  }

  // -- what is listed where ----------------------------------------------------------------------------

  // A part's entries in time order: each answer on the record with the viewers' questions it
  // answers, then each viewer's question nothing shown answers.
  function entriesOf(pid) {
    var out = [];
    answers.forEach(function (a) {
      if (a.part !== pid) { return; }
      out.push({
        key: "a:" + a.hash, part: pid, t: a.t, a: a,
        also: svc.questions.filter(function (q) { return q.answer === a.hash; })
      });
    });
    svc.questions.forEach(function (q) {
      if (q.part === pid && !(q.answer && byHash[q.answer])) {
        out.push({ key: "q:" + q.id, part: pid, t: q.t, q: q });
      }
    });
    out.sort(function (x, y) { return x.t - y.t; });
    return out;
  }

  function allEntries() {
    var out = [];
    parts.forEach(function (p) { out = out.concat(entriesOf(p.id)); });
    return out;
  }

  // -- the panel ---------------------------------------------------------------------------------------

  var title = el("h3", "q-title");
  var list = el("ol", "q-entries");
  var askBox = el("div", "q-ask");
  // F40-R22: for a steward of this problem or a curator, the way to the Studio, where a draft
  // answer to these questions is read, changed and signed. One link for the panel; shown only
  // once the service has said the viewer may moderate here, which is who the Studio is for.
  var studio = el("p", "q-studio");
  studio.hidden = true;
  var studioLink = el("a", "", "Open the Studio");
  studioLink.href = "/problems/" + encodeURIComponent(target) + "/studio/";
  studio.appendChild(studioLink);
  studio.appendChild(document.createTextNode(" to read, change and sign draft answers."));
  var marks = el("div", "q-marks");
  var bar = el("div", "q-bar");
  var barList = button("q-bar-list", "", function () {
    setOpen(!panel.classList.contains("open"));
    if (panel.classList.contains("open")) { panel.scrollIntoView({ block: "nearest" }); }
  });
  var barAsk = button("q-bar-ask", "", function () { setOpen(true); toAsk(); });
  var forced = null;     // a part a mark asked the panel to show, until the video has moved there
  var version = 0;       // counts changes to what is listed
  var drawn = null;      // what the list last drew: part and version
  var marksDrawn = -1;   // the version the marks last drew
  var askDrawn = null;   // the service state the ask area last drew
  var ask = { pinned: null, follows: null, input: null, chip: null, out: null, follow: null, link: null, none: null };

  // On a phone the panel is folded under the two buttons until one of them opens it; on a wide
  // window it is always shown and this changes nothing a reader sees.
  function setOpen(open) {
    panel.classList.toggle("open", open);
    barList.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function changed() { version += 1; sync(); }

  function shownPart() {
    var cur = W.current();
    return forced || (cur ? cur.id : null);
  }

  function who(q) {
    return "asked by " + (q.by || "a viewer") + (q.same > 1 ? " · " + q.same + " have this question" : "");
  }

  function entry(e) {
    var li = el("li", "q-entry");
    li.setAttribute("data-key", e.key);
    var at = button("watch-jump q-time", W.clock(e.t), function () { W.seek(e.t); });
    at.setAttribute("aria-label", "Play from " + W.clock(e.t));
    li.appendChild(at);
    var box = el("div", "q-main");
    var acts = el("p", "q-acts");
    var out = el("p", "q-out");
    out.setAttribute("role", "status");
    if (e.a) {
      var a = e.a;
      box.appendChild(a.li.querySelector(".q-question").cloneNode(true));
      box.appendChild(a.li.querySelector(".q-who").cloneNode(true));
      if (e.also.length) {
        var also = el("ul", "q-also");
        e.also.forEach(function (q) {
          var item = el("li");
          item.appendChild(el("span", "q-also-text", q.text));
          item.appendChild(el("span", "q-also-who", " " + who(q)));
          if (svc.state === "in" && (svc.mod || q.mine)) {
            item.appendChild(document.createTextNode(" "));
            item.appendChild(button("q-link q-hide", "Hide", function () { hide(q, out); }));
          }
          also.appendChild(item);
        });
        box.appendChild(also);
      }
      if (a.ok) {
        acts.appendChild(button(
          "btn btn-secondary btn-small q-watch",
          "Watch answer" + (a.seconds !== null ? " · " + W.clock(a.seconds) : ""),
          function () { open(a, "video"); }
        ));
      }
      acts.appendChild(button("q-link q-readit", "Read", function () { open(a, "read"); }));
    } else {
      var q = e.q;
      box.appendChild(el("p", "q-question", q.text));
      box.appendChild(el("p", "q-who", who(q)));
      acts.appendChild(el("span", "q-none", "Not answered yet"));
      if (svc.state === "in" && !q.mine && !q.iSame) {
        acts.appendChild(button("q-link q-same", "Same question", function () { same(q, out); }));
      }
      if (svc.state === "in" && (svc.mod || q.mine)) {
        acts.appendChild(button("q-link q-hide", "Hide", function () { hide(q, out); }));
      }
    }
    box.appendChild(acts);
    box.appendChild(out);
    li.appendChild(box);
    return li;
  }

  function focusEntry(key) {
    var found = null;
    each(".q-entry", function (li) { if (li.getAttribute("data-key") === key) { found = li; } }, list);
    var control = found ? found.querySelector(".q-acts button") || found.querySelector("button") : null;
    if (control) { control.focus(); }
    return Boolean(control);
  }

  function drawList(pid) {
    var active = document.activeElement;
    var held = active && list.contains(active) && active.closest(".q-entry");
    var key = held ? held.getAttribute("data-key") : null;
    clear(list);
    var n = 0;
    (pid ? [pid] : parts.map(function (p) { return p.id; })).forEach(function (id) {
      var found = entriesOf(id);
      if (!found.length) { return; }
      n += found.length;
      if (!pid) { list.appendChild(el("li", "q-part", partById(id).title)); }
      found.forEach(function (e) { list.appendChild(entry(e)); });
    });
    title.textContent = (pid ? "Questions in this part · " : "Questions on this video · ") + n;
    if (!n) {
      list.appendChild(el("li", "q-empty", pid ? "No questions in this part yet." : "No questions yet."));
    }
    barList.textContent = "? " + n + (n === 1 ? " question" : " questions") + (pid ? " here" : "");
    if (key) { focusEntry(key); }
  }

  // -- marks on the bar --------------------------------------------------------------------------------

  // One mark for the questions pinned within a twentieth of the video of each other, at the first
  // of them. A mark moves the video there and shows the panel on those questions.
  function drawMarks() {
    clear(marks);
    var total = W.length();
    var all = allEntries().sort(function (x, y) { return x.t - y.t; });
    marks.hidden = !total || !all.length;
    if (marks.hidden) { return; }
    var groups = [];
    all.forEach(function (e) {
      var last = groups[groups.length - 1];
      if (last && e.t - last.t <= total * 0.05) { last.items.push(e); } else { groups.push({ t: e.t, items: [e] }); }
    });
    groups.forEach(function (g) {
      var n = g.items.length;
      var mark = button("q-mark", "?" + n, function () {
        forced = g.items[0].part;
        W.seek(g.t);
        setOpen(true);
        sync();
        focusEntry(g.items[0].key);
      });
      mark.setAttribute("aria-label", n + (n === 1 ? " question at " : " questions at ") + W.clock(g.t));
      var at = Math.max(0, Math.min(1, g.t / total)) * 100;
      mark.style.left = "min(" + at.toFixed(2) + "%, calc(100% - 34px))";
      marks.appendChild(mark);
    });
  }

  // -- asking ------------------------------------------------------------------------------------------

  function askTime() { return ask.pinned !== null ? ask.pinned : video.currentTime || 0; }

  function chip() {
    var at = W.clock(askTime());
    if (ask.chip) { ask.chip.textContent = "at " + at; }
    barAsk.textContent = "Ask at " + at;
  }

  function followLine() {
    if (!ask.follow) { return; }
    clear(ask.follow);
    var a = ask.follows ? byHash[ask.follows] : null;
    ask.follow.hidden = !a;
    if (!a) { return; }
    ask.follow.appendChild(document.createTextNode("A follow-up to: "));
    var q = a.li.querySelector(".q-question").cloneNode(true);
    var quoted = el("span", "q-follow-q");
    while (q.firstChild) { quoted.appendChild(q.firstChild); }
    ask.follow.appendChild(quoted);
    ask.follow.appendChild(document.createTextNode(" "));
    ask.follow.appendChild(button("q-link q-unfollow", "Not a follow-up", function () {
      ask.follows = null;
      ask.pinned = null;
      followLine();
      chip();
    }));
  }

  function send(sendButton) {
    var O = service();
    var text = ask.input.value.trim();
    if (!O || !text) { ask.input.focus(); return; }
    // To a tenth of a second, and never past the length the record gives: the service refuses a
    // time after the end, and rounding up at the very end would be one.
    var t = Math.round(askTime() * 10) / 10;
    var cap = Number(section.getAttribute("data-seconds")) || W.length();
    if (cap > 0 && t > cap) { t = Math.floor(cap * 10) / 10; }
    var row = rowAt(t);
    if (!row) { ask.out.textContent = CANNOT; return; }
    var body = { target_id: target, row: row.id, t: t, text: text };
    if (ask.follows) { body.follows = ask.follows; }
    sendButton.disabled = true;
    ask.out.textContent = "";
    O.call("POST", "/explanations/questions", body).then(function (r) {
      sendButton.disabled = false;
      if (!r.ok) { refuse(ask.out, r); return; }
      var q = clean(r.data && r.data.question) || clean({
        id: "sent-" + String(version), explanation: head, row: row.id, t: t, text: text,
        by: svc.login, same: 1, mine: true
      });
      if (q) { svc.questions.push(q); }
      ask.input.value = "";
      ask.pinned = null;
      ask.follows = null;
      followLine();
      changed();
      var here = !q || !shownPart() || shownPart() === q.part;
      // F40-R22: said only when the service says a draft was started; at the day's cap, or from
      // a service that starts none, the line is the one it was.
      ask.out.textContent = "Asked. It is listed " + (here ? "" : "at " + W.clock(q.t) + " ") + "as not answered yet." +
        (r.data && r.data.drafting === true ? " " + DRAFTING : "");
    }, function () { sendButton.disabled = false; refuse(ask.out, null); });
  }

  function drawAsk() {
    if (askDrawn === svc.state) { return; }
    askDrawn = svc.state;
    clear(askBox);
    ask.input = ask.chip = ask.out = ask.follow = ask.link = ask.none = null;
    var O = service();
    if (svc.state === "loading") { return; }
    if (svc.state === "down" || !O || !rows.length) {
      ask.none = el("p", "q-cannot", CANNOT);
      ask.none.tabIndex = -1;
      askBox.appendChild(ask.none);
      return;
    }
    if (svc.state === "out") {
      var line = el("p", "q-signin");
      // back to this page with the video shown, where the viewer was about to ask
      ask.link = el("a", "", "Sign in with GitHub to ask a question");
      ask.link.href = O.signInHref(location.pathname + location.search + "#video");
      line.appendChild(ask.link);
      askBox.appendChild(line);
      return;
    }
    ask.follow = el("p", "q-follow");
    ask.follow.hidden = true;
    var row = el("div", "q-askrow");
    ask.chip = el("span", "q-at");
    ask.input = el("input", "q-input");
    ask.input.type = "text";
    ask.input.maxLength = 300;
    ask.input.placeholder = "Ask a question about this moment…";
    ask.input.setAttribute("aria-label", "Ask a question about this moment");
    ask.input.autocomplete = "off";
    var sendButton = button("btn btn-primary q-send", "Ask", function () { send(sendButton); });
    // The time is the video's until the viewer starts to write; then it stays where they were.
    ask.input.addEventListener("input", function () {
      if (ask.input.value && ask.pinned === null) { ask.pinned = video.currentTime || 0; }
      if (!ask.input.value && !ask.follows) { ask.pinned = null; }
      chip();
    });
    ask.input.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); send(sendButton); }
    });
    row.appendChild(ask.chip);
    row.appendChild(ask.input);
    row.appendChild(sendButton);
    ask.out = el("p", "q-out");
    ask.out.setAttribute("role", "status");
    askBox.appendChild(ask.follow);
    askBox.appendChild(row);
    askBox.appendChild(el("p", "q-fine", FINE));
    askBox.appendChild(ask.out);
    followLine();
  }

  // The ask area's own control: the box when signed in, the sign-in link when not, and the
  // sentence that says asking is unavailable otherwise.
  function toAsk() {
    var to = ask.input || ask.link || ask.none;
    if (to) { to.focus(); to.scrollIntoView({ block: "nearest" }); }
  }

  function same(q, out) {
    var O = service();
    if (!O) { out.textContent = CANNOT; return; }
    O.call("POST", "/explanations/questions/same", { target_id: target, id: q.id }).then(function (r) {
      if (!r.ok) { refuse(out, r); return; }
      q.same = r.data && typeof r.data.same === "number" ? r.data.same : q.same + 1;
      q.iSame = true;
      changed();
    }, function () { refuse(out, null); });
  }

  function hide(q, out) {
    var O = service();
    if (!O) { out.textContent = CANNOT; return; }
    O.call("POST", "/explanations/questions/hide", { target_id: target, id: q.id }).then(function (r) {
      if (!r.ok) { refuse(out, r); return; }
      svc.questions = svc.questions.filter(function (x) { return x !== q; });
      changed();
    }, function () { refuse(out, null); });
  }

  // -- the pop-in (R10) --------------------------------------------------------------------------------

  var pop = null;   // {a, time, playing, el, clip, full}

  function lineOf(a, id) {
    var found = null;
    each(".q-rows li[data-arow]", function (li) { if (li.getAttribute("data-arow") === id) { found = li; } }, a.li);
    return found;
  }

  function open(a, tab) {
    if (pop) { return; }
    var playing = !video.paused && !video.ended;
    video.pause();
    var time = video.currentTime || 0;
    var cur = W.current();
    var where = (cur ? partById(cur.id) : null) || partById(a.part);

    var box = el("div", "popin");
    box.setAttribute("role", "region");
    box.setAttribute("aria-label", "An answer to a question");

    var banner = el("div", "popin-banner");
    var says = el("p", "popin-where");
    says.appendChild(el("span", "popin-tag", "Popped in"));
    says.appendChild(document.createTextNode(" · "));
    says.appendChild(el("span", "popin-part", where ? where.title : ""));
    says.appendChild(document.createTextNode(" "));
    says.appendChild(el("span", "popin-at", "(paused at " + W.clock(time) + ")"));
    says.appendChild(document.createTextNode(" › "));
    var asked = el("strong", "popin-q");
    var question = a.li.querySelector(".q-question").cloneNode(true);
    while (question.firstChild) { asked.appendChild(question.firstChild); }
    says.appendChild(asked);
    banner.appendChild(says);
    var backButton = button("btn btn-primary popin-back", "Back to " + W.clock(time), function () { back(); });
    banner.appendChild(backButton);
    box.appendChild(banner);

    // The prose and the clip's words, as the page already carries them.
    var body = a.li.querySelector(".q-body").cloneNode(true);
    var notice = body.querySelector(".q-notice");
    if (notice) { body.removeChild(notice); }
    var read = el("div", "popin-read");
    read.appendChild(body);

    var clip = null;
    var full = null;
    if (a.ok) {
      var tabs = el("div", "popin-tabs");
      tabs.setAttribute("role", "tablist");
      var watchTab = button("popin-tab", "Video", function () { choose("video"); });
      var readTab = button("popin-tab", "Read it instead", function () { choose("read"); });
      watchTab.setAttribute("role", "tab");
      readTab.setAttribute("role", "tab");
      tabs.appendChild(watchTab);
      tabs.appendChild(readTab);
      box.appendChild(tabs);

      var view = el("div", "popin-video");
      var player = el("div", "watch-player");
      clip = document.createElement("video");
      clip.controls = true;
      clip.preload = "metadata";
      clip.setAttribute("playsinline", "");
      clip.src = a.video;
      var track = document.createElement("track");
      track.kind = "captions";
      track.srclang = "en";
      track.label = "English";
      track.src = a.captions;
      clip.appendChild(track);
      player.appendChild(clip);
      view.appendChild(player);
      // The line being spoken, under the picture in the page's caption style, by the checked
      // manifest's times. In full screen there is no page under the picture, so the browser's own
      // captions take over there.
      var caption = el("p", "watch-caption popin-caption");
      var said = null;
      var say = function () {
        var now = null;
        a.times.forEach(function (r) { if (clip.currentTime >= r.start - 0.05) { now = r; } });
        var id = now ? now.id : null;
        if (id === said) { return; }
        said = id;
        clear(caption);
        var line = id === null ? null : lineOf(a, id);
        if (line) {
          Array.prototype.forEach.call(line.childNodes, function (n) { caption.appendChild(n.cloneNode(true)); });
        }
      };
      clip.addEventListener("timeupdate", say);
      clip.addEventListener("seeked", say);
      clip.addEventListener("loadedmetadata", say);
      view.appendChild(caption);
      full = function () {
        var cues = clip.textTracks && clip.textTracks[0];
        if (cues) { cues.mode = document.fullscreenElement === clip ? "showing" : "hidden"; }
      };
      document.addEventListener("fullscreenchange", full);
      full();
      box.appendChild(view);

      var choose = function (name) {
        var onVideo = name === "video";
        view.hidden = !onVideo;
        read.hidden = onVideo;
        watchTab.setAttribute("aria-selected", onVideo ? "true" : "false");
        readTab.setAttribute("aria-selected", onVideo ? "false" : "true");
        if (!onVideo) { clip.pause(); }
      };
      choose(tab === "read" ? "read" : "video");
    }
    box.appendChild(read);
    if (notice) { box.appendChild(notice); }
    var verdict = verdictRow(a);
    if (verdict) { box.appendChild(verdict); }

    main.insertBefore(box, main.firstChild);
    main.classList.add("popped");
    pop = { a: a, time: time, playing: playing, el: box, clip: clip, full: full };
    if (clip && tab !== "read") { quiet(clip.play()); }
    backButton.focus({ preventScroll: true });
    // The paper/video switch sticks to the top of the window: a pop-in that opens behind it
    // would hide where the reader came from and the way back.
    var bar = document.querySelector(".view-switch");
    var covered = bar && !bar.hidden ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;
    var top = box.getBoundingClientRect().top;
    if (top < covered || top > window.innerHeight * 0.6) { box.scrollIntoView({ block: "start" }); }
  }

  // Take the pop-in away. "back" puts the video where it was left and plays it again only if it
  // was playing; "stay" puts it there paused; "leave" touches nothing, because the viewer has
  // already moved the video somewhere else.
  function close(how) {
    if (!pop) { return null; }
    var p = pop;
    pop = null;
    if (p.full) { document.removeEventListener("fullscreenchange", p.full); }
    if (p.clip) {
      p.clip.pause();
      p.clip.removeAttribute("src");
      p.clip.load();
    }
    main.removeChild(p.el);
    main.classList.remove("popped");
    if (how !== "leave") {
      // set only when it moved: setting a time fires "seeked", which watch.js reads as the viewer's own move
      if (Math.abs(video.currentTime - p.time) > 0.05) { video.currentTime = p.time; }
      if (how === "back" && p.playing) { quiet(video.play()); }
    }
    sync();
    return p;
  }

  function back() {
    var p = close("back");
    if (p && !focusEntry("a:" + p.a.hash)) { panel.focus(); }
  }

  function verdictRow(a) {
    if (svc.state !== "in" && svc.state !== "out") { return null; }
    var O = service();
    var row = el("div", "popin-verdict");
    var out = el("p", "q-out");
    out.setAttribute("role", "status");
    row.appendChild(el("span", "popin-did", "Did this answer it?"));
    if (svc.state === "in") {
      var mine = svc.verdicts[a.hash] && svc.verdicts[a.hash].mine;
      var yes = button("btn btn-secondary popin-yes", "Yes", function () {
        yes.disabled = true;
        O.call("POST", "/explanations/questions/verdict", { target_id: target, answer: a.hash, helped: true }).then(function (r) {
          yes.disabled = false;
          if (!r.ok) { refuse(out, r); return; }
          svc.verdicts[a.hash] = { mine: "yes" };
          yes.setAttribute("aria-pressed", "true");
          out.textContent = "Recorded: this answered it.";
        }, function () { yes.disabled = false; refuse(out, null); });
      });
      yes.setAttribute("aria-pressed", mine === "yes" ? "true" : "false");
      row.appendChild(yes);
    }
    row.appendChild(button("btn btn-secondary popin-follow", "Not quite — ask a follow-up", function () {
      if (svc.state === "in") {
        quiet(O.call("POST", "/explanations/questions/verdict", { target_id: target, answer: a.hash, helped: false }));
      }
      var p = close("stay");
      if (svc.state === "in" && p) {
        ask.follows = a.hash;
        ask.pinned = p.time;
        followLine();
        chip();
      }
      setOpen(true);
      toAsk();
    }));
    row.appendChild(out);
    return row;
  }

  // -- keeping it current ------------------------------------------------------------------------------

  function sync() {
    var pid = shownPart();
    var want = String(pid) + "|" + version;
    if (want !== drawn) { drawn = want; drawList(pid); }
    if (marksDrawn !== version) { marksDrawn = version; drawMarks(); }
    drawAsk();
    studio.hidden = !(svc.state === "in" && svc.mod);
    chip();
  }

  function start(manifest) {
    readManifest(manifest);
    readAnswers();
    // An answer the manifest gives no place to cannot be listed by time: leave the page as it reads.
    if (!parts.length || answers.some(function (a) { return a.t === null; })) { return; }

    clear(panel);
    panel.hidden = false;
    panel.tabIndex = -1;
    panel.appendChild(title);
    panel.appendChild(list);
    panel.appendChild(studio);
    panel.appendChild(askBox);
    barList.setAttribute("aria-controls", "questions");
    barList.setAttribute("aria-expanded", "false");
    bar.appendChild(barList);
    bar.appendChild(barAsk);
    var line = section.querySelector(".watch-segments");
    if (line) { line.parentNode.insertBefore(marks, line); }
    var caption = section.querySelector(".watch-caption");
    var after = caption || line;
    if (after) { after.parentNode.insertBefore(bar, after.nextSibling); } else { main.insertBefore(bar, main.querySelector(".watch-notice")); }
    section.classList.add("questions-ready");

    ["timeupdate", "seeked", "play", "pause", "loadedmetadata"].forEach(function (name) {
      video.addEventListener(name, function () {
        // once the video has moved, the panel follows it again
        if (name === "seeked" && W.current()) { forced = null; }
        // the video's real length replaces the record's, and the marks sit by it
        if (name === "loadedmetadata") { marksDrawn = -1; }
        sync();
      });
    });
    // The viewer moved the video itself while an answer was shown (a time in the parts list): the
    // answer goes, and the video is theirs.
    ["play", "seeking"].forEach(function (name) {
      video.addEventListener(name, function () { if (pop) { close("leave"); } });
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && pop) { ev.preventDefault(); back(); }
    });
    // The switch to the paper hides the whole video view; a clip must not go on playing unseen.
    var view = document.getElementById("video");
    if (view && typeof MutationObserver === "function") {
      new MutationObserver(function () { if (view.hidden && pop) { close("stay"); } })
        .observe(view, { attributes: true, attributeFilter: ["hidden"] });
    }

    sync();
    answers.forEach(function (a) { check(a).then(changed); });
    load().then(changed);
  }

  W.ready.then(start, function () { /* the video is unavailable: the page stays as it reads */ });
})();

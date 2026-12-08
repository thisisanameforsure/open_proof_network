// The Steward Studio (F40-T6; R11-R17; D-36 v3.57). The page is a static shell that names no
// question, no draft and no clip. This script asks the network service who is signed in
// (window.OPN.session, one GET /session for the page) and then GET /studio for this problem. Only
// when the service says the viewer is a steward of the problem or a curator does it fill the
// three columns: the video's parts with the questions asked at each, the draft answer in view,
// and the assistant and the list of viewer questions. Anyone else is told who the page is for.
//
// Every string the service sends is set as text, never as markup. A draft's clip is the site's
// own /media/<sha256>.mp4, named only by hashes the service gave for the draft in view, and a
// row's time is used only after the clip's manifest hashes to the name it was fetched under
// (as watch.js does for the video, F38-R8). The address of the service is the page frame's
// configuration; none is written here.
//
// A request for a change is a job that takes minutes. While one runs the page says so and reads
// the draft again no more often than every ten seconds, and not at all while the tab is hidden.
// The service finishes a job only when its draft is read, so the page also reads each draft the
// lists say is still being made, one at a time and under the same two rules, and corrects the
// lists from the answer. Without that a draft nobody opened would read "Being drafted" for ever.
// "Sign and publish" stays disabled, with a list of what is left, until the version in view has
// a clip, that clip has been played to its end in this visit, and every warning is gone or kept
// with a reason.
//
// The main video (F41-T4; R10-R13; D-36 v3.58). The parts in the left column are controls: the
// first one chosen opens the video draft (or reads the one already open), and each shows that
// part's rows, what is said editable and what is drawn in words, with the whole video standing
// at the part's start and stopping at its end. A request, a one-tap request or rows changed by
// hand name the part, and a job remakes that part alone. A part counts as played to its end when
// nine tenths of its span has been played in this visit; since a job reuses every other part's
// render, that is remembered by the render the manifest names for the part, so a part played
// once is not asked for again until a job makes it again.
(function () {
  "use strict";
  var O = window.OPN;
  var root = document.querySelector("section.studio[data-studio]");
  if (!O || !root) { return; }
  var el = O.el;
  var target = root.dataset.target || "";
  var shownExplanation = root.dataset.explanation || "";
  var HEX = /^[0-9a-f]{64}$/;
  var POLL_MS = 10000;
  var ASK_MAX = 500;
  var WATCHED_SHARE = 0.9; // of the clip's length: moving to the end is not playing it
  var DOWN = "The network's service did not answer, so the Studio cannot open. " +
    "Reload the page to try again.";
  var FOR_STEWARDS = "This page is for the stewards of this problem and for curators.";
  var STATES = {
    queued: "Being drafted", drafting: "Being drafted", ready: "Draft to read",
    declined: "Declined", failed: "Failed", published: "Published",
    rendering: "Being made again"
  };
  var KINDS = {
    overrun: "Runs over.", overlap: "Text overlaps.", formula: "A spoken formula.",
    other: "Flagged."
  };

  function one(sel, from) { return (from || root).querySelector(sel); }
  function all(sel, from) {
    return Array.prototype.slice.call((from || root).querySelectorAll(sel));
  }
  function text(node, value) { node.textContent = value; return node; }
  function clock(seconds) {
    var s = Math.max(0, Math.floor(seconds));
    return Math.floor(s / 60) + ":" + (s % 60 < 10 ? "0" : "") + (s % 60);
  }
  function when(iso) {
    var m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(String(iso || ""));
    return m ? m[1] + " " + m[2] : String(iso || "");
  }
  function cut(words, n) {
    var w = String(words || "").replace(/\s+/g, " ").trim();
    return w.length > n ? w.slice(0, n - 1) + "…" : w;
  }
  function button(cls, label, act) {
    var b = el("button", { type: "button", "class": cls }, label);
    b.addEventListener("click", function () { act(b); });
    return b;
  }

  // -- what the page knows --------------------------------------------------------------------
  var login = "";
  var listing = null;       // the answer of GET /studio
  var draft = null;         // the draft in view, as the service last gave it
  var ui = null;            // the centre's nodes for the draft in view
  var drawn = "";           // which draft, version and state the centre was built for
  var clip = { key: null }; // the clip in view: its media, whether its manifest was checked
  var watched = {};         // draft id -> the version whose clip was played to its end
  var ticked = {};          // draft id -> {question id: true}, the other questions it answers
  var selected = null;      // the row a one-tap request is about
  var asked = null;         // what the assistant's list of requests was last built from
  var versionsOpen = false;
  var readAt = {};          // draft id -> when the service was last asked for it
  var dropped = {};         // draft id -> true: a read was refused; left until the lists are read again
  var timer = null;         // the next read of the draft in view
  var boardTimer = null;    // the next read of a draft the lists say is being made
  var reading = false;      // the board's reads are in flight, one after another
  var inPart = null;        // the part of the video draft in view (F41-R10)
  var seen = {};            // a part's render -> true: played to its end in this visit
  var stopAt = null;        // where the player stops: the end of the part it was started for
  var wantPart = false;     // play the part in view from its start once the video is checked

  var gate = one(".studio-gate");
  var grid = one(".studio-grid");
  var box = one(".studio-draft");
  var empty = one(".studio-empty");
  var openOut = one(".studio-open-out");
  var receipt = one(".studio-published");
  var signBox = one(".studio-sign");
  var todo = one(".studio-todo");
  var also = one(".studio-also");
  var publish = one(".studio-publish");
  var publishOut = one(".studio-publish-out");
  var discard = one(".studio-discard");
  var discardYes = one(".studio-discard-yes");
  var discardNo = one(".studio-discard-no");
  var asks = one(".studio-asks");
  var working = one(".studio-working");
  var request = one(".studio-request");
  var none = one(".studio-none");
  var tapRow = one(".studio-tap-row");
  var askBox = one("textarea.studio-ask");
  var count = one(".studio-count");
  var sendAsk = one(".studio-send");
  var askOut = one(".studio-ask-out");
  var workingWords = working.textContent;

  // -- the video draft: its parts, by the script of the version in view ------------------------
  function isVideo(d) { return !!(d && d.kind === "video"); }
  function scriptParts(d) {
    return isVideo(d) && d.script && Array.isArray(d.script.parts) ? d.script.parts : [];
  }
  function partOf(id) {
    return scriptParts(draft).filter(function (p) { return p.id === id; })[0] || null;
  }
  // "part 2, “Its title”": its place in the video, and its title as the version in view has it.
  function partName(id) {
    var ps = scriptParts(draft);
    for (var i = 0; i < ps.length; i += 1) {
      if (ps[i].id === id) { return "part " + (i + 1) + ", “" + String(ps[i].title) + "”"; }
    }
    return "part " + String(id);
  }
  function partNumber(id) {
    var ps = scriptParts(draft);
    for (var i = 0; i < ps.length; i += 1) { if (ps[i].id === id) { return String(i + 1); } }
    return String(id);
  }
  function upper(words) { return words.charAt(0).toUpperCase() + words.slice(1); }

  function say(pieces) {
    gate.textContent = "";
    pieces.forEach(function (p) {
      gate.appendChild(typeof p === "string" ? document.createTextNode(p) : p);
    });
    gate.hidden = false;
    grid.hidden = true;
    root.classList.add("studio-ready");
  }
  function signIn() {
    say([el("a", { href: O.signInHref() }, "Sign in with GitHub"), " to open the Studio."]);
  }

  // One write: the button waits, a refusal is set as text beside it, and `done` gets the answer.
  function send(b, path, body, out, done) {
    if (b) { b.disabled = true; }
    if (out) { out.textContent = ""; }
    function failed(r) {
      if (b) { b.disabled = false; }
      if (out) { O.refusal(out, r); }
      sync();
    }
    return O.call("POST", path, body).then(function (r) {
      if (r.ok) { done(r); } else { failed(r); }
    }, function () { failed(null); });
  }

  // -- the lists: questions by part, and every question (R12) -----------------------------------
  function questions() { return listing && Array.isArray(listing.questions) ? listing.questions : []; }
  function merged() { return listing && Array.isArray(listing.answers) ? listing.answers : []; }
  function questionOf(d) {
    return questions().filter(function (q) { return q.id === d.question; })[0] || null;
  }
  function stateOf(q) {
    if (q.draft && STATES[q.draft_state]) { return [q.draft_state, STATES[q.draft_state]]; }
    return q.answer ? ["answered", "Answered"] : ["none", "No draft"];
  }
  function chip(q) {
    var s = stateOf(q);
    return el("span", { "class": "studio-qstate", "data-state": s[0] }, s[1]);
  }
  function onThisVideo(q) { return q.explanation === shownExplanation; }
  function who(q) {
    var at = onThisVideo(q) && typeof q.t === "number" && isFinite(q.t)
      ? clock(q.t) : "an earlier version of the video";
    return at + " · asked by " + (q.by || "a viewer") +
      (typeof q.same === "number" && q.same > 1 ? " · " + q.same + " have this question" : "");
  }
  function partItem(id) {
    return all(".studio-parts > li[data-part]").filter(function (li) {
      return li.dataset.part === id;
    })[0] || null;
  }
  function rowItem(id) {
    return all(".studio-part-rows > li[data-row]").filter(function (li) {
      return li.dataset.row === id;
    })[0] || null;
  }

  // R10: each part of the shell becomes a control, drawn only once the service has said the
  // viewer may use the Studio. Its number and title move into the button, so the title is still
  // the one a question's draft quotes.
  function partControls() {
    all(".studio-parts > li[data-part]").forEach(function (li) {
      var head = one(".studio-part-head", li);
      if (!head || one(".studio-part-open", li)) { return; }
      var b = button("studio-part-open", "", function () { openPart(li.dataset.part); });
      while (head.firstChild) { b.appendChild(head.firstChild); }
      b.appendChild(el("span", { "class": "studio-part-tag", hidden: "" }));
      head.appendChild(b);
    });
  }
  // What each part's control says of the video draft in view: being made again, changed and
  // still to play, changed and played, or how many of its warnings are left to settle.
  function drawPartTags() {
    var video = isVideo(draft) ? draft : null;
    var changed = video && Array.isArray(video.changed) ? video.changed : [];
    all(".studio-parts > li[data-part]").forEach(function (li) {
      var id = li.dataset.part;
      var b = one(".studio-part-open", li);
      var tag = one(".studio-part-tag", li);
      if (!b || !tag) { return; }
      if (video && id === inPart) { b.setAttribute("aria-current", "true"); }
      else { b.removeAttribute("aria-current"); }
      var words = "";
      if (video && video.pending && video.pending.part === id) {
        words = "Being made again";
      } else if (video && changed.indexOf(id) >= 0) {
        words = played(id) ? "Changed · played" : "Changed · to play";
      } else if (video) {
        var n = (video.warnings || []).filter(function (w) { return w.part === id && !w.kept; }).length;
        if (n) { words = n + (n === 1 ? " warning" : " warnings") + " to settle"; }
      }
      tag.hidden = !words;
      if (tag.textContent !== words) { tag.textContent = words; }
    });
  }

  function drawLists() {
    var qs = questions();
    text(one(".studio-tab-n"), " · " + qs.length);
    var quota = one(".studio-quota");
    var spend = listing.spend || {};
    quota.textContent = "";
    if (typeof listing.drafts_today === "number" && typeof listing.drafts_per_day === "number" &&
        typeof spend.month === "number" && typeof spend.ceiling === "number") {
      // The month's figure counts a job from the moment it starts, so it is an estimate.
      quota.textContent = "Drafts started today: " + listing.drafts_today + " of " +
        listing.drafts_per_day + " · Drafting this month: about $" + spend.month.toFixed(2) +
        " of $" + spend.ceiling.toFixed(2);
    }
    all(".studio-part-qs").forEach(function (ul) { ul.textContent = ""; });
    var earlier = one(".studio-part-earlier");
    if (earlier) { earlier.parentNode.removeChild(earlier); }
    var list = one(".studio-questions");
    list.textContent = "";
    qs.forEach(function (q) {
      var part = onThisVideo(q) ? partItem(q.part) : null;
      if (!part) {
        earlier = one(".studio-part-earlier");
        if (!earlier) {
          earlier = el("li", { "class": "studio-part-earlier" });
          var head = el("p", { "class": "studio-part-head" });
          head.appendChild(el("span", { "class": "studio-part-title" },
            "Asked on an earlier version of the video"));
          earlier.appendChild(head);
          earlier.appendChild(el("ul", { "class": "studio-part-qs" }));
          one(".studio-parts").appendChild(earlier);
        }
        part = earlier;
      }
      var li = el("li", { "data-question": String(q.id) });
      li.appendChild(button("studio-pick", String(q.text), function () { choose(q); }));
      li.appendChild(chip(q));
      one(".studio-part-qs", part).appendChild(li);
      list.appendChild(entry(q));
    });
    if (!qs.length) {
      list.appendChild(el("li", { "class": "studio-quiet" }, "No viewer has asked a question yet."));
    }
    markCurrent();
    drawAlso();
    watch();
  }

  // One question's state, set again in both lists without rebuilding either: a list rebuilt
  // under a reader would close the choice they had open and drop what they were just told.
  function rechip(q) {
    var s = stateOf(q);
    all(".studio-part-qs > li, .studio-questions > li").forEach(function (li) {
      if (li.dataset.question !== String(q.id)) { return; }
      var c = one(".studio-qstate", li);
      if (c) { c.dataset.state = s[0]; text(c, s[1]); }
    });
  }
  // What a read of a draft says of its question in the lists. The lists' own state can be
  // behind it, because the service finishes a job only when the job's draft is read.
  function learned(d) {
    var q = questions().filter(function (x) { return x.draft === d.id; })[0];
    if (!q || q.draft_state === d.state) { return; }
    if (!STATES[d.state]) { refresh(); return; }
    q.draft_state = d.state;
    rechip(q);
  }

  function entry(q) {
    var li = el("li", { "data-question": String(q.id) });
    li.appendChild(el("p", { "class": "q-question" }, String(q.text)));
    li.appendChild(el("p", { "class": "q-who" }, who(q)));
    var acts = el("p", { "class": "q-acts" });
    var out = el("p", { "class": "q-out", role: "alert" });
    acts.appendChild(chip(q));
    if (q.draft) {
      acts.appendChild(button("btn btn-secondary btn-small studio-open", "Open the draft",
        function () { openDraft(String(q.draft)); }));
    } else if (!q.answer) {
      acts.appendChild(button("btn btn-secondary btn-small studio-start", "Start a draft",
        function (b) {
          send(b, "/studio/drafts", { target_id: target, question: q.id }, out, function (r) {
            took(r);
            refresh();
          });
        }));
    }
    li.appendChild(acts);
    var more = el("p", { "class": "q-acts" });
    var pick = null;
    var choices = merged().filter(function (a) { return HEX.test(String(a.hash)); });
    if (!q.answer && choices.length) {
      pick = el("div", { "class": "studio-cover", hidden: "" });
      var choice = el("select", { "class": "input studio-answer-choice",
        "aria-label": "The merged answer that answers this question" });
      choices.forEach(function (a) {
        var signers = Array.isArray(a.signed_by) ? a.signed_by.map(String) : [];
        choice.appendChild(el("option", { value: String(a.hash) }, String(a.question) +
          (signers.length ? " (signed by " + signers.join(", ") + ")" : " (not signed)")));
      });
      pick.appendChild(choice);
      pick.appendChild(button("btn btn-secondary btn-small studio-covered-yes",
        "Mark as answered by it", function (b) {
          send(b, "/explanations/questions/answered",
            { target_id: target, ids: [q.id], answer: choice.value }, out, refresh);
        }));
      more.appendChild(button("q-link studio-covered", "A merged answer already answers this",
        function (b) {
          pick.hidden = !pick.hidden;
          b.setAttribute("aria-expanded", String(!pick.hidden));
        }));
    }
    more.appendChild(button("q-link studio-hide", "Hide", function (b) {
      send(b, "/explanations/questions/hide", { target_id: target, id: q.id }, out, refresh);
    }));
    li.appendChild(more);
    if (pick) { li.appendChild(pick); }
    li.appendChild(out);
    return li;
  }

  function markCurrent() {
    drawPartTags();
    var id = draft && !isVideo(draft) ? String(draft.question) : null;
    all(".studio-part-qs > li, .studio-questions > li").forEach(function (li) {
      if (id !== null && li.dataset.question === id) {
        li.setAttribute("aria-current", "true");
      } else {
        li.removeAttribute("aria-current");
      }
    });
  }

  function showTab(name) {
    all(".panel-tabs [data-tab]").forEach(function (b) {
      b.setAttribute("aria-selected", String(b.dataset.tab === name));
    });
    all("[data-panel]").forEach(function (p) { p.hidden = p.dataset.panel !== name; });
  }
  all(".panel-tabs [data-tab]").forEach(function (b) {
    b.addEventListener("click", function () { showTab(b.dataset.tab); });
  });

  // A question picked in the left column: its draft, or its place in the list to start one.
  function choose(q) {
    if (q.draft) { openDraft(String(q.draft)); return; }
    showTab("questions");
    var li = all(".studio-questions > li").filter(function (x) {
      return x.dataset.question === String(q.id);
    })[0];
    if (li) {
      li.scrollIntoView({ block: "nearest" });
      var first = one("button", li);
      if (first) { first.focus(); }
    }
  }

  function load() {
    return O.call("GET", "/studio?target_id=" + encodeURIComponent(target));
  }
  function since(id) { return readAt[id] ? Date.now() - readAt[id] : Infinity; }
  function readDraft(id) {
    readAt[id] = Date.now();
    return O.call("GET", "/studio/draft?target_id=" + encodeURIComponent(target) +
      "&id=" + encodeURIComponent(id));
  }
  // The lists, read again after something changed them. A refusal here changes nothing shown.
  function refresh() {
    return load().then(function (r) {
      if (r.ok && r.data) { listing = r.data; dropped = {}; drawLists(); sync(); }
    }, function () { /* the lists stay as they were */ });
  }

  // -- the draft in view (R13) --------------------------------------------------------------------
  function openDraft(id) {
    openOut.textContent = "";
    receipt.hidden = true;
    readDraft(id).then(function (r) {
      if (!r.ok || !r.data || !r.data.draft) { O.refusal(openOut, r); return; }
      took(r);
    }, function () { O.refusal(openOut, null); });
  }

  // R10: a part of the main video, chosen in the left column. The video draft in view shows it at
  // once; otherwise the open one is read, or, when there is none, opened (version 1 is the video
  // as merged, and no job starts). The part is shown and played from its start.
  function openPart(id) {
    openOut.textContent = "";
    if (isVideo(draft) && draft.state !== "published" && partOf(id)) {
      showPart(id);
      return;
    }
    var known = listing && listing.video && listing.video.draft ? String(listing.video.draft) : "";
    var asking = known ? readDraft(known)
      : O.call("POST", "/studio/video", { target_id: target });
    asking.then(function (r) {
      if (!r.ok || !r.data || !r.data.draft) { O.refusal(openOut, r); return; }
      receipt.hidden = true;
      took(r, id);
      if (!known) { refresh(); }
    }, function () { O.refusal(openOut, null); });
  }
  function showPart(id) {
    if (inPart !== id) { selected = null; }
    inPart = id;
    draw();
    playPart(true);
  }

  // A draft the service just gave, brought into view; for a video draft, at the part `pid`.
  function took(r, pid) {
    var fresh = !draft || draft.id !== r.data.draft.id;
    draft = r.data.draft;
    readAt[draft.id] = Date.now();
    learned(draft);
    if (fresh) {
      selected = null;
      askOut.textContent = "";
      publishOut.textContent = "";
      confirmDiscard(false);
      showTab("assistant");
      inPart = null;
    }
    if (isVideo(draft)) {
      var ps = scriptParts(draft);
      if (pid && partOf(pid)) { inPart = pid; } else if (!partOf(inPart)) {
        inPart = ps.length ? String(ps[0].id) : null;
      }
      if (pid) { wantPart = true; }
    }
    draw();
    if (pid) { playPart(true); }
    if (fresh && window.matchMedia && window.matchMedia("(max-width: 899px)").matches) {
      one(".studio-centre").scrollIntoView();
    }
  }

  function close() {
    draft = null;
    ui = null;
    drawn = "";
    clip = { key: null };
    inPart = null;
    stopAt = null;
    box.textContent = "";
    delete box.dataset.part;
    box.hidden = true;
    empty.hidden = false;
    plan();
    sync();
    markCurrent();
  }

  function pending() { return !!(draft && draft.pending); }
  // A video draft reads "rendering" while a job makes a part again: it is still the version it
  // was, to read and to sign once the job is done (F41 section 5).
  function ready() {
    if (isVideo(draft)) {
      return !!(draft.script && (draft.state === "ready" || draft.state === "rendering"));
    }
    return !!(draft && draft.state === "ready" && draft.answer);
  }
  function rendered() {
    if (!draft || !draft.media) { return false; }
    var now = (draft.versions || []).filter(function (v) { return v.n === draft.version; })[0];
    return !now || now.rendered !== false;
  }
  function rowsDirty() {
    if (isVideo(draft)) {
      var p = partOf(inPart);
      if (!ui || !ui.rows || !p) { return false; }
      var said = p.rows || [];
      return ui.rows.some(function (r, i) {
        return !said[i] || r.narration.value !== String(said[i].narration);
      });
    }
    if (!ui || !ui.rows || !draft || !draft.answer) { return false; }
    var rows = draft.answer.rows || [];
    return ui.rows.some(function (r, i) {
      return !rows[i] || r.narration.value !== String(rows[i].narration) ||
        r.screen.value !== String(rows[i].screen);
    });
  }
  function wordsDirty() {
    if (!ui || !ui.question || !draft || !draft.answer) { return false; }
    return ui.question.value !== String(draft.answer.question) ||
      ui.text.value !== String(draft.answer.text);
  }

  function draw() {
    if (!draft || draft.state === "discarded") { close(); return; }
    empty.hidden = true;
    box.hidden = false;
    var key = [draft.id, draft.version, draft.state, isVideo(draft) ? inPart : ""].join("/");
    if (key !== drawn) {
      if (isVideo(draft)) { buildVideo(); } else { delete box.dataset.part; build(); }
      drawn = key;
    }
    drawWarnings();
    drawVersions();
    markCurrent();
    sync();
    plan();
  }

  // The words that say a field can be edited, in a span of their own. sync() hides every one
  // of them from the line that makes the fields read-only, so the two cannot disagree.
  function editable(node) {
    var hint = el("span", { "class": "studio-edit-hint" }, " · edit here");
    ui.hints.push(hint);
    node.appendChild(hint);
    return node;
  }
  function label(words, forNode) {
    var l = el("label", { "class": "col-label" }, words);
    if (forNode) { l.htmlFor = forNode.id; }
    return editable(l);
  }
  // R23: the answer the drafter did not give, in the steward's own words. The job voices and
  // draws them as written (R24); the count says what is wrong before anything is sent.
  var WRITE_MIN = 12, WRITE_MAX = 240;
  function writeBox() {
    var block = el("div", { "class": "studio-write" });
    var text = el("textarea", { "class": "input studio-write-text", rows: "6", id: "studio-write" });
    var l = el("label", { "class": "col-label" }, "Or write the answer yourself, as it is to be spoken");
    l.htmlFor = text.id;
    // ST-Q27: the voice reads the words as typed, so a formula is written as it is said.
    var note = el("p", { "class": "studio-write-note studio-quiet", id: "studio-write-note" },
      "The voice reads exactly what you type, so write maths in words, as you would say it:" +
      " \u201cx is at most y\u201d, not TeX.");
    text.setAttribute("aria-describedby", note.id);
    var count = el("p", { "class": "studio-write-count studio-quiet", "aria-live": "polite" });
    var out = el("p", { "class": "form-error", role: "alert" });
    var go = button("btn btn-primary studio-write-send", "Make the clip from these words",
      function (b) {
        send(b, "/studio/drafts", { target_id: target, question: draft.question, write: text.value },
          out, function (r) { took(r); refresh(); });
      });
    function counted() {
      var n = text.value.trim() ? text.value.trim().split(/\s+/).length : 0;
      count.textContent = n === 0 ? "Write the answer as it is to be spoken: 12 to 240 words."
        : n < WRITE_MIN ? n + (n === 1 ? " word" : " words") + ". An answer is at least 12."
          : n > WRITE_MAX ? n + " words. An answer is at most 240."
            : n + " words.";
      go.disabled = n < WRITE_MIN || n > WRITE_MAX;
    }
    text.addEventListener("input", counted);
    counted();
    block.appendChild(l);
    block.appendChild(note);
    block.appendChild(text);
    block.appendChild(count);
    block.appendChild(go);
    block.appendChild(out);
    return block;
  }
  function area(cls, value, rows, id, aria) {
    var t = el("textarea", { "class": "input " + cls, rows: String(rows) });
    if (id) { t.id = id; }
    if (aria) { t.setAttribute("aria-label", aria); }
    t.value = String(value);
    t.addEventListener("input", sync);
    return t;
  }
  // One cell of a row. Its caption shows only where the rows stack and the table's head is gone.
  function cell(words, field) {
    var c = el("div", { "class": "studio-cell" });
    c.appendChild(el("span", { "class": "studio-cell-label", "aria-hidden": "true" }, words));
    c.appendChild(field);
    return c;
  }

  function build() {
    box.textContent = "";
    ui = { state: el("p", { "class": "studio-state" }),
      note: el("p", { "class": "studio-note", role: "status", hidden: "" }), hints: [] };
    box.appendChild(ui.state);
    box.appendChild(ui.note);
    var q = questionOf(draft);
    var a = draft.answer;

    var asked = el("div", { "class": "studio-block" });
    asked.appendChild(el("p", { "class": "col-label" }, "The question, as asked"));
    asked.appendChild(el("p", { "class": "studio-asked" },
      q ? String(q.text) : "This question is no longer in the list."));
    var pinned = el("p", { "class": "studio-pinned" });
    var at = a && a.at ? a.at : q;
    var part = at ? partItem(String(at.part)) : null;
    var row = at ? rowItem(String(at.row)) : null;
    if (draft.at_explanation === shownExplanation && part && row) {
      pinned.appendChild(document.createTextNode("Asked at " +
        (q && typeof q.t === "number" ? clock(q.t) + ", in " : "") + "the part “"));
      pinned.appendChild(one(".studio-part-title", part).cloneNode(true));
      pinned.appendChild(document.createTextNode("”, where the video says: “"));
      var line = el("span", { "class": "studio-line" });
      Array.prototype.forEach.call(row.childNodes, function (n) {
        line.appendChild(n.cloneNode(true));
      });
      pinned.appendChild(line);
      pinned.appendChild(document.createTextNode("”"));
    } else {
      text(pinned, "Asked on a line of an earlier version of the video.");
    }
    asked.appendChild(pinned);
    box.appendChild(asked);

    if (draft.state === "declined" || draft.state === "failed") {
      var stop = el("div", { "class": "studio-stopped" });
      stop.appendChild(el("p", { "class": "studio-reason" }, draft.reason ? String(draft.reason)
        : draft.state === "declined" ? "The drafter declined to answer this question."
          : "The job did not finish."));
      var same = merged().filter(function (m) { return m.hash === draft.same_as; })[0];
      if (draft.same_as) {
        stop.appendChild(el("p", { "class": "studio-quiet" },
          "The drafter found a merged answer that already answers this" +
          (same ? ": “" + String(same.question) + "”." : ".") +
          " You can say so in the list of viewer questions."));
      }
      var stopOut = el("p", { "class": "form-error", role: "alert" });
      stop.appendChild(button("btn btn-secondary studio-again", "Start again", function (b) {
        send(b, "/studio/drafts", { target_id: target, question: draft.question }, stopOut,
          function (r) { took(r); refresh(); });
      }));
      stop.appendChild(stopOut);
      stop.appendChild(writeBox());
      box.appendChild(stop);
    }
    if (!a) { ui.rows = null; return; }

    var asAnswered = el("div", { "class": "studio-block" });
    ui.question = area("studio-question", a.question, 2, "studio-question");
    asAnswered.appendChild(label("The question, as the clip answers it", ui.question));
    asAnswered.appendChild(ui.question);
    box.appendChild(asAnswered);

    drawClip();
    box.appendChild(clip.box);

    ui.warnings = el("div", { "class": "studio-warnings" });
    ui.warned = null;
    box.appendChild(ui.warnings);

    var script = el("div", { "class": "studio-script" });
    var head = el("div", { "class": "studio-rows-head", "aria-hidden": "true" });
    head.appendChild(el("span", {}, "Time"));
    head.appendChild(editable(el("span", {}, "What the answer says")));
    head.appendChild(editable(el("span", {}, "On screen, in words")));
    script.appendChild(head);
    var table = el("div", { "class": "studio-rows" });
    ui.rows = (a.rows || []).map(function (r, i) {
      var n = String(i + 1);
      var item = {
        id: String(r.id),
        node: el("div", { "class": "studio-row", "data-row": String(r.id) }),
        narration: area("studio-narration", r.narration, 3, null, "What row " + n + " says"),
        screen: area("studio-screen", r.screen, 3, null,
          "What is on screen in row " + n + ", in words")
      };
      item.time = button("watch-jump studio-time", "", function () {
        select(item.id);
        var t = clip.times ? clip.times[item.id] : undefined;
        if (clip.video && typeof t === "number") { clip.video.currentTime = t; }
      });
      item.time.hidden = true;
      item.node.appendChild(item.time);
      item.node.appendChild(cell("What the answer says", item.narration));
      item.node.appendChild(cell("On screen, in words", item.screen));
      item.node.addEventListener("focusin", function () { select(item.id); });
      table.appendChild(item.node);
      return item;
    });
    script.appendChild(table);
    var rowActs = el("p", { "class": "studio-acts" });
    ui.rowsOut = el("p", { "class": "form-error studio-rows-out", role: "alert" });
    ui.rerender = button("btn btn-secondary studio-rerender", "Re-render with these changes",
      function (b) {
        var rows = ui.rows.map(function (r) {
          return { id: r.id, narration: r.narration.value, screen: r.screen.value };
        });
        send(b, "/studio/drafts/revise", { target_id: target, id: draft.id, rows: rows },
          ui.rowsOut, took);
      });
    rowActs.appendChild(ui.rerender);
    rowActs.appendChild(el("span", { "class": "studio-quiet" },
      "A changed row means the clip is made again, which takes a few minutes."));
    script.appendChild(rowActs);
    script.appendChild(ui.rowsOut);
    box.appendChild(script);

    var written = el("div", { "class": "studio-block" });
    ui.text = area("studio-text", a.text, 6, "studio-text");
    written.appendChild(label("The written answer", ui.text));
    written.appendChild(ui.text);
    var wordActs = el("p", { "class": "studio-acts" });
    ui.wordsOut = el("p", { "class": "form-error studio-words-out", role: "alert" });
    ui.save = button("btn btn-secondary btn-small studio-save", "Save the words", function (b) {
      var body = { target_id: target, id: draft.id };
      if (ui.question.value !== String(draft.answer.question)) { body.question = ui.question.value; }
      if (ui.text.value !== String(draft.answer.text)) { body.text = ui.text.value; }
      send(b, "/studio/drafts/words", body, ui.wordsOut, took);
    });
    wordActs.appendChild(ui.save);
    wordActs.appendChild(el("span", { "class": "studio-quiet" },
      "The question and the written answer are saved at once, as a new version."));
    written.appendChild(wordActs);
    written.appendChild(ui.wordsOut);
    box.appendChild(written);

    ui.versions = el("details", { "class": "studio-versions" });
    ui.versions.open = versionsOpen;
    ui.versions.addEventListener("toggle", function () { versionsOpen = ui.versions.open; });
    box.appendChild(ui.versions);

    if (!selected || !ui.rows.some(function (r) { return r.id === selected; })) {
      selected = ui.rows.length ? ui.rows[0].id : null;
    }
    fillTimes();
  }

  // R10: one part of the video draft: its title and what it says, the whole video standing at
  // the part's start, the warnings, and the part's rows — what is said, editable, and what is
  // drawn, in words (a screen changes by a request in words, F41 section 3).
  function buildVideo() {
    box.textContent = "";
    box.dataset.part = String(inPart || "");
    ui = { state: el("p", { "class": "studio-state" }),
      note: el("p", { "class": "studio-note", role: "status", hidden: "" }), hints: [] };
    box.appendChild(ui.state);
    box.appendChild(ui.note);
    var p = partOf(inPart);
    if (!p) { ui.rows = null; return; }

    var head = el("div", { "class": "studio-block studio-part-view" });
    head.appendChild(el("p", { "class": "col-label" }, "The video, part by part"));
    head.appendChild(el("h2", { "class": "studio-part-name" },
      "Part " + partNumber(inPart) + " · " + String(p.title)));
    if (p.says) { head.appendChild(el("p", { "class": "studio-part-says" }, String(p.says))); }
    ui.when = el("p", { "class": "studio-part-when" });
    head.appendChild(ui.when);
    box.appendChild(head);

    drawClip();
    box.appendChild(clip.box);
    var playActs = el("p", { "class": "studio-acts" });
    ui.playPart = button("btn btn-secondary studio-play-part", "Play this part", function () {
      playPart(true);
    });
    playActs.appendChild(ui.playPart);
    playActs.appendChild(el("span", { "class": "studio-quiet" },
      "It plays from the part’s start and stops at its end."));
    box.appendChild(playActs);

    ui.warnings = el("div", { "class": "studio-warnings" });
    ui.warned = null;
    box.appendChild(ui.warnings);

    var script = el("div", { "class": "studio-script" });
    var heads = el("div", { "class": "studio-rows-head", "aria-hidden": "true" });
    heads.appendChild(el("span", {}, "Time"));
    heads.appendChild(editable(el("span", {}, "What is said")));
    heads.appendChild(el("span", {}, "What is drawn, in words"));
    script.appendChild(heads);
    var table = el("div", { "class": "studio-rows" });
    var count = (p.rows || []).length;
    ui.rows = (p.rows || []).map(function (r, i) {
      var n = String(i + 1);
      var item = {
        id: String(r.id),
        screen: String(r.screen),
        node: el("div", { "class": "studio-row", "data-row": String(r.id) }),
        narration: area("studio-narration", r.narration, 3, null,
          "What row " + n + " of " + count + " says")
      };
      item.time = button("watch-jump studio-time", "", function () {
        select(item.id);
        var t = clip.times ? clip.times[item.id] : undefined;
        if (clip.video && typeof t === "number") { stopAt = null; clip.video.currentTime = t; }
      });
      item.time.hidden = true;
      item.node.appendChild(item.time);
      item.node.appendChild(cell("What is said", item.narration));
      item.node.appendChild(cell("What is drawn, in words",
        el("p", { "class": "studio-screen-words" }, item.screen)));
      item.node.addEventListener("focusin", function () { select(item.id); });
      table.appendChild(item.node);
      return item;
    });
    script.appendChild(table);
    var rowActs = el("p", { "class": "studio-acts" });
    ui.rowsOut = el("p", { "class": "form-error studio-rows-out", role: "alert" });
    ui.rerender = button("btn btn-secondary studio-rerender", "Make this part again with these words",
      function (b) {
        var rows = ui.rows.map(function (r) {
          return { id: r.id, narration: r.narration.value, screen: r.screen };
        });
        send(b, "/studio/drafts/revise",
          { target_id: target, id: draft.id, part: inPart, rows: rows }, ui.rowsOut, took);
      });
    rowActs.appendChild(ui.rerender);
    rowActs.appendChild(el("span", { "class": "studio-quiet" },
      "Only this part is voiced and drawn again, which takes a few minutes. " +
      "The rest of the video stays as it is."));
    script.appendChild(rowActs);
    script.appendChild(ui.rowsOut);
    box.appendChild(script);

    ui.versions = el("details", { "class": "studio-versions" });
    ui.versions.open = versionsOpen;
    ui.versions.addEventListener("toggle", function () { versionsOpen = ui.versions.open; });
    box.appendChild(ui.versions);

    if (!selected || !ui.rows.some(function (r) { return r.id === selected; })) {
      selected = ui.rows.length ? ui.rows[0].id : null;
    }
    fillTimes();
  }

  // -- the part in view, played from its start to its end ---------------------------------------
  function spanOf(id) { return clip.ok && clip.parts ? clip.parts[id] || null : null; }
  function endOf(span, v) {
    var whole = v && isFinite(v.duration) && v.duration > 0 ? v.duration : Infinity;
    return typeof span.end === "number" ? Math.min(span.end, whole) : whole;
  }
  function played(id) {
    var span = spanOf(id);
    return !!(span && seen[span.render]);
  }
  function playPart(go) {
    if (!isVideo(draft) || !inPart) { return; }
    var span = spanOf(inPart);
    if (!clip.video || !span) { wantPart = true; return; }
    wantPart = false;
    var v = clip.video;
    stopAt = typeof span.end === "number" ? span.end : null;
    v.currentTime = span.start;
    if (go) {
      var started = v.play();
      if (started && started.catch) { started.catch(function () { /* the player's own button */ }); }
    }
  }
  // Which parts the player has now covered: nine tenths of a part's span, played in this visit.
  function note(v) {
    if (!isVideo(draft) || !clip.parts) { return; }
    var grew = false;
    Object.keys(clip.parts).forEach(function (id) {
      var span = clip.parts[id];
      var end = endOf(span, v);
      if (!isFinite(end) || end <= span.start || seen[span.render]) { return; }
      var sum = 0;
      for (var i = 0; i < v.played.length; i += 1) {
        sum += Math.max(0, Math.min(end, v.played.end(i)) - Math.max(span.start, v.played.start(i)));
      }
      if (sum / (end - span.start) >= WATCHED_SHARE) { seen[span.render] = true; grew = true; }
    });
    if (grew) { sync(); }
  }

  // -- the clip, played only once its manifest is the one named ---------------------------------
  function hex(buffer) {
    return Array.prototype.map.call(new Uint8Array(buffer), function (b) {
      return (b < 16 ? "0" : "") + b.toString(16);
    }).join("");
  }
  function timesOf(doc) {
    var times = {};
    (doc && Array.isArray(doc.parts) ? doc.parts : []).forEach(function (p) {
      (p && Array.isArray(p.rows) ? p.rows : []).forEach(function (r) {
        if (r && typeof r.start === "number" && isFinite(r.start)) { times[String(r.id)] = r.start; }
      });
    });
    return times;
  }
  // The checked manifest's parts: each one's span, and the render it was cut from (its
  // render_key; for a manifest that names none, the manifest and the part, so it counts once).
  function partsOf(doc, name) {
    var list = (doc && Array.isArray(doc.parts) ? doc.parts : []).filter(function (p) {
      return p && typeof p.id === "string" && typeof p.start === "number" && isFinite(p.start);
    }).slice().sort(function (a, b) { return a.start - b.start; });
    var parts = {};
    list.forEach(function (p, i) {
      var end = typeof p.end === "number" && isFinite(p.end) ? p.end
        : i + 1 < list.length ? list[i + 1].start : null;
      parts[p.id] = { start: p.start, end: end,
        render: typeof p.render_key === "string" && p.render_key ? "r/" + p.render_key
          : "m/" + name + "/" + p.id };
    });
    return parts;
  }
  function playedShare(v) {
    if (!isFinite(v.duration) || v.duration <= 0) { return 0; }
    var sum = 0;
    for (var i = 0; i < v.played.length; i += 1) { sum += v.played.end(i) - v.played.start(i); }
    return sum / v.duration;
  }

  function drawClip() {
    var m = draft.media;
    var key = m ? [m.video, m.manifest, m.captions].join("/") : "";
    if (clip.key === key && clip.box) { return; } // the same clip: it stays where it was played to
    var mine = { key: key, ok: false, failed: false, times: {}, video: null,
      box: el("div", { "class": "studio-clip" }) };
    clip = mine;
    var gone = el("p", { "class": "watch-unavailable studio-unavailable", hidden: "" },
      "The clip is unavailable.");
    if (!m) {
      mine.box.appendChild(el("p", { "class": "studio-unrendered" },
        "This version has no clip yet."));
      return;
    }
    mine.box.appendChild(gone);
    function fail() {
      if (mine !== clip) { return; }
      mine.failed = true;
      gone.hidden = false;
      fillTimes();
      sync();
    }
    if (!HEX.test(String(m.video)) || !HEX.test(String(m.manifest)) ||
        !HEX.test(String(m.captions)) || !window.crypto || !window.crypto.subtle) {
      mine.failed = true;
      gone.hidden = false;
      return;
    }
    fetch("/media/" + m.manifest + ".json").then(function (resp) {
      if (!resp.ok) { throw new Error("manifest"); }
      return resp.arrayBuffer();
    }).then(function (buffer) {
      return window.crypto.subtle.digest("SHA-256", buffer).then(function (digest) {
        if (hex(digest) !== m.manifest) { throw new Error("manifest hash"); }
        return JSON.parse(new TextDecoder("utf-8").decode(buffer));
      });
    }).then(function (doc) {
      if (mine !== clip) { return; }
      mine.times = timesOf(doc);
      mine.parts = partsOf(doc, m.manifest);
      mine.ok = true;
      var player = el("div", { "class": "watch-player" });
      var v = el("video", { controls: "", preload: "metadata", playsinline: "",
        src: "/media/" + m.video + ".mp4" });
      v.appendChild(el("track", { kind: "captions", srclang: "en", label: "English",
        "default": "", src: "/media/" + m.captions + ".vtt" }));
      v.addEventListener("ended", function () {
        if (mine !== clip || !draft || playedShare(v) < WATCHED_SHARE) { return; }
        watched[draft.id] = draft.version;
        sync();
      });
      // F41: a part started from its start stops at its end; a seek out of it lets it run on.
      v.addEventListener("timeupdate", function () {
        if (mine !== clip) { return; }
        if (stopAt !== null && v.currentTime >= stopAt) { stopAt = null; v.pause(); }
        note(v);
      });
      v.addEventListener("seeking", function () {
        var span = mine === clip && inPart ? spanOf(inPart) : null;
        if (stopAt !== null && (!span || v.currentTime < span.start - 0.3 ||
            v.currentTime > stopAt)) { stopAt = null; }
      });
      ["pause", "ended"].forEach(function (name) {
        v.addEventListener(name, function () {
          if (mine === clip) { note(v); }
        });
      });
      mine.video = v;
      player.appendChild(v);
      mine.box.insertBefore(player, gone);
      fillTimes();
      if (isVideo(draft)) { playPart(wantPart); } // a new version stands at the part in view
      sync();
    }).catch(fail);
  }

  function fillTimes() {
    if (!ui || !ui.rows) { return; }
    if (ui.when) {
      var span = isVideo(draft) ? spanOf(inPart) : null;
      var end = span ? endOf(span, clip.video) : Infinity;
      text(ui.when, span ? clock(span.start) + (isFinite(end) ? "–" + clock(end) : "") : "");
    }
    ui.rows.forEach(function (r) {
      var t = clip.ok ? clip.times[r.id] : undefined;
      r.time.hidden = typeof t !== "number";
      text(r.time, typeof t === "number" ? clock(t) : "");
    });
  }

  function select(id) {
    selected = id;
    sync();
  }

  // -- the job's warnings: each is cleared by a new version, or kept with a reason --------------
  // For the video, where a warning is: every warning of the draft is listed in every part, since
  // each one must be settled before signing.
  function where(w) {
    if (!isVideo(draft) || !w.part) { return ""; }
    var p = partOf(String(w.part));
    var rows = p && Array.isArray(p.rows) ? p.rows : [];
    var at = -1;
    rows.forEach(function (r, i) { if (r.id === w.row) { at = i; } });
    return "In part " + partNumber(String(w.part)) + (at >= 0 ? ", row " + (at + 1) : "") + ": ";
  }
  function drawWarnings() {
    if (!ui || !ui.warnings) { return; }
    var list = Array.isArray(draft.warnings) ? draft.warnings : [];
    var key = JSON.stringify(list) + "/" + draft.state;
    if (ui.warned === key) { return; }
    ui.warned = key;
    ui.warnings.textContent = "";
    ui.warnings.hidden = !list.length;
    list.forEach(function (w, i) {
      var item = el("div", { "class": "studio-warning", "data-warning": String(i) });
      var says = el("p", { "class": "studio-warning-text" });
      says.appendChild(el("strong", {}, KINDS[w.kind] || KINDS.other));
      says.appendChild(document.createTextNode(" " + where(w) + String(w.text)));
      item.appendChild(says);
      if (w.kept) {
        item.appendChild(el("p", { "class": "studio-kept" }, "Kept, because: " + String(w.kept)));
      } else if (draft.state === "ready") {
        var out = el("p", { "class": "form-error", role: "alert" });
        var why = el("input", { "class": "input studio-why", type: "text", maxlength: "300",
          placeholder: "Keep, because…", "aria-label": "Why this warning is kept" });
        var keep = el("p", { "class": "studio-keep-row" });
        keep.appendChild(why);
        keep.appendChild(button("btn btn-secondary btn-small studio-keep", "Keep", function (b) {
          if (!why.value.trim()) { out.textContent = "Say why it is kept."; return; }
          send(b, "/studio/drafts/keep",
            { target_id: target, id: draft.id, warning: i, why: why.value.trim() }, out, took);
        }));
        item.appendChild(keep);
        item.appendChild(out);
      }
      ui.warnings.appendChild(item);
    });
  }

  // -- versions (R15) -----------------------------------------------------------------------------
  function by(v) { return v.by === "drafter" ? "the drafter" : String(v.by); }
  function drawVersions() {
    if (!ui || !ui.versions) { return; }
    var list = Array.isArray(draft.versions) ? draft.versions.slice() : [];
    var key = JSON.stringify(list) + "/" + draft.version + "/" + draft.state;
    if (ui.versioned === key) { return; }
    ui.versioned = key;
    ui.versions.textContent = "";
    ui.versions.hidden = !list.length;
    ui.versions.appendChild(el("summary", {}, "Versions · " + list.length));
    var ol = el("ol", {});
    var out = el("p", { "class": "form-error", role: "alert" });
    ui.restores = [];
    list.sort(function (a, b) { return b.n - a.n; }).forEach(function (v) {
      var li = el("li", { "data-version": String(v.n) });
      li.appendChild(el("span", { "class": "studio-vn" }, "v" + String(v.n)));
      var what = el("span", { "class": "studio-vwhat" },
        (isVideo(draft) && v.part ? "Part " + partNumber(String(v.part)) + " · " : "") +
        String(v.what || ""));
      if (v.rendered === false) { what.appendChild(el("em", {}, " No clip yet.")); }
      li.appendChild(what);
      li.appendChild(el("span", { "class": "studio-vwho" }, by(v) + " · " + when(v.at)));
      if (v.n === draft.version) {
        li.appendChild(el("span", { "class": "studio-here" }, "you are here"));
      } else if (draft.state === "ready") {
        var b = button("btn btn-ghost btn-small studio-restore", "Restore", function (me) {
          restore(me, v.n, out);
        });
        ui.restores.push(b);
        li.appendChild(b);
      }
      ol.appendChild(li);
    });
    ui.versions.appendChild(ol);
    ui.versions.appendChild(out);
    ui.versions.appendChild(el("p", { "class": "studio-quiet" },
      "Every change is kept. Restoring makes a new version; nothing is lost."));
  }
  function restore(b, n, out) {
    send(b, "/studio/drafts/restore", { target_id: target, id: draft.id, version: n }, out, took);
  }

  // -- the assistant: requests and what came of them (R14) --------------------------------------
  function ask(b, words, after) {
    var body = { target_id: target, id: draft.id, ask: words };
    if (isVideo(draft)) { body = { target_id: target, id: draft.id, part: inPart, ask: words }; }
    send(b, "/studio/drafts/revise", body, askOut,
      function (r) {
        if (after) { after(); }
        took(r);
      });
  }
  function drawAsks() {
    // Built again only when what it shows changed, so a refusal set beside "Undo" stays put.
    var key = !draft ? "" : JSON.stringify([draft.id, draft.version, draft.state, draft.versions,
      draft.pending, !!(clip.ok && clip.video)]);
    if (key === asked) { return; }
    asked = key;
    asks.textContent = "";
    if (!draft) { return; }
    var out = el("p", { "class": "form-error", role: "alert" });
    var video = isVideo(draft);
    function onPart(job) {
      return video && job.part ? "Part " + partNumber(String(job.part)) + ": " : "";
    }
    (draft.versions || []).filter(function (v) {
      return v.kind === (video ? "video" : "revise");
    }).forEach(function (v) {
      var li = el("li", { "data-version": String(v.n) });
      var head = el("p", { "class": "studio-ask-head" });
      head.appendChild(el("span", { "class": "studio-ask-who" }, String(v.by)));
      head.appendChild(el("span", { "class": "studio-ask-at" }, when(v.at)));
      li.appendChild(head);
      li.appendChild(el("p", { "class": "studio-ask-text" },
        onPart(v) + (v.ask ? String(v.ask) : "Changed the rows by hand.")));
      li.appendChild(el("p", { "class": "studio-ask-what" }, String(v.what || "")));
      if (v.n === draft.version && draft.state === "ready") {
        var acts = el("p", { "class": "studio-acts" });
        if (clip.ok && clip.video) {
          acts.appendChild(button("btn btn-secondary btn-small studio-play", "Play the result",
            function () {
              clip.box.scrollIntoView({ block: "nearest" });
              if (video && v.part && partOf(String(v.part))) {
                // the part the change was made to, from its start to its end
                if (inPart !== String(v.part)) { showPart(String(v.part)); return; }
                playPart(true);
                return;
              }
              clip.video.currentTime = 0;
              var started = clip.video.play();
              if (started && started.catch) { started.catch(function () { /* the player's own button */ }); }
            }));
        }
        if (v.n > 1) {
          var undo = button("btn btn-secondary btn-small studio-undo", "Undo", function (b) {
            restore(b, v.n - 1, out);
          });
          undo.disabled = pending();
          acts.appendChild(undo);
        }
        li.appendChild(acts);
        li.appendChild(out);
      }
      asks.appendChild(li);
    });
    var job = draft.pending;
    if (job && job.kind === (video ? "video" : "revise")) {
      var waiting = el("li", { "class": "studio-ask-pending" });
      waiting.appendChild(el("p", { "class": "studio-ask-text" },
        onPart(job) + (job.ask ? String(job.ask) : "Changed the rows by hand.")));
      asks.appendChild(waiting);
    }
  }

  askBox.addEventListener("input", function () {
    if (askBox.value.length > ASK_MAX) { askBox.value = askBox.value.slice(0, ASK_MAX); }
    sync();
  });
  sendAsk.addEventListener("click", function () {
    var words = askBox.value.trim();
    if (!words || !ready()) { return; }
    ask(sendAsk, words, function () { askBox.value = ""; });
  });
  all(".studio-taps [data-tap]").forEach(function (b) {
    b.addEventListener("click", function () {
      var row = ui && ui.rows ? ui.rows.filter(function (r) { return r.id === selected; })[0] : null;
      if (!row || !ready()) { return; }
      ask(b, b.textContent + ". Row " + row.id + ": “" + cut(row.narration.value, 200) + "”");
    });
  });

  // -- signing (R16) ------------------------------------------------------------------------------
  // R12 for the video: a job running; each part a job changed, not yet played to its end in this
  // visit; a warning neither gone nor kept; and rows changed here and not sent.
  function leftOfVideo() {
    var out = [];
    if (pending()) {
      out.push(upper(partName(String(draft.pending.part))) + ", is still being made again.");
    } else if (!rendered()) {
      out.push("This version has no video yet.");
    } else if (clip.failed) {
      out.push("The video could not be checked, so it cannot be played here.");
    } else {
      (Array.isArray(draft.changed) ? draft.changed : []).forEach(function (id) {
        if (!played(String(id))) { out.push("Play " + partName(String(id)) + ", to its end."); }
      });
    }
    var open = (draft.warnings || []).filter(function (w) { return !w.kept; }).length;
    if (open) {
      out.push(open + (open === 1 ? " warning" : " warnings") + " to clear, or to keep with a reason.");
    }
    if (!pending() && rowsDirty()) {
      out.push("You have changes on this page that are not saved or sent.");
    }
    return out;
  }
  function left() {
    if (isVideo(draft)) { return leftOfVideo(); }
    var out = [];
    if (pending()) {
      out.push("The job is still running.");
    } else if (!rendered()) {
      out.push("This version has no clip yet. Re-render it.");
    } else if (clip.failed) {
      out.push("The clip could not be checked, so it cannot be played here.");
    } else if (watched[draft.id] !== draft.version) {
      out.push("Play the clip to its end.");
    }
    var open = (draft.warnings || []).filter(function (w) { return !w.kept; }).length;
    if (open) {
      out.push(open + (open === 1 ? " warning" : " warnings") + " to clear, or to keep with a reason.");
    }
    if (!pending() && (rowsDirty() || wordsDirty())) {
      out.push("You have changes on this page that are not saved or sent.");
    }
    return out;
  }

  function drawAlso() {
    var list = one("ul", also);
    var others = draft && !isVideo(draft) ? questions().filter(function (q) {
      return !q.answer && q.id !== draft.question;
    }) : [];
    var key = (draft ? draft.id : "") + "/" + others.map(function (q) { return q.id; }).join(",");
    also.hidden = !others.length;
    if (also.dataset.key === key) { return; }
    also.dataset.key = key;
    list.textContent = "";
    var mine = draft ? (ticked[draft.id] = ticked[draft.id] || {}) : {};
    others.forEach(function (q) {
      var li = el("li", {});
      var tick = el("label", { "class": "studio-tick" });
      var input = el("input", { type: "checkbox", value: String(q.id) });
      input.checked = mine[q.id] === true;
      input.addEventListener("change", function () { mine[q.id] = input.checked; });
      tick.appendChild(input);
      tick.appendChild(el("span", {}, String(q.text)));
      li.appendChild(tick);
      list.appendChild(li);
    });
  }

  function confirmDiscard(asking) {
    discard.hidden = asking;
    discardYes.hidden = !asking;
    discardNo.hidden = !asking;
  }
  discard.addEventListener("click", function () { confirmDiscard(true); });
  discardNo.addEventListener("click", function () { confirmDiscard(false); });
  discardYes.addEventListener("click", function () {
    if (!draft) { return; }
    send(discardYes, "/studio/drafts/discard", { target_id: target, id: draft.id }, publishOut,
      function () {
        confirmDiscard(false);
        close();
        refresh();
      });
  });

  publish.addEventListener("click", function () {
    if (!ready() || left().length) { return; }
    var body = { target_id: target, id: draft.id };
    var mine = ticked[draft.id] || {};
    var more = questions().filter(function (q) {
      return mine[q.id] === true && !q.answer && q.id !== draft.question;
    }).map(function (q) { return q.id; });
    if (more.length && !isVideo(draft)) { body.also = more; }
    var video = isVideo(draft);
    send(publish, "/studio/drafts/publish", body, publishOut, function (r) {
      receipt.textContent = "";
      // The answer is a pull request until it merges, and the video's page shows nothing of it
      // before then: so this names the pull request and links to no clip.
      var pr = "pull request #" + String(r.data && r.data.pr_number);
      receipt.appendChild(document.createTextNode("Filed as "));
      if (r.data && typeof r.data.pr_url === "string" && /^https:\/\//.test(r.data.pr_url)) {
        receipt.appendChild(el("a", { href: r.data.pr_url }, pr));
      } else {
        receipt.appendChild(document.createTextNode(pr));
      }
      receipt.appendChild(document.createTextNode(video
        ? ". The problem page plays it once it merges." : ". It shows on the video once it merges."));
      receipt.hidden = false;
      if (r.data && r.data.draft) { took(r); } else { draft.state = "published"; draw(); }
      refresh();
    });
  });

  // -- what every control may do now, from the draft in view ------------------------------------
  function sync() {
    var d = draft;
    var busy = pending();
    var open = ready();
    var video = isVideo(d);
    signBox.hidden = !open;
    all(".studio-sign-for").forEach(function (p) {
      p.hidden = p.dataset.for !== (video ? "video" : "answer");
    });
    none.hidden = !!(d && (video ? d.script : d.answer));
    request.hidden = !open;
    working.hidden = !(d && (busy || d.state === "queued" || d.state === "drafting"));
    // F41-R11: while a job runs, which part is being made again, and that nothing else may be asked.
    var job = video && busy ? partName(String(d.pending.part)) : "";
    var says = job ? upper(job) + ", is being made again. This takes a few minutes. " +
      "Nothing more can be asked of the video until it is done." : workingWords;
    if (working.textContent !== says) { working.textContent = says; }
    drawPartTags();
    drawAsks();
    count.textContent = askBox.value.length + " / " + ASK_MAX;
    sendAsk.disabled = !open || busy || !askBox.value.trim();
    all(".studio-taps [data-tap]").forEach(function (b) { b.disabled = !open || busy || !selected; });
    tapRow.textContent = "";
    if (!d) { return; }

    var words = STATES[d.state] || String(d.state);
    if (d.state === "ready" || (video && d.state === "rendering")) {
      words += " · version " + String(d.version);
    }
    if (d.state === "published" && d.published) {
      if (d.published.by) { words += " · signed by " + String(d.published.by); }
      if (d.published.pr_number) {
        words += " · pull request #" + String(d.published.pr_number);
      }
    }
    text(ui.state, words);
    // Why the last thing asked of the draft did not happen: a change that failed or was declined
    // leaves the draft ready at the version it had. A draft that stopped says its reason below.
    var stopped = d.state === "declined" || d.state === "failed";
    ui.note.hidden = !d.reason || stopped;
    text(ui.note, ui.note.hidden ? "" : String(d.reason));

    if (ui.rows) {
      var fixed = !open || busy;
      ui.rows.forEach(function (r, i) {
        r.narration.readOnly = fixed;
        if (r.screen && typeof r.screen === "object") { r.screen.readOnly = fixed; }
        r.node.classList.toggle("selected", r.id === selected);
        if (r.id === selected && open) {
          tapRow.textContent = "About " + (video ? "part " + partNumber(inPart) + ", " : "") +
            "row " + (i + 1) + " of " + ui.rows.length + ": “" + cut(r.narration.value, 80) + "”";
        }
      });
      if (ui.question) { ui.question.readOnly = fixed; }
      if (ui.text) { ui.text.readOnly = fixed; }
      ui.hints.forEach(function (h) { h.hidden = fixed; });
      ui.rerender.hidden = !open;
      ui.rerender.disabled = busy || !(rowsDirty() || !rendered());
      if (ui.save) {
        ui.save.hidden = !open;
        ui.save.disabled = busy || !wordsDirty();
      }
      if (ui.playPart) { ui.playPart.disabled = !(clip.ok && clip.video && spanOf(inPart)); }
      (ui.restores || []).forEach(function (b) { b.disabled = busy; });
    }
    if (!open) { return; }

    drawAlso();
    var remaining = left();
    todo.textContent = "";
    (remaining.length ? remaining : ["Nothing is left."]).forEach(function (line) {
      todo.appendChild(el("li", {}, line));
    });
    publish.disabled = remaining.length > 0;
  }

  // -- reading a running job again: every ten seconds at most, never while hidden ---------------
  function waiting() {
    return !!draft && (pending() || draft.state === "queued" || draft.state === "drafting");
  }
  function plan() {
    watch(); // which draft is in view decides which ones the board reads
    if (timer !== null) { clearTimeout(timer); timer = null; }
    if (!waiting() || document.visibilityState === "hidden") { return; }
    var id = draft.id;
    timer = setTimeout(function () {
      timer = null;
      if (!draft || draft.id !== id) { return; }
      readDraft(id).then(function (r) {
        if (!draft || draft.id !== id) { return; }
        if (r.ok && r.data && r.data.draft) {
          var was = waiting();
          draft = r.data.draft;
          learned(draft);
          draw();
          if (was && !waiting()) { refresh(); }
        } else {
          plan();
        }
      }, plan);
    }, Math.max(0, POLL_MS - since(id)));
  }
  document.addEventListener("visibilitychange", plan);

  // -- the board: drafts the lists say are being made, and that nobody has open -----------------
  // The draft in view is left to plan() above, so no draft is read by two loops.
  function lagging() {
    return questions().filter(function (q) {
      return q.draft && (q.draft_state === "queued" || q.draft_state === "drafting") &&
        !(draft && draft.id === q.draft) && !dropped[q.draft];
    }).map(function (q) { return String(q.draft); });
  }
  function watch() {
    if (boardTimer !== null) { clearTimeout(boardTimer); boardTimer = null; }
    if (reading || document.visibilityState === "hidden") { return; }
    var ids = lagging();
    if (!ids.length) { return; }
    var wait = Math.min.apply(null, ids.map(function (id) {
      return Math.max(0, POLL_MS - since(id));
    }));
    boardTimer = setTimeout(function () {
      boardTimer = null;
      var turn = lagging();
      reading = true;
      (function next() {
        var id = turn.shift();
        if (id === undefined || document.visibilityState === "hidden") {
          reading = false;
          watch();
          return;
        }
        // Asked at its own turn, not when the round began: by now the draft may have been
        // opened, read, or found finished, and each is read every ten seconds at most.
        if (lagging().indexOf(id) < 0 || since(id) < POLL_MS) { next(); return; }
        readDraft(id).then(function (r) {
          if (r.ok && r.data && r.data.draft) {
            learned(r.data.draft);
          } else {
            dropped[id] = true;
          }
          next();
        }, next);
      })();
    }, wait);
  }

  // -- the start: who is signed in, then whether the Studio is theirs to see --------------------
  O.session.then(function (s) {
    if (!s.signed_in) { signIn(); return; }
    login = s.login;
    load().then(function (r) {
      if (r.status === 401) { signIn(); return; }
      if (r.status === 403) {
        say([FOR_STEWARDS + " You are signed in as " + login + ", who is neither."]);
        return;
      }
      if (!r.ok || !r.data) { say([O.errorText(r)]); return; }
      listing = r.data;
      partControls();
      drawLists();
      sync();
      gate.hidden = true;
      grid.hidden = false;
      root.classList.add("studio-ready");
    }, function () { say([DOWN]); });
  }).catch(function () { say([DOWN]); });
})();

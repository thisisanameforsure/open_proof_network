// My problems (F23-T9; R13; D-36 v3.33). /me/ is a static shell: for every problem, the sections
// of its words that wait for a steward's or curator's approval are already in the page, hidden,
// rendered from the same products as the problem pages. Once session.js has the service's answer
// this shows the signed-in login's roles, the waiting sections of each problem they steward, their
// own open pull requests (the service's public GET /submissions.json, kept to their pseudonym) and
// Step down per problem. Signed out it offers Sign in; with the service down it shows nothing more
// than the shell (C7). Everything from the service is set as text.
// F04-T38 (D-25, D-32 v3.35): each problem's unconfirmed literature records are in the shell too
// (.literature-waiting, one .lit-row per record carrying what a confirmation needs as data); a
// steward sees their problems' lists, a curator every problem's, each row with Confirm, drawn by
// literature.js (F04-T54: the same control as the node page's), which calls
// POST /literature/confirm with the proposal's own fields.
// F40-T7 (R22): two more lists from GET /session, each shown only when it has something in it:
// the problems whose viewers' questions wait for an answer (a link to each one's Studio), and the
// reader's own questions that were answered (a link to the video).
(function () {
  "use strict";
  var root = document.querySelector(".me[data-me]");
  if (!root || !window.OPN) { return; }
  var O = window.OPN;
  var el = O.el;
  var pulls = (root.dataset.repo || "").replace(/\/+$/, "") + "/pull/";

  function section(title) {
    var s = el("section", { "class": "me-section" });
    s.appendChild(el("h2", {}, title));
    root.appendChild(s);
    return s;
  }

  // A link the service names is followed only when it is a path of this site: one slash, then
  // anything but a second slash or a backslash. Anything else, and the page builds the link itself.
  function sitePath(page, otherwise) {
    return typeof page === "string" && /^\/(?![\/\\])[^\\\s]*$/.test(page) ? page : otherwise;
  }

  function stepDown(li, target, login) {
    var out = el("span", { "class": "form-error", role: "alert" });
    var b = el("button", { type: "button", "class": "btn btn-ghost" }, "Step down");
    b.addEventListener("click", function () {
      b.disabled = true;
      O.call("POST", "/stewards", {
        target: target, action: "step-down", name: login, link: null, accept: true
      }).then(function (r) {
        if (r.status === 201) {
          li.removeChild(b);
          var p = el("span", { "class": "receipt" }, " Step-down filed: ");
          if (r.data && typeof r.data.pr_url === "string" && r.data.pr_url.indexOf(pulls) === 0) {
            p.appendChild(el("a", { href: r.data.pr_url }, "#" + String(r.data.pr_number)));
          }
          li.appendChild(p);
          return;
        }
        out.textContent = O.errorText(r);
        b.disabled = false;
      }, function () { out.textContent = O.errorText(null); b.disabled = false; });
    });
    li.appendChild(b);
    li.appendChild(out);
  }

  // F34-T23 (R22; D-19 v3.51 (ii)): how you are named. A web session is always a GitHub one, so
  // the login is the service's own record of the pairing; the box asks it to publish that login
  // beside the name (display-name/v2), and is unticked: an identity paired before v3.51 publishes
  // its link only when its holder asks. The call carries a flag, never a login.
  function nameForm(s) {
    var sec = section("How you are named");
    var form = el("form", { "class": "me-name" });
    form.appendChild(el("p", { "class": "cue" },
      "The name the site shows for your pseudonym. With the box ticked, your GitHub login (" +
      s.login + ") is published beside it, and Contributors lists your work and your agents' " +
      "under it. A one-way publication, by pull request."));
    var name = el("input", { type: "text", name: "name", maxlength: "200", required: "required" });
    name.value = s.login;
    var label = el("label", {}, "Name ");
    label.appendChild(name);
    form.appendChild(label);
    var box = el("input", { type: "checkbox", name: "github" });
    var tick = el("label", { "class": "me-name-github" });
    tick.appendChild(box);
    tick.appendChild(document.createTextNode(" Publish my GitHub login, " + s.login + ", with it"));
    form.appendChild(tick);
    var send = el("button", { type: "submit", "class": "btn btn-primary" }, "Publish");
    var out = el("span", { "class": "form-error", role: "alert" });
    form.appendChild(send);
    form.appendChild(out);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      send.disabled = true;
      out.textContent = "";
      O.call("POST", "/me/name", { name: name.value.trim(), github: box.checked }).then(function (r) {
        if (r.status === 201) {
          var p = el("p", { "class": "receipt" }, "Filed: ");
          if (r.data && typeof r.data.pr_url === "string" && r.data.pr_url.indexOf(pulls) === 0) {
            p.appendChild(el("a", { href: r.data.pr_url }, "#" + String(r.data.pr_number)));
          }
          form.appendChild(p);
          return;
        }
        out.textContent = O.errorText(r);
        send.disabled = false;
      }, function () { out.textContent = O.errorText(null); send.disabled = false; });
    });
    sec.appendChild(form);
  }

  function approveAll(sec, target) {
    var approvals;
    try { approvals = JSON.parse(sec.getAttribute("data-approvals") || "[]"); } catch (e) { return; }
    if (!approvals.length) { return; }
    var count = sec.querySelector(".waiting-count");
    var b = el("button", { type: "button", "class": "btn btn-ghost btn-small" },
      "Approve all" + (count ? " " + count.textContent.split(" ")[0] : ""));
    var out = el("span", { "class": "form-error", role: "alert" });
    var node = sec.getAttribute("data-node") || null;
    var filed = [], at = 0;  // a retry resumes at the approval that failed, never re-sends one
    b.addEventListener("click", function () {
      b.disabled = true;
      out.textContent = "";
      var step = function (i) {
        at = i;
        if (i >= approvals.length) {
          b.parentNode.removeChild(b);
          var p = el("p", { "class": "receipt" }, "Approved: ");
          filed.forEach(function (d, k) {
            if (k) { p.appendChild(document.createTextNode(", ")); }
            if (d && typeof d.pr_url === "string" && d.pr_url.indexOf(pulls) === 0) {
              p.appendChild(el("a", { href: d.pr_url }, "#" + String(d.pr_number)));
            }
          });
          sec.appendChild(p);
          return;
        }
        var a = approvals[i];
        O.call("POST", "/approvals", {
          target: target, node: node, kind: a.kind, version: a.version, sections: a.sections
        }).then(function (r) {
          if (r.status === 201) { filed.push(r.data); step(i + 1); return; }
          out.textContent = O.errorText(r);
          b.disabled = false;
        }, function () { out.textContent = O.errorText(null); b.disabled = false; });
      };
      step(at);
    });
    sec.querySelector("h4").appendChild(b);
    sec.appendChild(out);
  }

  // F04-T54: Confirm is literature.js's (one function for /me/ and the node's page).
  var confirmButton = O.literature && O.literature.confirmButton;

  O.session.then(function (s) {
    var intro = root.querySelector(".me-intro");
    if (!s.signed_in) {
      root.appendChild(el("a", { "class": "btn btn-primary", href: O.signInHref("/me/") },
        "Sign in with GitHub"));
      return;
    }
    if (intro) { intro.hidden = true; }
    var roles = ["signed in as " + s.login];
    if (s.curator) { roles.push("curator"); }
    roles.push(s.stewards.length ? "steward of " + s.stewards.join(", ") : "steward of no problem yet");
    root.appendChild(el("p", { "class": "lead me-roles" }, roles.join(" · ")));

    var mine = section("Problems you steward");
    if (!s.stewards.length) {
      var p = el("p", { "class": "cue" }, "None yet. ");
      p.appendChild(el("a", { href: "/steward/" }, "Problems that need a steward →"));
      mine.appendChild(p);
    }
    s.stewards.forEach(function (target) {
      var head = el("h3", {});
      head.appendChild(el("a", { href: "/problems/" + encodeURIComponent(target) + "/" }, target));
      mine.appendChild(head);
      var waiting = root.querySelector('.waiting[data-target="' + target.replace(/[^a-z0-9-]/g, "") + '"]');
      if (waiting) {
        waiting.hidden = false;
        mine.appendChild(waiting);
        // F34-T19 (R20): each statement's waiting words approved in one act — one
        // POST /approvals per version, carrying its sections, in turn.
        Array.prototype.forEach.call(waiting.querySelectorAll(".waiting-statement"), function (sec) {
          approveAll(sec, target);
        });
      } else {
        mine.appendChild(el("p", { "class": "cue" }, "Nothing waits for your approval."));
      }
      var li = el("p", { "class": "me-step-down" });
      stepDown(li, target, s.login);
      mine.appendChild(li);
    });

    // F24-T6 (R8, R9; D-32 v3.34): what waits for the reader on the panels they sit on, from the
    // service's GET /session `awaiting`: motions open for their vote, and invitations to accept.
    // Each links to the problem's page, where the Yes / No and Accept controls are.
    var awaiting = s.awaiting || {};
    function problemLink(target) {
      return el("a", { href: "/problems/" + encodeURIComponent(String(target)) + "/#panel" },
        String(target));
    }
    var votes = section("Waiting for your vote");
    var vs = Array.isArray(awaiting.votes) ? awaiting.votes : [];
    if (!vs.length) { votes.appendChild(el("p", { "class": "cue" }, "No motion waits for your vote.")); }
    var vlist = el("ul", { "class": "me-votes" });
    vs.forEach(function (v) {
      if (!v) { return; }
      var item = el("li", {});
      item.appendChild(problemLink(v.target));
      var subject = v.subject || {};
      var what = v.kind === "invite" ? "invite " + String(subject.login || "") :
        v.kind === "verify-writeup" ? "verify write-up #" + String(subject.writeup) :
        v.kind === "authorship-threshold" ? "set the authorship threshold to " + String(subject.threshold) :
        String(v.kind || "");
      item.appendChild(document.createTextNode(" · motion #" + String(v.motion) + ": " + what +
        " · closes " + String(v.closes || "")));
      vlist.appendChild(item);
    });
    if (vs.length) { votes.appendChild(vlist); }
    var invites = section("Invitations to accept");
    var is = Array.isArray(awaiting.invitations) ? awaiting.invitations : [];
    if (!is.length) { invites.appendChild(el("p", { "class": "cue" }, "No invitation waits for you.")); }
    var ilist = el("ul", { "class": "me-invitations" });
    is.forEach(function (inv) {
      if (!inv) { return; }
      var item = el("li", {});
      item.appendChild(problemLink(inv.target));
      item.appendChild(document.createTextNode(" · motion #" + String(inv.motion) +
        (inv.note ? " · asked for: " + String(inv.note) : "")));
      ilist.appendChild(item);
    });
    if (is.length) { invites.appendChild(ilist); }

    // F26-T11 (R15; D-9 v3.39): the review questions waiting for the reader as a review's intent
    // signer, from GET /session `reviews` — the same questions the App's notice names on GitHub.
    // Each links to the review page, where the answer form is.
    var asked = section("Questions waiting for your answer");
    var qs = Array.isArray(s.reviews) ? s.reviews : [];
    if (!qs.length) { asked.appendChild(el("p", { "class": "cue" }, "No review question waits for you.")); }
    var qlist = el("ul", { "class": "me-reviews" });
    qs.forEach(function (q) {
      if (!q) { return; }
      var item = el("li", {});
      item.appendChild(el("a", { href: "/problems/" + encodeURIComponent(String(q.target)) + "/review/" },
        String(q.target)));
      item.appendChild(document.createTextNode(" · " + String(q.question || "") + ": " + String(q.text || "")));
      qlist.appendChild(item);
    });
    if (qs.length) { asked.appendChild(qlist); }

    // F40-T7 (R22): what the Studio has for the reader, from GET /session. `questions` is, for a
    // steward or curator, each problem whose viewers' questions wait for an answer, with how many
    // wait and how many drafts are ready to read; each links to that problem's Studio. `answered`
    // is the reader's own questions that now have an answer; each links to the video. A list with
    // nothing in it is not shown, heading and all, so most people see neither.
    function count(n, one, many) { return String(n) + " " + (n === 1 ? one : many); }
    function whole(n) { return typeof n === "number" && n >= 0 ? Math.floor(n) : 0; }
    var waiting = (Array.isArray(s.questions) ? s.questions : []).filter(function (w) {
      return w && typeof w.target === "string" && w.target;
    });
    if (waiting.length) {
      var wsec = section("Questions waiting for an answer");
      wsec.appendChild(el("p", { "class": "cue" },
        "Viewers asked these on a problem's video. In the Studio you read a draft answer, " +
        "change it, and sign it."));
      var wlist = el("ul", { "class": "me-questions" });
      waiting.forEach(function (w) {
        var item = el("li", {});
        var studio = "/problems/" + encodeURIComponent(w.target) + "/studio/";
        item.appendChild(el("a", { href: sitePath(w.page, studio) }, w.target));
        var ready = whole(w.to_read);
        item.appendChild(document.createTextNode(
          " · " + count(whole(w.waiting), "question waiting", "questions waiting") + " · " +
          (ready ? count(ready, "draft ready to read", "drafts ready to read") : "no draft to read yet")));
        wlist.appendChild(item);
      });
      wsec.appendChild(wlist);
    }
    var answered = (Array.isArray(s.answered) ? s.answered : []).filter(function (a) {
      return a && typeof a.target === "string" && a.target && typeof a.text === "string";
    });
    if (answered.length) {
      var asec = section("Your questions that were answered");
      var alist = el("ul", { "class": "me-answered" });
      answered.forEach(function (a) {
        var item = el("li", {});
        var at = "/problems/" + encodeURIComponent(a.target) + "/#video";
        item.appendChild(el("a", { href: sitePath(a.page, at) }, a.text));
        item.appendChild(document.createTextNode(" · " + a.target));
        alist.appendChild(item);
      });
      asec.appendChild(alist);
    }

    // F04-T38: the literature records waiting for a steward's or curator's confirmation — the
    // steward's problems, or for a curator every problem the shell carries a list for.
    var lit = section("Literature statuses awaiting your confirmation");
    var lists = Array.prototype.slice.call(root.querySelectorAll(".literature-waiting[data-target]"));
    var confirmable = lists.filter(function (list) {
      return s.curator || s.stewards.indexOf(list.dataset.target) >= 0;
    });
    if (!confirmable.length) {
      lit.appendChild(el("p", { "class": "cue" }, "Nothing waits for your confirmation."));
    }
    confirmable.forEach(function (list) {
      var head = el("h3", {});
      head.appendChild(el("a", { href: "/problems/" + encodeURIComponent(list.dataset.target) + "/" },
        list.dataset.target));
      lit.appendChild(head);
      list.hidden = false;
      lit.appendChild(list);
      if (confirmButton) {
        Array.prototype.forEach.call(list.querySelectorAll(".lit-row"), confirmButton);
      }
    });

    var prs = section("Your open pull requests");
    var list = el("ul", { "class": "me-prs" });
    prs.appendChild(list);
    // The public listing, read as in-review.js reads it: no credentials, filtered here.
    nameForm(s);

    fetch(O.api + "/submissions.json", { credentials: "omit" }).then(function (resp) {
      return resp.json().then(function (d) { return { ok: resp.ok, status: resp.status, data: d }; },
        function () { return { ok: false, status: resp.status, data: null }; });
    }).then(function (r) {
      var open = r.ok && r.data && Array.isArray(r.data.open) ? r.data.open : null;
      if (!open) { prs.appendChild(el("p", { "class": "cue" }, O.errorText(r))); return; }
      var who = String(s.pseudonym || s.login).toLowerCase();
      var own = open.filter(function (e) { return e && String(e.pseudonym || "").toLowerCase() === who; });
      if (!own.length) { prs.appendChild(el("p", { "class": "cue" }, "None open.")); return; }
      own.forEach(function (e) {
        var item = el("li", {});
        var number = "#" + String(e.pr_number);
        if (typeof e.pr_url === "string" && pulls !== "/pull/" && e.pr_url.indexOf(pulls) === 0) {
          item.appendChild(el("a", { href: e.pr_url }, number));
        } else { item.appendChild(document.createTextNode(number)); }
        item.appendChild(document.createTextNode(" · " + String(e.kind || "") +
          (e.node_id ? " on " + String(e.node_id) : e.target_id ? " on " + String(e.target_id) : "")));
        list.appendChild(item);
      });
    }, function () { prs.appendChild(el("p", { "class": "cue" }, O.errorText(null))); });
  }).catch(function () { /* the shell stays as rendered */ });
})();

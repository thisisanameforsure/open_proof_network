// F36-T7: a settled problem keeps its routes, its review and its record folded. A link that names
// something inside a fold (#statement, #people, a label's note), or a statement of the drawing
// (#node=<id>), opens the folds around it; a fold that opens tells the drawing inside it to measure
// itself again, since nothing inside a closed fold has a size.
(function () {
  "use strict";
  function open(el) {
    var opened = false;
    for (var n = el; n; n = n.parentElement) {
      if (n.tagName === "DETAILS" && !n.open) { n.open = true; opened = true; }
    }
    return opened;
  }
  function reveal() {
    var id = decodeURIComponent(window.location.hash.slice(1));
    if (!id) { return; }
    var drawing = /(^|&)(node|view|band)=/.test(id);
    var el = drawing ? document.querySelector("#proof .graph-grid") : document.getElementById(id);
    if (el && el.offsetParent === null && el.closest(".view[hidden]")) { return; }
    if (el && open(el)) { el.scrollIntoView(); }
  }
  Array.prototype.forEach.call(document.querySelectorAll("details.settled-fold"), function (d) {
    d.addEventListener("toggle", function () {
      if (d.open) { window.dispatchEvent(new Event("resize")); }
    });
  });
  window.addEventListener("hashchange", reveal);
  reveal();
})();

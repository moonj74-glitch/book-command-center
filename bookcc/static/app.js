/* Book Command Center dashboard behaviour. Everything still works with scripts off; this only makes it easier. */
(function () {
  "use strict";
  var doc = document;

  /* ---- theme: system, dark or light; remembered in this browser only ---- */
  var THEMES = ["system", "dark", "light"];
  function currentTheme() {
    try { return localStorage.getItem("bcc-theme") || "system"; } catch (e) { return "system"; }
  }
  function applyTheme(t) {
    if (t === "dark" || t === "light") doc.documentElement.setAttribute("data-theme", t);
    else doc.documentElement.removeAttribute("data-theme");
    var b = doc.getElementById("theme-toggle");
    if (b) b.textContent = "Theme: " + (t === "system" ? "match Windows" : t);
  }
  var toggle = doc.getElementById("theme-toggle");
  if (toggle) {
    applyTheme(currentTheme());
    toggle.addEventListener("click", function () {
      var next = THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length];
      try { if (next === "system") localStorage.removeItem("bcc-theme"); else localStorage.setItem("bcc-theme", next); } catch (e) { }
      applyTheme(next);
    });
  }

  /* ---- "/" jumps to search ---- */
  doc.addEventListener("keydown", function (ev) {
    if (ev.key !== "/" || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var t = ev.target, tag = t && t.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
    var q = doc.getElementById("q");
    if (q) { ev.preventDefault(); q.focus(); q.select(); }
  });

  /* ---- forms: ask before anything that undoes or removes; show that long actions are working ---- */
  doc.addEventListener("submit", function (ev) {
    var f = ev.target;
    if (!(f instanceof HTMLFormElement)) return;
    var btn = ev.submitter;
    var ask = (btn && btn.getAttribute("data-confirm")) || f.getAttribute("data-confirm");
    if (ask && !window.confirm(ask)) { ev.preventDefault(); return; }
    if (f.method.toLowerCase() !== "post") return;
    if (btn && btn.name) {                      // a disabled button's value would not be sent, so carry it along
      var h = doc.createElement("input");
      h.type = "hidden"; h.name = btn.name; h.value = btn.value;
      f.appendChild(h);
    }
    var busy = (btn && btn.getAttribute("data-busy")) || f.getAttribute("data-busy") || "Working…";
    Array.prototype.forEach.call(f.querySelectorAll("button"), function (b) { b.disabled = true; });
    if (btn) btn.textContent = busy;
  });

  /* ---- messages: dismiss, and don't show them again on reload ---- */
  Array.prototype.forEach.call(doc.querySelectorAll(".msg .x"), function (x) {
    x.addEventListener("click", function () { x.parentNode.remove(); });
  });
  if (window.history && history.replaceState && /[?&](msg|err)=/.test(location.search)) {
    var u = new URL(location.href);
    u.searchParams.delete("msg"); u.searchParams.delete("err");
    history.replaceState(null, "", u.pathname + (u.search || "") + u.hash);
  }

  /* ---- book library: filter by words and by stage ---- */
  var lib = doc.getElementById("library");
  if (lib) {
    var box = doc.getElementById("libfilter"), pills = lib.querySelectorAll(".pill[data-stage]"), shown = doc.getElementById("libcount");
    var stage = "all";
    var run = function () {
      var words = (box && box.value || "").toLowerCase().split(/\s+/).filter(Boolean), total = 0;
      Array.prototype.forEach.call(lib.querySelectorAll(".libgroup"), function (g) {
        var n = 0;
        Array.prototype.forEach.call(g.querySelectorAll(".book"), function (c) {
          var text = c.getAttribute("data-text") || "", st = c.getAttribute("data-stage") || "";
          var ok = (stage === "all" || st === stage || (stage === "pilot" && c.hasAttribute("data-pilot")))
            && words.every(function (w) { return text.indexOf(w) >= 0; });
          c.classList.toggle("hidden", !ok);
          if (ok) n++;
        });
        g.classList.toggle("hidden", n === 0);
        var cnt = g.querySelector(".groupcount");
        if (cnt) cnt.textContent = "(" + n + ")";
        total += n;
      });
      if (shown) shown.textContent = total + (total === 1 ? " book" : " books");
    };
    if (box) box.addEventListener("input", run);
    Array.prototype.forEach.call(pills, function (p) {
      p.addEventListener("click", function () {
        stage = p.getAttribute("data-stage");
        Array.prototype.forEach.call(pills, function (o) { o.setAttribute("aria-pressed", o === p ? "true" : "false"); });
        run();
      });
    });
    run();
  }
})();

/* ---- copy buttons: the prompt, the instructions for an AI, a packet folder ---- */
(function () {
  "use strict";
  function copied(btn, ok) {
    var was = btn.getAttribute("data-label") || btn.textContent;
    btn.setAttribute("data-label", was);
    btn.textContent = ok ? "Copied ✓" : "Select and copy it (Ctrl+C)";
    setTimeout(function () { btn.textContent = was; }, 2200);
  }
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("[data-copy]");
    if (!btn) return;
    var el = document.querySelector(btn.getAttribute("data-copy"));
    if (!el) return;
    var text = "value" in el ? el.value : el.textContent;
    var fallback = function () {
      try { el.focus(); el.select && el.select(); copied(btn, document.execCommand("copy")); } catch (e) { copied(btn, false); }
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { copied(btn, true); }, fallback);
    } else { fallback(); }
  });
})();

/* ---- what's new: shown once for each version, in this browser ---- */
(function () {
  "use strict";
  var note = document.getElementById("whatsnew");
  if (!note) return;
  var v = note.getAttribute("data-version"), seen = null;
  try { seen = localStorage.getItem("bcc-seen-version"); } catch (e) { return; }   // no storage: don't nag every visit
  if (seen === v) return;
  note.classList.remove("hidden");
  var done = function () { try { localStorage.setItem("bcc-seen-version", v); } catch (e) { } note.classList.add("hidden"); };
  Array.prototype.forEach.call(note.querySelectorAll("a, [data-dismiss]"), function (el) { el.addEventListener("click", done); });
})();

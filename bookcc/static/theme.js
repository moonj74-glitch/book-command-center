/* Applies the chosen theme before the page is drawn (no flash). The choice lives only in this browser. */
(function () {
  try {
    var t = localStorage.getItem("bcc-theme");
    if (t === "dark" || t === "light") document.documentElement.setAttribute("data-theme", t);
  } catch (e) { /* private window or blocked storage: follow the system setting */ }
})();

// The one-time sign-in key arrives after the # in the link the launcher opens.
// On the sign-in page it is handed to the dashboard. On a page that is already signed in it is not needed: it is only
// taken out of the address bar and the history. A link opened in a tab that already shows the page changes only the
// part after the #, so that is watched for too. Without a key, the address is left alone.
(function () {
  function go() {
    var key = location.hash.slice(1);
    if (!/^[A-Za-z0-9_-]{40,}$/.test(key)) return;      // a section name, not a key
    history.replaceState(null, '', location.pathname + location.search);
    var f = document.getElementById('login');
    if (f) { f.elements.key.value = key; f.submit(); }
  }
  window.addEventListener('hashchange', go);
  go();
})();

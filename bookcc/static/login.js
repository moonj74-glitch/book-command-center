// Sign-in page: hand the one-time key from the link (after the #) to the dashboard, and take it out of the address bar.
// A link opened in a tab that already shows this page changes only the part after the #, so that is watched for too.
(function () {
  function go() {
    var key = location.hash.slice(1);
    history.replaceState(null, '', '/');
    if (key) { var f = document.getElementById('login'); f.elements.key.value = key; f.submit(); }
  }
  window.addEventListener('hashchange', go);
  go();
})();

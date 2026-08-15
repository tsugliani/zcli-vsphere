
(function () {
  // Two tabs over one question. The TUI is selected first because it is what somebody
  // opens; the choice is remembered, because a reader comparing four use cases wants the
  // same surface on each rather than clicking twice per case.
  var KEY = 'zcli-surface';
  function apply(root, surface) {
    root.querySelectorAll('.case').forEach(function (item) {
      var tabs = item.querySelectorAll('.tab');
      if (!tabs.length) return;
      var have = Array.prototype.map.call(tabs, function (t) { return t.dataset.surface; });
      var want = have.indexOf(surface) === -1 ? have[0] : surface;
      tabs.forEach(function (tab) {
        tab.setAttribute('aria-selected', String(tab.dataset.surface === want));
      });
      item.querySelectorAll('.shot').forEach(function (shot) {
        shot.classList.toggle('on', shot.dataset.surface === want);
      });
    });
  }
  function wire(root) {
    root.addEventListener('click', function (event) {
      var tab = event.target.closest('.tab');
      if (tab) {
        var surface = tab.dataset.surface;
        try { localStorage.setItem(KEY, surface); } catch (e) {}
        apply(document, surface);
        return;
      }
      var wide = event.target.closest('.wide');
      if (wide) {
        // Three widths rather than two: comfortable for reading, wide for a 200-column
        // capture, and full for when the picture is the whole point.
        var body = document.body;
        if (!body.classList.contains('wide')) body.classList.add('wide');
        else if (!body.classList.contains('full')) body.classList.add('full');
        else body.classList.remove('wide', 'full');
      }
    });
  }
  // `?surface=cli` picks the tab from the URL — which makes a link to "the CLI answer to
  // this question" possible, and gives the browser check something to drive without a
  // synthetic click.
  var asked = new URLSearchParams(location.search).get('surface');
  var saved = asked || 'tui';
  if (!asked) { try { saved = localStorage.getItem(KEY) || 'tui'; } catch (e) {} }
  apply(document, saved);
  wire(document);
  window.__zcliApply = apply;
  window.__zcliSurface = saved;
})();

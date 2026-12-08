
(function () {
  // ── the rail ──────────────────────────────────────────────────────────────
  // Injected rather than written into every page: the rail is identical everywhere and a
  // release adds a link to it, which used to be a one-line change to ninety files. Which
  // entry is active, and which fold is open, is decided here from `<body data-page>`.
  //
  // First thing in this file on purpose — the search below asks for `#q`, which lives
  // inside the rail.
  var railBox = document.querySelector('.rail');
  if (railBox && window.__zcliNav && !railBox.querySelector('.topic')) {
    railBox.insertAdjacentHTML('beforeend', window.__zcliNav);
    var slug = document.body.dataset.page || 'index';
    railBox.querySelectorAll('a[data-page]').forEach(function (link) {
      link.classList.toggle('active', link.dataset.page === slug);
    });
    var open = railBox.querySelector('.kids[data-of="' + slug + '"]');
    if (!open) {
      railBox.querySelectorAll('.kids').forEach(function (block) {
        if (block.querySelector('a[data-page="' + slug + '"]')) open = block;
      });
    }
    railBox.querySelectorAll('.kids').forEach(function (block) {
      block.hidden = block !== open;
    });
  }
})();

(function () {
  // ── search ────────────────────────────────────────────────────────────────
  // Over titles first and text second, because somebody typing "mac" wants the page
  // about finding by MAC before every page that mentions one.
  var INDEX = window.__zcliIndex || [];
  var box = document.getElementById('q');
  var results = document.getElementById('results');
  var cursor = 0, shown = [];

  function score(entry, needle) {
    var title = entry.title.toLowerCase(), text = entry.text.toLowerCase();
    if (title === needle) return 100;
    if (title.indexOf(needle) === 0) return 80;
    if (title.indexOf(needle) !== -1) return 60;
    if ((entry.blurb || '').toLowerCase().indexOf(needle) !== -1) return 40;
    if (text.indexOf(needle) !== -1) return 20;
    return 0;
  }
  function context(entry, needle) {
    var at = entry.text.toLowerCase().indexOf(needle);
    if (at === -1) return entry.topic || entry.blurb || '';
    var from = Math.max(0, at - 40);
    return (from ? '…' : '') + entry.text.slice(from, at + needle.length + 60) + '…';
  }
  function draw() {
    if (!shown.length) {
      results.innerHTML = '<div class="empty">nothing matches</div>';
      results.hidden = false;
      return;
    }
    results.innerHTML = shown.map(function (item, index) {
      return '<a href="' + item.href + '" data-page="' + item.slug + '"' +
        (index === cursor ? ' class="on"' : '') + '><b>' + item.title + '</b>' +
        '<em>' + (item.topic ? item.topic + ' · ' : '') + item.context + '</em></a>';
    }).join('');
    results.hidden = false;
  }
  function search(text) {
    var needle = text.trim().toLowerCase();
    if (needle.length < 2) { results.hidden = true; shown = []; return; }
    shown = INDEX.map(function (entry) {
      return {
        slug: entry.slug, title: entry.title, topic: entry.topic,
        href: window.__zcliBundle ? '#' + entry.slug :
          (entry.slug === 'index' ? 'index.html' : entry.slug + '.html'),
        rank: score(entry, needle), context: context(entry, needle)
      };
    }).filter(function (item) { return item.rank > 0; })
      .sort(function (a, b) { return b.rank - a.rank; }).slice(0, 12);
    cursor = 0;
    draw();
  }
  if (box) {
    box.addEventListener('input', function () { search(box.value); });
    box.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') { results.hidden = true; box.blur(); }
      if (!shown.length) return;
      if (event.key === 'ArrowDown') { cursor = (cursor + 1) % shown.length; draw(); event.preventDefault(); }
      if (event.key === 'ArrowUp') { cursor = (cursor - 1 + shown.length) % shown.length; draw(); event.preventDefault(); }
      if (event.key === 'Enter') {
        var pick = results.querySelectorAll('a')[cursor];
        if (pick) pick.click();
        event.preventDefault();
      }
    });
    document.addEventListener('keydown', function (event) {
      var typing = /^(INPUT|TEXTAREA)$/.test((event.target.tagName || ''));
      if (!typing && (event.key === '/' || (event.key === 'k' && (event.metaKey || event.ctrlKey)))) {
        box.focus(); box.select(); event.preventDefault();
      }
    });
    document.addEventListener('click', function (event) {
      if (!event.target.closest('.search')) results.hidden = true;
    });
  }
})();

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
      item.dataset.surface = want;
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
        // A toggle, because that is what a button that looks like this is read as. It
        // used to cycle three widths — comfortable, wide, and a third that hid the
        // navigation rail — and the third one broke the page: the rail is the first
        // column of a grid whose width is declared in the grid, so hiding it left the
        // content beside a 280px hole. Nobody reported the third state as missing; it was
        // reported as a second click that breaks the layout, which is the same thing said
        // from the outside.
        var on = document.body.classList.toggle('wide');
        wide.setAttribute('aria-pressed', on ? 'true' : 'false');
        wide.title = on ? 'Normal width' : 'Wider view';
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

  // ── light and dark ────────────────────────────────────────────────────────
  // One attribute on <html>; every colour on the page is a variable keyed off it,
  // including the ones inside the captures. Nothing is fetched and nothing is redrawn.
  var THEME = 'zcli-theme';
  function paint(name) {
    document.documentElement.dataset.theme = name;
    document.querySelectorAll('.theme-toggle').forEach(function (button) {
      button.textContent = name === 'light' ? '◑ dark' : '◐ light';
      button.setAttribute('aria-label', 'switch to the ' +
        (name === 'light' ? 'dark' : 'light') + ' theme');
    });
    try { localStorage.setItem(THEME, name); } catch (e) {}
  }
  // What the reader asked for, then what they chose last time, then what their system
  // says — the same order the tool itself resolves `--theme` in.
  var wanted = new URLSearchParams(location.search).get('theme');
  if (!wanted) { try { wanted = localStorage.getItem(THEME); } catch (e) {} }
  if (!wanted) {
    wanted = window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches
      ? 'light' : 'dark';
  }
  paint(wanted === 'light' ? 'light' : 'dark');
  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('.theme-toggle');
    if (!button) return;
    paint(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light');
  });
})();

(function () {
  // ── the rail folds ────────────────────────────────────────────────────────
  // A section opens when you go to it and closes when you click it again. The rail is
  // rendered with one section open — the one you are reading — and that was the whole of
  // it: clicking the section you were already in reloaded the page you were already on
  // and left it open, so there was no way to close a section at all.
  var rail = document.querySelector('.rail');
  if (!rail) return;

  function blocks() { return rail.querySelectorAll('.kids'); }

  // Which fold belongs to a page: its own, or the one holding it as a child.
  function foldFor(slug) {
    var own = rail.querySelector('.kids[data-of="' + slug + '"]');
    if (own) return own;
    var holding = null;
    blocks().forEach(function (block) {
      if (block.querySelector('a[data-page="' + slug + '"]')) holding = block;
    });
    return holding;
  }

  // Called by the bundle's router as well, where nothing reloads and this is the only
  // thing that opens a section.
  window.__zcliRail = function (slug) {
    var open = foldFor(slug);
    blocks().forEach(function (block) { block.hidden = block !== open; });
  };

  rail.addEventListener('click', function (event) {
    var topic = event.target.closest('a.topic');
    if (!topic) return;
    var fold = rail.querySelector('.kids[data-of="' + topic.dataset.page + '"]');
    if (!fold) return;
    if (topic.classList.contains('active')) {
      // The page you are on: this click is about the rail, not about going anywhere.
      // Stopped here so the bundle's router — which listens on the document — does not
      // also treat it as navigation.
      event.preventDefault();
      event.stopPropagation();
      fold.hidden = !fold.hidden;
      return;
    }
    window.__zcliRail(topic.dataset.page);
  });
})();

(function () {
  // ── the screencasts ───────────────────────────────────────────────────────
  // A player is made when its article comes into view, not when the page loads: the
  // player measures the box it is given to fit the terminal to it, and in the bundle
  // every page but the first is display:none until the router shows it — a player made
  // there measures nothing and draws at the wrong size for good. The observer also
  // means a page with three recordings does not fetch three before the reader has
  // scrolled to one.
  var players = document.querySelectorAll('.cast-player');
  if (!players.length) return;

  // The bundle carries each recording inline, gzipped and base64, in a script tag the
  // article points at — 1.8 MB of terminal redraws is 50 KB compressed, and a
  // one-file page must carry everything it shows. The browser inflates it itself.
  function inflate(id) {
    if (typeof DecompressionStream === 'undefined') {
      return Promise.reject(new Error('no DecompressionStream'));
    }
    var raw = atob(document.getElementById(id).textContent.trim());
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    var stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream).text();
  }
  function start(box) {
    if (box.dataset.ready || typeof AsciinemaPlayer === 'undefined') return;
    box.dataset.ready = '1';
    var auto = box.dataset.autoplay === '1';
    var options = {
      theme: 'zcli', fit: 'width', preload: true,
      terminalFontFamily: "'zmono', ui-monospace, monospace",
      poster: box.dataset.poster || 'npt:0:05',
      autoPlay: auto, loop: auto
    };
    if (box.dataset.inline) {
      inflate(box.dataset.inline).then(function (text) {
        AsciinemaPlayer.create({ data: text }, box, options);
      }, function () {
        box.innerHTML = '<p class="note">This browser cannot unpack the recording ' +
          'carried in this file; the multi-page site plays it.</p>';
      });
      return;
    }
    AsciinemaPlayer.create({ url: box.dataset.cast }, box, options);
  }
  if (!('IntersectionObserver' in window)) { players.forEach(start); return; }
  var seen = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      start(entry.target);
      seen.unobserve(entry.target);
    });
  }, { rootMargin: '200px' });
  players.forEach(function (box) { seen.observe(box); });
})();

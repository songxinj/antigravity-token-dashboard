/* Antigravity Token Dashboard - Multi-Select Option List DOM Rendering & Focus Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function buildMultiSelectOptionRow(cfg, it, selected, sem) {
    var key = cfg.getKey(it);
    var checked = selected.has(key);

    var row = document.createElement('div');
    row.className = 'dropdown-option' + (checked ? ' is-selected' : '');
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', checked ? 'true' : 'false');
    row.setAttribute(cfg.attrName, String(key));
    row.tabIndex = -1;
    row.title = cfg.getTitle(it);

    var cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.className = 'custom-checkbox';
    cb.tabIndex = -1;
    cb.checked = checked;
    cb.setAttribute('aria-hidden', 'true');
    row.appendChild(cb);

    if (cfg.getDotColor) {
      var dot = document.createElement('span');
      dot.className = 'model-dot';
      dot.style.backgroundColor = cfg.getDotColor(it, sem);
      row.appendChild(dot);
    }

    var lbl = document.createElement('span');
    lbl.className = 'dropdown-option-label';
    lbl.textContent = it.name;
    row.appendChild(lbl);

    var meta = document.createElement('span');
    meta.className = 'dropdown-option-meta';
    meta.textContent = cfg.getMeta(it);
    row.appendChild(meta);
    return row;
  }

  function syncMultiSelectFocus(cfg, listEl, rowSelector, idx, scrollInto, moveDomFocus) {
    if (!listEl) {
      state[cfg.focusStateKey] = -1;
      return;
    }
    var opts = listEl.querySelectorAll(rowSelector);
    if (!opts.length) {
      state[cfg.focusStateKey] = -1;
      return;
    }
    var next = ((idx % opts.length) + opts.length) % opts.length;
    state[cfg.focusStateKey] = next;
    for (var i = 0; i < opts.length; i++) {
      opts[i].classList.toggle('is-focused', i === next);
    }
    if (moveDomFocus && typeof opts[next].focus === 'function') {
      opts[next].focus({ preventScroll: !scrollInto });
    }
    if (scrollInto && typeof opts[next].scrollIntoView === 'function') {
      opts[next].scrollIntoView({ block: 'nearest' });
    }
  }

  function renderMultiSelectOptions(cfg, listEl, rowSelector, items, selected) {
    if (!listEl) return;
    var q = String(state[cfg.searchStateKey] || '').trim().toLowerCase();
    listEl.innerHTML = '';

    var visible = [];
    for (var i = 0; i < items.length; i++) {
      if (!q || cfg.matches(items[i], q)) visible.push(items[i]);
    }
    if (!visible.length) {
      var empty = document.createElement('div');
      empty.className = 'dropdown-empty';
      empty.textContent = cfg.emptyText;
      listEl.appendChild(empty);
      state[cfg.focusStateKey] = -1;
      return;
    }

    var sem = cfg.getDotColor ? App.getSemanticColors() : null;
    var frag = document.createDocumentFragment();
    for (var k = 0; k < visible.length; k++) {
      frag.appendChild(buildMultiSelectOptionRow(cfg, visible[k], selected, sem));
    }
    listEl.appendChild(frag);

    if (state[cfg.focusStateKey] >= visible.length) {
      state[cfg.focusStateKey] = visible.length - 1;
    }
    if (state[cfg.focusStateKey] >= 0) {
      syncMultiSelectFocus(cfg, listEl, rowSelector, state[cfg.focusStateKey], false, false);
    }
  }

  function syncMultiSelectCheckboxesUI(cfg, listEl, rowSelector, selected) {
    if (!listEl) return;
    var rows = listEl.querySelectorAll(rowSelector);
    for (var i = 0; i < rows.length; i++) {
      var key = cfg.parseKey(rows[i].getAttribute(cfg.attrName));
      var checked = key !== null && selected.has(key);
      rows[i].classList.toggle('is-selected', checked);
      rows[i].setAttribute('aria-selected', checked ? 'true' : 'false');
      var cb = rows[i].querySelector('input[type="checkbox"]');
      if (cb) cb.checked = checked;
    }
  }

  App.MultiSelectView = {
    syncFocus: syncMultiSelectFocus,
    renderOptions: renderMultiSelectOptions,
    syncCheckboxes: syncMultiSelectCheckboxesUI
  };
})(typeof window !== 'undefined' ? window : globalThis);

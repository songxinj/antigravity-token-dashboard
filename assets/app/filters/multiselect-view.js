/* Antigravity Token Dashboard - Multi-Select Option List DOM Rendering & Focus Helpers */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function getItemKeys(cfg, it) {
    return cfg.getKeys ? cfg.getKeys(it) : [cfg.getKey(it)];
  }

  function getItemSelectionState(cfg, it, selected) {
    var keys = getItemKeys(cfg, it);
    var sel = 0;
    for (var i = 0; i < keys.length; i++) {
      if (selected.has(keys[i])) sel += 1;
    }
    return { sel: sel, total: keys.length, all: keys.length > 0 && sel === keys.length, partial: sel > 0 && sel < keys.length };
  }

  function buildGroupBuckets(cfg, items, allowNoPrimary) {
    if (!cfg.getGroup || !Array.isArray(cfg.groups) || !cfg.groups.length) return null;
    var map = Object.create(null);
    var buckets = [];
    for (var g = 0; g < cfg.groups.length; g++) {
      var def = cfg.groups[g];
      var b = {
        key: def.key, label: def.label, summaryLabel: def.summaryLabel || def.label,
        isPrimary: Boolean(def.isPrimary), items: [], keys: []
      };
      map[def.key] = b;
      buckets.push(b);
    }
    var hasPrimary = false;
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var bucket = map[cfg.getGroup(it)] || buckets[buckets.length - 1];
      bucket.items.push(it);
      var itemKeys = getItemKeys(cfg, it);
      for (var k = 0; k < itemKeys.length; k++) bucket.keys.push(itemKeys[k]);
      if (bucket.isPrimary) hasPrimary = true;
    }
    if (!hasPrimary && !allowNoPrimary) return null;
    return buckets.filter(function (b) { return b.items.length > 0; });
  }

  function countBucketSelection(cfg, bucket, selected) {
    var rawSel = 0;
    for (var i = 0; i < bucket.keys.length; i++) {
      if (selected.has(bucket.keys[i])) rawSel += 1;
    }
    var itemSel = 0;
    for (var j = 0; j < bucket.items.length; j++) {
      if (getItemSelectionState(cfg, bucket.items[j], selected).sel > 0) itemSel += 1;
    }
    return { rawSel: rawSel, rawTotal: bucket.keys.length, itemSel: itemSel, itemTotal: bucket.items.length };
  }

  function findExactSelectedGroup(cfg, items, selected) {
    var buckets = buildGroupBuckets(cfg, items);
    if (!buckets || buckets.length < 2 || !selected || selected.size === 0) return null;
    for (var i = 0; i < buckets.length; i++) {
      var b = buckets[i];
      if (b.keys.length !== selected.size) continue;
      if (countBucketSelection(cfg, b, selected).rawSel === b.keys.length) return b;
    }
    return null;
  }

  function resolveActiveGroupFilter(cfg, buckets) {
    var raw = cfg.groupFilterStateKey ? String(state[cfg.groupFilterStateKey] || 'all') : 'all';
    if (!raw || raw === 'all' || !buckets) return 'all';
    for (var i = 0; i < buckets.length; i++) {
      if (buckets[i].key === raw) return raw;
    }
    return 'all';
  }

  function filterVisibleItems(cfg, items, activeGroup) {
    var q = String(state[cfg.searchStateKey] || '').trim().toLowerCase();
    var out = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (activeGroup !== 'all' && cfg.getGroup && cfg.getGroup(it) !== activeGroup) continue;
      if (q && !cfg.matches(it, q)) continue;
      out.push(it);
    }
    return out;
  }

  function applyOptionRowState(row, st) {
    row.classList.toggle('is-selected', st.all);
    row.classList.toggle('is-partial', st.partial);
    row.setAttribute('aria-selected', st.all ? 'true' : (st.partial ? 'mixed' : 'false'));
    var cb = row.querySelector('.custom-checkbox');
    if (cb) {
      cb.checked = st.all;
      cb.indeterminate = st.partial;
    }
  }

  function buildMultiSelectOptionRow(cfg, it, selected, sem, grouped) {
    var key = cfg.getKey(it);
    var st = getItemSelectionState(cfg, it, selected);

    var row = document.createElement('div');
    row.className = 'dropdown-option' + (grouped ? ' is-grouped' : '');
    row.setAttribute('role', 'option');
    row.setAttribute(cfg.attrName, String(key));
    row.tabIndex = -1;
    row.title = cfg.getTitle(it);

    var cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.setAttribute('type', 'checkbox');
    cb.className = 'custom-checkbox';
    cb.tabIndex = -1;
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

    applyOptionRowState(row, st);
    return row;
  }

  function applyGroupHeadState(headEl, stats) {
    var allChecked = stats.rawTotal > 0 && stats.rawSel === stats.rawTotal;
    var partial = stats.rawSel > 0 && stats.rawSel < stats.rawTotal;
    headEl.classList.toggle('is-all-selected', allChecked);
    headEl.classList.toggle('is-partial', partial);
    var cb = headEl.querySelector('.custom-checkbox');
    if (cb) {
      cb.checked = allChecked;
      cb.indeterminate = partial;
    }
    var cnt = headEl.querySelector('.dropdown-group-count');
    if (cnt) cnt.textContent = stats.itemSel + '/' + stats.itemTotal;
  }

  function buildGroupHeaderRow(cfg, bucket, selected) {
    var head = document.createElement('div');
    head.className = 'dropdown-group-head dropdown-group-' + bucket.key;
    head.setAttribute('data-group-key', bucket.key);
    head.title = '点击全选或取消「' + bucket.label + '」类别';

    var cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.setAttribute('type', 'checkbox');
    cb.className = 'custom-checkbox';
    cb.tabIndex = -1;
    cb.setAttribute('aria-hidden', 'true');
    head.appendChild(cb);

    var dot = document.createElement('span');
    dot.className = 'dropdown-group-dot';
    head.appendChild(dot);

    var lbl = document.createElement('span');
    lbl.className = 'dropdown-group-label';
    lbl.textContent = bucket.label;
    head.appendChild(lbl);

    var cnt = document.createElement('span');
    cnt.className = 'dropdown-group-count';
    head.appendChild(cnt);

    applyGroupHeadState(head, countBucketSelection(cfg, bucket, selected));
    return head;
  }

  function buildGroupFilterPill(key, label, count, active, showDot) {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dropdown-group-pill dropdown-group-' + key + (active ? ' is-active' : '');
    btn.setAttribute('data-group-key', key);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    btn.title = key === 'all' ? '显示全部分类模型' : ('仅在列表中显示 ' + label + ' 分类（不触发查询）');

    if (showDot) {
      var dot = document.createElement('span');
      dot.className = 'dropdown-group-dot';
      btn.appendChild(dot);
    }

    var txt = document.createElement('span');
    txt.textContent = label;
    btn.appendChild(txt);

    var cnt = document.createElement('span');
    cnt.className = 'dropdown-group-pill-count';
    cnt.textContent = String(count);
    btn.appendChild(cnt);
    return btn;
  }

  function renderGroupBar(cfg, barEl, items, buckets, activeGroup) {
    if (!barEl) return;
    if (!buckets || buckets.length < 2) {
      barEl.hidden = true;
      barEl.innerHTML = '';
      return;
    }
    barEl.hidden = false;
    barEl.innerHTML = '';
    var frag = document.createDocumentFragment();
    frag.appendChild(buildGroupFilterPill('all', '全部', items.length, activeGroup === 'all', false));
    for (var i = 0; i < buckets.length; i++) {
      var b = buckets[i];
      frag.appendChild(buildGroupFilterPill(b.key, b.label, b.items.length, activeGroup === b.key, true));
    }
    barEl.appendChild(frag);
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

  function appendGroupedOptionRows(frag, cfg, buckets, selected, sem) {
    for (var bIdx = 0; bIdx < buckets.length; bIdx++) {
      var bucket = buckets[bIdx];
      frag.appendChild(buildGroupHeaderRow(cfg, bucket, selected));
      for (var mIdx = 0; mIdx < bucket.items.length; mIdx++) {
        frag.appendChild(buildMultiSelectOptionRow(cfg, bucket.items[mIdx], selected, sem, true));
      }
    }
  }

  function renderMultiSelectOptions(cfg, listEl, rowSelector, items, selected, barEl) {
    var allBuckets = buildGroupBuckets(cfg, items);
    var activeGroup = resolveActiveGroupFilter(cfg, allBuckets);
    if (cfg.groupFilterStateKey) state[cfg.groupFilterStateKey] = activeGroup;
    if (barEl) renderGroupBar(cfg, barEl, items, allBuckets, activeGroup);
    if (!listEl) return;

    listEl.innerHTML = '';
    var visible = filterVisibleItems(cfg, items, activeGroup);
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
    var visBuckets = allBuckets ? buildGroupBuckets(cfg, visible, true) : null;
    if (visBuckets && visBuckets.length) {
      appendGroupedOptionRows(frag, cfg, visBuckets, selected, sem);
    } else {
      for (var k = 0; k < visible.length; k++) {
        frag.appendChild(buildMultiSelectOptionRow(cfg, visible[k], selected, sem, false));
      }
    }
    listEl.appendChild(frag);

    if (state[cfg.focusStateKey] >= visible.length) state[cfg.focusStateKey] = visible.length - 1;
    if (state[cfg.focusStateKey] >= 0) {
      syncMultiSelectFocus(cfg, listEl, rowSelector, state[cfg.focusStateKey], false, false);
    }
  }

  function syncGroupHeadersUI(cfg, listEl, items, selected) {
    if (!listEl) return;
    var allBuckets = buildGroupBuckets(cfg, items);
    var activeGroup = resolveActiveGroupFilter(cfg, allBuckets);
    var visible = filterVisibleItems(cfg, items, activeGroup);
    var buckets = buildGroupBuckets(cfg, visible, true);
    if (!buckets) return;
    var byKey = Object.create(null);
    for (var bi = 0; bi < buckets.length; bi++) byKey[buckets[bi].key] = buckets[bi];
    var heads = listEl.querySelectorAll('.dropdown-group-head[data-group-key]');
    for (var hi = 0; hi < heads.length; hi++) {
      var b = byKey[heads[hi].getAttribute('data-group-key')];
      if (b) applyGroupHeadState(heads[hi], countBucketSelection(cfg, b, selected));
    }
  }

  function syncGroupControlsUI(cfg, listEl, _barEl, items, selected) {
    if (!cfg.getGroup) return;
    syncGroupHeadersUI(cfg, listEl, items, selected);
  }

  function syncMultiSelectCheckboxesUI(cfg, listEl, rowSelector, selected, items, barEl) {
    if (listEl) {
      var byKey = Object.create(null);
      if (items) {
        for (var j = 0; j < items.length; j++) byKey[String(cfg.getKey(items[j]))] = items[j];
      }
      var rows = listEl.querySelectorAll(rowSelector);
      for (var i = 0; i < rows.length; i++) {
        var rawAttr = rows[i].getAttribute(cfg.attrName);
        var item = rawAttr !== null ? byKey[rawAttr] : null;
        var st = item
          ? getItemSelectionState(cfg, item, selected)
          : (function () {
            var k = cfg.parseKey(rawAttr);
            var ok = k !== null && selected.has(k);
            return { sel: ok ? 1 : 0, total: 1, all: ok, partial: false };
          })();
        applyOptionRowState(rows[i], st);
      }
    }
    if (items) syncGroupControlsUI(cfg, listEl, barEl, items, selected);
  }

  App.MultiSelectView = {
    getItemKeys: getItemKeys,
    getItemSelectionState: getItemSelectionState,
    buildGroupBuckets: buildGroupBuckets,
    findExactSelectedGroup: findExactSelectedGroup,
    applyOptionRowState: applyOptionRowState,
    syncFocus: syncMultiSelectFocus,
    renderOptions: renderMultiSelectOptions,
    syncCheckboxes: syncMultiSelectCheckboxesUI,
    syncGroupControls: syncGroupControlsUI
  };
})(typeof window !== 'undefined' ? window : globalThis);

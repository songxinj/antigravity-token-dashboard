/* Antigravity Token Dashboard - Sync & Auto-Sync Dropdown Controls */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function moveMenuFocus(items, key) {
    if (!items || !items.length) return;
    var idx = items.indexOf(document.activeElement);
    var next = ((key === 'ArrowDown' ? idx + 1 : idx - 1) + items.length) % items.length;
    if (items[next]) items[next].focus();
  }

  function bindSyncMenuDropdown() {
    if (!dom.syncMenuBtn || !dom.syncMenu) return;
    dom.syncMenuBtn.addEventListener('click', function () {
      if (state.isSyncing) return;
      if (state.activePopover === 'syncMenu') {
        App.closeAllPopovers(null);
        return;
      }
      App.openPopover('syncMenu');
      var first = dom.syncMenu.querySelector('.sync-menu-item');
      if (first) first.focus();
    });
    dom.syncMenu.addEventListener('click', function (e) {
      var item = e.target.closest('[data-sync-mode]');
      if (!item) return;
      var mode = item.getAttribute('data-sync-mode');
      App.closeAllPopovers(null);
      dom.syncDataBtn.focus();
      App.performSync(mode);
    });
    dom.syncMenu.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      var items = Array.prototype.slice.call(dom.syncMenu.querySelectorAll('.sync-menu-item'));
      moveMenuFocus(items, e.key);
    });
  }

  function bindAutoSyncMenuDropdown() {
    if (!dom.autoSyncWrap || !dom.autoSyncBtn || !dom.autoSyncMenu) return;
    for (var ai = 0; ai < dom.autoSyncItems.length; ai++) {
      var chk = dom.autoSyncItems[ai].querySelector('.auto-sync-check');
      if (chk) chk.innerHTML = App.CHECK_SVG;
    }
    dom.autoSyncWrap.addEventListener('click', function (e) { e.stopPropagation(); });
    dom.autoSyncBtn.addEventListener('click', function () {
      if (state.activePopover === 'autoSync') {
        App.closeAllPopovers(null);
        return;
      }
      App.openPopover('autoSync');
      var cur = dom.autoSyncMenu.querySelector('.auto-sync-item.is-selected') || dom.autoSyncMenu.querySelector('.auto-sync-item');
      if (cur) cur.focus();
    });
    dom.autoSyncMenu.addEventListener('click', function (e) {
      var item = e.target.closest('.auto-sync-item[data-auto-sec]');
      if (!item) return;
      var sec = parseInt(item.getAttribute('data-auto-sec'), 10);
      App.closeAllPopovers(null);
      dom.autoSyncBtn.focus();
      App.applyAutoSyncChoice(isNaN(sec) ? 0 : sec);
    });
    dom.autoSyncMenu.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      moveMenuFocus(dom.autoSyncItems, e.key);
    });
  }

  function bindSyncControls() {
    if (!dom.syncDataBtn) return;
    dom.syncDataBtn.addEventListener('click', function () { App.performSync('incremental'); });
    if (dom.syncSplitWrap) dom.syncSplitWrap.addEventListener('click', function (e) { e.stopPropagation(); });
    bindSyncMenuDropdown();
    bindAutoSyncMenuDropdown();
    document.addEventListener('visibilitychange', App.handleAutoSyncVisibilityChange);
  }

  App.bindSyncControls = bindSyncControls;
})(typeof window !== 'undefined' ? window : globalThis);

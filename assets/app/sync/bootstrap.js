/* Antigravity Token Dashboard - SQLite Server Initial Bootstrap */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function tryBootstrapInitialData() {
    if (!App.ApiClient || typeof App.loadServerMeta !== 'function') {
      App.showEmptyState();
      return;
    }
    if (dom.generatedAtBadge) dom.generatedAtBadge.textContent = '正在加载数据…';
    App.ApiClient.fetchMeta(15000).then(function (meta) {
      if (state.raw) return;
      if (meta && meta.ok === true && App.loadServerMeta(meta)) return;
      App.showEmptyState();
    }, function () {
      if (!state.raw) App.showEmptyState();
    });
  }

  App.tryBootstrapInitialData = tryBootstrapInitialData;
})(typeof window !== 'undefined' ? window : globalThis);

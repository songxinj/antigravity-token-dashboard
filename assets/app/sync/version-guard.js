/* Antigravity Token Dashboard - SQLite Data Version Drift Guard */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  var versionRefreshPromise = null;
  var lastDriftAttemptVersion = '';

  function resetVersionDriftGuard() {
    lastDriftAttemptVersion = '';
  }

  function clearLoadingAfterDriftError() {
    if (typeof App.resetServerOverviewLoading === 'function') App.resetServerOverviewLoading();
    if (typeof App.setConvTableLoading === 'function') App.setConvTableLoading(false);
    else state.convLoading = false;
    if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
    else state.drawerLoading = false;
  }

  function handleDataVersionDrift(nextVersion) {
    if (!App.ApiClient || typeof App.ApiClient.fetchMeta !== 'function') {
      return Promise.resolve(false);
    }
    var targetVer = String(nextVersion || '');
    if (versionRefreshPromise) return versionRefreshPromise;
    if (targetVer && targetVer === lastDriftAttemptVersion && targetVer !== String(state.dataVersion)) {
      return Promise.resolve(false);
    }
    lastDriftAttemptVersion = targetVer;

    App.ApiClient.abortChannel('overview');
    App.ApiClient.abortChannel('heatmap');
    App.ApiClient.abortChannel('conversations');
    App.ApiClient.abortChannel('drawer');
    if (typeof App.resetServerOverviewLoading === 'function') App.resetServerOverviewLoading();

    var prevVer = String(state.dataVersion || '');
    versionRefreshPromise = App.ApiClient.fetchMeta(App.DATA_TIMEOUT_MS).then(function (meta) {
      versionRefreshPromise = null;
      if (!meta || meta.ok !== true) {
        clearLoadingAfterDriftError();
        return false;
      }
      var versionChanged = String(meta.data_version || '') !== prevVer;
      if (versionChanged) lastDriftAttemptVersion = '';
      var liveSnapshot = typeof App.captureFilterSnapshot === 'function' ? App.captureFilterSnapshot() : null;
      var loaded = Boolean(App.loadServerMeta(meta, liveSnapshot, { keepVersionGuard: !versionChanged }));
      if (!loaded) clearLoadingAfterDriftError();
      return loaded;
    }).catch(function (err) {
      versionRefreshPromise = null;
      clearLoadingAfterDriftError();
      if (App.isAbortError && App.isAbortError(err)) return false;
      if (typeof App.showToast === 'function') {
        App.showToast('检测到数据版本更新，刷新元数据失败：' + ((err && err.message) || '网络错误'), true);
      }
      return false;
    });
    return versionRefreshPromise;
  }

  function checkServerDataVersion(resp) {
    if (!resp || !resp.data_version) return false;
    var nextVer = String(resp.data_version);
    if (!state.dataVersion || nextVer === String(state.dataVersion)) return false;
    handleDataVersionDrift(nextVer);
    return true;
  }

  App.resetVersionDriftGuard = resetVersionDriftGuard;
  App.handleDataVersionDrift = handleDataVersionDrift;
  App.checkServerDataVersion = checkServerDataVersion;
})(typeof window !== 'undefined' ? window : globalThis);

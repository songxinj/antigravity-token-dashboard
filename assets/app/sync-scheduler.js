/* Antigravity Token Dashboard - Sync Health Probe, Auto-Sync Scheduler, Cross-Tab Broadcast & Guide Modal */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var autoSyncMutationSeq = 0;
  var pendingCrossTabVersion = '';

  function getAutoSyncMutationSeq() {
    return autoSyncMutationSeq;
  }

  function fetchWithTimeout(url, options, timeoutMs) {
    var controller = typeof AbortController === 'function' ? new AbortController() : null;
    var opts = options ? Object.assign({}, options) : {};
    if (controller) opts.signal = controller.signal;
    var timedOut = false;
    var timer = controller ? setTimeout(function () {
      timedOut = true;
      try { controller.abort(); } catch (e) {}
    }, timeoutMs) : null;
    return fetch(url, opts).then(function (res) {
      if (timer) clearTimeout(timer);
      return res;
    }).catch(function (err) {
      if (timer) clearTimeout(timer);
      if (timedOut || (err && err.name === 'AbortError')) {
        var tErr = new Error('请求超时（' + Math.round(timeoutMs / 1000) + ' 秒）');
        tErr.isTimeout = true;
        throw tErr;
      }
      var nErr = new Error('无法连接本地同步服务');
      nErr.isNetwork = true;
      throw nErr;
    });
  }

  function probeSyncHealth() {
    if (typeof fetch !== 'function') {
      state.syncAvailable = false;
      return Promise.resolve(false);
    }
    return fetchWithTimeout('/api/health', { method: 'GET', cache: 'no-store' }, 2500)
      .then(function (res) {
        if (!res.ok) return false;
        return res.json().then(function (body) {
          return !!(body && body.ok === true && body.app === 'antigravity-token-dashboard');
        }, function () {
          return false;
        });
      })
      .catch(function () {
        return false;
      })
      .then(function (ok) {
        state.syncAvailable = !!ok;
        return state.syncAvailable;
      });
  }

  function setSyncingUI(syncing, mode, silent) {
    var active = !!syncing;
    state.isSyncing = active;
    if (dom.emptySyncBtn) {
      dom.emptySyncBtn.disabled = active;
      dom.emptySyncBtn.classList.toggle('is-syncing', active);
      dom.emptySyncBtn.setAttribute('aria-busy', active ? 'true' : 'false');
    }
    if (!dom.syncDataBtn || !dom.syncBtnText) return;
    dom.syncDataBtn.disabled = active;
    if (dom.syncMenuBtn) dom.syncMenuBtn.disabled = active;
    dom.syncDataBtn.classList.toggle('is-syncing', active);
    dom.syncDataBtn.setAttribute('aria-busy', active ? 'true' : 'false');
    if (!active) {
      dom.syncBtnText.textContent = '同步数据';
      return;
    }
    if (!silent) dom.syncBtnText.textContent = mode === 'full' ? '重建中…' : '同步中…';
  }

  function openSyncGuideModal() {
    App.closeAllPopovers(null);
    if (!state.syncGuideOpen) {
      var activeEl = document.activeElement;
      state.modalReturnFocusEl = (activeEl && activeEl !== document.body) ? activeEl : dom.syncDataBtn;
    }
    state.syncGuideOpen = true;
    App.syncQuickNavVisibility();
    if (dom.syncGuideBackdrop) dom.syncGuideBackdrop.hidden = false;
    if (dom.syncGuideModal) {
      dom.syncGuideModal.hidden = false;
      requestAnimationFrame(function () {
        if (!state.syncGuideOpen) return;
        var focusTarget = dom.syncGuideCloseBtn || App.getFocusableElements(dom.syncGuideModal)[0] || dom.syncGuideModal;
        if (focusTarget && typeof focusTarget.focus === 'function') focusTarget.focus();
      });
    }
  }

  function closeSyncGuideModal() {
    if (!state.syncGuideOpen) return;
    state.syncGuideOpen = false;
    App.syncQuickNavVisibility();
    if (dom.syncGuideBackdrop) dom.syncGuideBackdrop.hidden = true;
    if (dom.syncGuideModal) dom.syncGuideModal.hidden = true;
    var returnEl = state.modalReturnFocusEl;
    state.modalReturnFocusEl = null;
    App.restoreFocus(returnEl);
  }

  function readSavedAutoSyncSec() {
    try {
      var raw = localStorage.getItem(App.AUTO_SYNC_STORAGE_KEY);
      var parsed = parseInt(raw, 10);
      if (App.AUTO_SYNC_OPTIONS.indexOf(parsed) !== -1) return parsed;
    } catch (e) {}
    return 0;
  }

  function saveAutoSyncSec(sec) {
    try {
      localStorage.setItem(App.AUTO_SYNC_STORAGE_KEY, String(sec));
    } catch (e) {}
  }

  function broadcastSyncCompletion(dataVersion, doneAt) {
    try {
      if (!App.SYNC_BROADCAST_STORAGE_KEY || typeof localStorage === 'undefined') return;
      localStorage.setItem(App.SYNC_BROADCAST_STORAGE_KEY, JSON.stringify({
        at: doneAt || Date.now(),
        ver: dataVersion ? String(dataVersion) : ''
      }));
    } catch (e) {}
  }

  function bindCrossTabSyncListener() {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    window.addEventListener('storage', function (e) {
      if (!e || e.key !== App.SYNC_BROADCAST_STORAGE_KEY || !e.newValue) return;
      var msg = null;
      try { msg = JSON.parse(e.newValue); } catch (err) { return; }
      if (!msg || typeof msg !== 'object') return;
      if (typeof msg.at === 'number' && msg.at > state.lastSyncDoneAt) {
        state.lastSyncDoneAt = msg.at;
        if (state.autoSyncSec > 0 && state.syncAvailable && !document.hidden && !state.isSyncing) {
          scheduleNextAutoSync();
        }
      }
      var nextVer = msg.ver ? String(msg.ver) : '';
      if (nextVer && state.raw && nextVer !== String(state.dataVersion || '') && !state.isSyncing) {
        if (document.hidden) {
          pendingCrossTabVersion = nextVer;
        } else if (typeof App.handleDataVersionDrift === 'function') {
          pendingCrossTabVersion = '';
          App.handleDataVersionDrift(nextVer);
        }
      }
    });
  }

  function stopAutoSyncTimer() {
    if (state.autoSyncTimerId !== null) {
      clearTimeout(state.autoSyncTimerId);
      state.autoSyncTimerId = null;
    }
  }

  function syncAutoSyncUI() {
    var sec = state.autoSyncSec;
    var active = sec > 0;
    if (dom.autoSyncBtn) {
      dom.autoSyncBtn.classList.toggle('is-active', active);
      dom.autoSyncBtn.title = active
        ? ('自动增量同步已开启（' + (App.AUTO_SYNC_FULL_LABELS[sec] || (sec + ' 秒')) + '，后台标签页自动暂停）')
        : '设置定时自动增量同步';
    }
    if (dom.autoSyncLabel) {
      dom.autoSyncLabel.textContent = App.AUTO_SYNC_SHORT_LABELS[sec] || '自动: 关';
    }
    if (dom.autoSyncHint) {
      dom.autoSyncHint.hidden = !active;
    }
    if (dom.autoSyncItems) {
      for (var i = 0; i < dom.autoSyncItems.length; i++) {
        var item = dom.autoSyncItems[i];
        var val = parseInt(item.getAttribute('data-auto-sec'), 10);
        var sel = val === sec;
        item.classList.toggle('is-selected', sel);
        item.setAttribute('aria-checked', sel ? 'true' : 'false');
      }
    }
  }

  function scheduleNextAutoSync(customDelayMs) {
    stopAutoSyncTimer();
    if (!(state.autoSyncSec > 0) || !state.syncAvailable || document.hidden) return;
    var delayMs = typeof customDelayMs === 'number' && customDelayMs >= 0
      ? customDelayMs
      : state.autoSyncSec * 1000;
    state.autoSyncTimerId = setTimeout(function () {
      state.autoSyncTimerId = null;
      if (!(state.autoSyncSec > 0) || !state.syncAvailable || document.hidden) return;
      if (state.isSyncing) return;
      App.performSync({ full: false, silent: true });
    }, delayMs);
  }

  function pauseAutoSyncOnOffline(reasonToast) {
    stopAutoSyncTimer();
    var wasActive = state.autoSyncSec > 0;
    state.autoSyncSec = 0;
    syncAutoSyncUI();
    if (wasActive && reasonToast) App.showToast(reasonToast, true);
  }

  function applyAutoSyncChoice(sec) {
    autoSyncMutationSeq += 1;
    var validSec = App.AUTO_SYNC_OPTIONS.indexOf(sec) !== -1 ? sec : 0;
    if (validSec === 0) {
      var wasOn = state.autoSyncSec > 0;
      stopAutoSyncTimer();
      state.autoSyncSec = 0;
      saveAutoSyncSec(0);
      syncAutoSyncUI();
      if (wasOn) App.showToast('已关闭自动同步');
      return;
    }

    var ensureHealth = state.syncAvailable ? Promise.resolve(true) : probeSyncHealth();
    ensureHealth.then(function (ok) {
      if (!ok) {
        stopAutoSyncTimer();
        state.autoSyncSec = 0;
        syncAutoSyncUI();
        App.showToast('未连接本地同步服务，请通过 refresh.bat / bash refresh.sh 启动后再开启自动同步', true);
        return;
      }
      state.autoSyncSec = validSec;
      saveAutoSyncSec(validSec);
      state.lastSyncDoneAt = Date.now();
      syncAutoSyncUI();
      if (!state.isSyncing) scheduleNextAutoSync();
      App.showToast('已开启自动同步（' + (App.AUTO_SYNC_FULL_LABELS[validSec] || (validSec + ' 秒')) + '）');
    });
  }

  function handleAutoSyncVisibilityChange() {
    if (!document.hidden && pendingCrossTabVersion) {
      var deferredVer = pendingCrossTabVersion;
      pendingCrossTabVersion = '';
      if (state.raw && deferredVer !== String(state.dataVersion || '') && !state.isSyncing &&
          typeof App.handleDataVersionDrift === 'function') {
        App.handleDataVersionDrift(deferredVer);
      }
    }
    if (!(state.autoSyncSec > 0) || !state.syncAvailable) return;
    if (document.hidden) {
      stopAutoSyncTimer();
      return;
    }
    var intervalMs = state.autoSyncSec * 1000;
    var elapsed = state.lastSyncDoneAt > 0 ? (Date.now() - state.lastSyncDoneAt) : intervalMs;
    if (elapsed >= intervalMs) {
      if (!state.isSyncing) {
        App.performSync({ full: false, silent: true });
      }
    } else {
      scheduleNextAutoSync(Math.max(1000, intervalMs - elapsed));
    }
  }

  App.getAutoSyncMutationSeq = getAutoSyncMutationSeq;
  App.fetchWithTimeout = fetchWithTimeout;
  App.probeSyncHealth = probeSyncHealth;
  App.setSyncingUI = setSyncingUI;
  App.openSyncGuideModal = openSyncGuideModal;
  App.closeSyncGuideModal = closeSyncGuideModal;
  App.readSavedAutoSyncSec = readSavedAutoSyncSec;
  App.broadcastSyncCompletion = broadcastSyncCompletion;
  App.bindCrossTabSyncListener = bindCrossTabSyncListener;
  App.stopAutoSyncTimer = stopAutoSyncTimer;
  App.syncAutoSyncUI = syncAutoSyncUI;
  App.scheduleNextAutoSync = scheduleNextAutoSync;
  App.pauseAutoSyncOnOffline = pauseAutoSyncOnOffline;
  App.applyAutoSyncChoice = applyAutoSyncChoice;
  App.handleAutoSyncVisibilityChange = handleAutoSyncVisibilityChange;
})(typeof window !== 'undefined' ? window : globalThis);

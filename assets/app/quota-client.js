/* Antigravity Token Dashboard - Account Quota Client, Polling, Countdown Tick & Sync Linkage */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  // 阶梯式轮询：5×600ms -> 10×1000ms -> 18×1500ms（约 40s 覆盖后端 35s 重试预算，降低完成后等待延迟）
  var POLL_FAST_COUNT = 5;
  var POLL_MID_COUNT = 15;
  var POLL_FAST_MS = 600;
  var POLL_MID_MS = 1000;
  var POLL_SLOW_MS = 1500;
  var MAX_POLL_ATTEMPTS = 33;
  var TICK_INTERVAL_MS = 60000;
  var RESET_EXPIRE_GRACE_MS = 3000;
  var AUTO_EXPIRE_COOLDOWN_MS = 30000;

  var quotaInitialized = false;
  var quotaEventsBound = false;
  var quotaInFlight = false;
  var pollTimer = null;
  var pollAttempts = 0;
  var pollPausedByHidden = false;
  var tickTimer = null;
  var lastExpireKey = '';
  var lastExpireRefreshAt = 0;
  var OPEN_REFRESH_STALE_MS = 60000;

  function quotaSnapshotAgeMs(nowMs) {
    var ts = state.quota ? Number(state.quota.fetched_at) : 0;
    if (!(ts > 0)) return Infinity;
    return nowMs - (ts > 1e12 ? ts : ts * 1000);
  }

  // 弹层开关是纯临时 UI 状态，不做本地/服务端持久化（刷新页面后自然收起）
  function setQuotaPopoverOpen(open) {
    var next = Boolean(open);
    if (Boolean(state.quotaPopoverOpen) === next) return;
    if (next && typeof App.closeAllPopovers === 'function') App.closeAllPopovers('quota');
    state.quotaPopoverOpen = next;
    renderQuotaView(state.quota);
    // 打开时快照较旧则静默校准一次，让详情尽量是实时值
    if (next && state.quota && (state.quota.stale || state.quota.error || quotaSnapshotAgeMs(Date.now()) > OPEN_REFRESH_STALE_MS)) {
      triggerQuotaRefresh({ silent: true, asyncMode: true, force: false });
    }
  }

  function toggleQuotaPopover() { setQuotaPopoverOpen(!state.quotaPopoverOpen); }

  function handleQuotaOutsidePointer(e) {
    if (!state.quotaPopoverOpen || !dom.quotaStrip) return;
    if (typeof dom.quotaStrip.contains === 'function' && dom.quotaStrip.contains(e.target)) return;
    setQuotaPopoverOpen(false);
  }

  function handleQuotaKeydown(e) {
    if (!state.quotaPopoverOpen || !e || e.key !== 'Escape' || e.defaultPrevented) return;
    if (state.pricingModalOpen || state.syncGuideOpen || state.drawer || state.activePopover) return;
    if (typeof e.preventDefault === 'function') e.preventDefault();
    setQuotaPopoverOpen(false);
    if (dom.quotaCollapseBtn && typeof dom.quotaCollapseBtn.focus === 'function') dom.quotaCollapseBtn.focus();
  }

  function isDocHidden() {
    return typeof document !== 'undefined' && Boolean(document.hidden);
  }

  function renderQuotaView(payload, opts) {
    if (typeof App.renderQuotaStrip === 'function') {
      App.renderQuotaStrip(payload !== undefined ? payload : state.quota, opts);
    }
  }

  function stopQuotaPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    pollAttempts = 0;
    pollPausedByHidden = false;
  }

  function stopQuotaTimers() {
    stopQuotaPolling();
    if (tickTimer) {
      clearTimeout(tickTimer);
      tickTimer = null;
    }
  }

  function buildErrorQuotaPayload(err) {
    return {
      ok: false, status: 'error', refreshing: false, stale: false,
      fetched_at: 0, description: '', groups: [],
      error: (err && err.message) ? String(err.message) : '获取账户额度失败'
    };
  }

  function handleQuotaFailure(err) {
    stopQuotaPolling();
    state.quotaLoading = false;
    var failure = buildErrorQuotaPayload(err);
    state.quota = state.quota && state.quota.fetched_at
      ? Object.assign({}, state.quota, { refreshing: false, stale: true, error: failure.error })
      : failure;
    renderQuotaView(state.quota);
  }

  function resolvePollDelayMs(attemptIdx) {
    if (attemptIdx < POLL_FAST_COUNT) return POLL_FAST_MS;
    if (attemptIdx < POLL_MID_COUNT) return POLL_MID_MS;
    return POLL_SLOW_MS;
  }

  function scheduleQuotaPoll() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    if (pollAttempts >= MAX_POLL_ATTEMPTS) {
      handleQuotaFailure(new Error('获取账户额度超时'));
      return;
    }
    if (isDocHidden()) {
      pollPausedByHidden = true;
      return;
    }
    pollPausedByHidden = false;
    var delayMs = resolvePollDelayMs(pollAttempts);
    pollTimer = setTimeout(function () {
      pollTimer = null;
      pollAttempts += 1;
      fetchAndApplyQuota();
    }, delayMs);
  }

  function applyQuotaSnapshot(payload) {
    if (!payload || typeof payload !== 'object') return;
    state.quota = payload;
    var refreshing = Boolean(payload.refreshing);
    state.quotaLoading = refreshing;
    renderQuotaView(state.quota);
    if (refreshing) {
      scheduleQuotaPoll();
      return;
    }
    stopQuotaPolling();
  }

  function fetchAndApplyQuota() {
    if (!App.ApiClient || typeof App.ApiClient.fetchQuota !== 'function') {
      return Promise.resolve(null);
    }
    return App.ApiClient.fetchQuota().then(function (data) {
      if (quotaInFlight) return null;
      applyQuotaSnapshot(data);
      return data;
    }, function (err) {
      if (quotaInFlight || (App.isAbortError && App.isAbortError(err))) return null;
      handleQuotaFailure(err);
      return null;
    });
  }

  function findExpiredResetKey(quota, nowMs) {
    if (!quota || quota.available === false || !Array.isArray(quota.groups)) return '';
    var expiredParts = [];
    for (var gi = 0; gi < quota.groups.length; gi++) {
      var grp = quota.groups[gi];
      if (!grp || !Array.isArray(grp.buckets)) continue;
      for (var bi = 0; bi < grp.buckets.length; bi++) {
        var b = grp.buckets[bi];
        if (!b || !b.reset_time) continue;
        var resetMs = Date.parse(b.reset_time);
        if (isFinite(resetMs) && (nowMs - resetMs) >= RESET_EXPIRE_GRACE_MS) {
          expiredParts.push(String(b.id || b.name || bi) + '@' + String(b.reset_time));
        }
      }
    }
    return expiredParts.join('|');
  }

  function handleQuotaTick() {
    if (!state.quota || isDocHidden()) return;
    renderQuotaView(state.quota, { skipGroupsWhenClosed: true });
    if (state.quotaLoading || quotaInFlight || state.quota.refreshing) return;
    var nowMs = Date.now();
    var expKey = findExpiredResetKey(state.quota, nowMs);
    if (!expKey) {
      lastExpireKey = '';
      return;
    }
    if (expKey === lastExpireKey && (nowMs - lastExpireRefreshAt) < AUTO_EXPIRE_COOLDOWN_MS) {
      return;
    }
    lastExpireKey = expKey;
    lastExpireRefreshAt = nowMs;
    triggerQuotaRefresh({ silent: true, asyncMode: true, force: false });
  }

  function scheduleNextQuotaTick() {
    if (tickTimer) clearTimeout(tickTimer);
    tickTimer = setTimeout(function () {
      tickTimer = null;
      handleQuotaTick();
      scheduleNextQuotaTick();
    }, TICK_INTERVAL_MS);
  }

  function handleQuotaVisibilityChange() {
    if (isDocHidden()) {
      if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = null;
        pollPausedByHidden = true;
      }
      return;
    }
    if (pollPausedByHidden && state.quota && state.quota.refreshing) {
      pollPausedByHidden = false;
      scheduleQuotaPoll();
      return;
    }
    if (state.quota) handleQuotaTick();
  }

  function triggerQuotaRefresh(opts) {
    var o = opts || {};
    var silent = Boolean(o.silent);
    var force = Boolean(o.force);
    var asyncMode = o.asyncMode !== undefined
      ? Boolean(o.asyncMode)
      : (o.async !== undefined ? Boolean(o.async) : true);

    if (o.fromSync && !quotaInitialized && !state.quota) return Promise.resolve(null);
    if (quotaInFlight || (!force && state.quotaLoading)) return Promise.resolve(state.quota);
    if (!App.ApiClient || typeof App.ApiClient.requestQuotaRefresh !== 'function') {
      return Promise.resolve(null);
    }

    stopQuotaPolling();
    quotaInFlight = true;
    state.quotaLoading = true;
    renderQuotaView(state.quota);

    return App.ApiClient.requestQuotaRefresh({ async: asyncMode, force: force }).then(function (data) {
      quotaInFlight = false;
      applyQuotaSnapshot(data);
      return data;
    }, function (err) {
      quotaInFlight = false;
      if (App.isAbortError && App.isAbortError(err)) return null;
      handleQuotaFailure(err);
      if (!silent && typeof App.showToast === 'function') {
        App.showToast('刷新账户额度失败：' + ((err && err.message) || '网络错误'), true);
      }
      return null;
    });
  }

  function bindQuotaControls() {
    if (quotaEventsBound) return;
    quotaEventsBound = true;
    if (dom.quotaCollapseBtn) {
      dom.quotaCollapseBtn.addEventListener('click', toggleQuotaPopover);
    }
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', handleQuotaVisibilityChange);
      document.addEventListener('pointerdown', handleQuotaOutsidePointer, true);
      document.addEventListener('keydown', handleQuotaKeydown);
    }
  }

  function initQuota() {
    quotaInitialized = true;
    bindQuotaControls();
    scheduleNextQuotaTick();
    return fetchAndApplyQuota().then(function (data) {
      // 首屏加载命中陈旧或上次失败缓存时，静默后台预热，用户展开弹层前即可拿到最新值
      if (
        data &&
        data.available !== false &&
        data.status !== 'unavailable' &&
        !data.refreshing &&
        data.fetched_at &&
        (data.stale || data.error || data.status === 'error') &&
        !isDocHidden()
      ) {
        triggerQuotaRefresh({ silent: true, asyncMode: true, force: false });
      }
      return data;
    });
  }

  App.initQuota = initQuota;
  App.triggerQuotaRefresh = triggerQuotaRefresh;
  App.setQuotaPopoverOpen = setQuotaPopoverOpen;
  App.toggleQuotaPopover = toggleQuotaPopover;
  App.handleQuotaTick = handleQuotaTick;
  App.handleQuotaVisibilityChange = handleQuotaVisibilityChange;
  App.stopQuotaTimers = stopQuotaTimers;
})(typeof window !== 'undefined' ? window : globalThis);

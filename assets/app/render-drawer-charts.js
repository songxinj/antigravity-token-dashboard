/* Antigravity Token Dashboard - Drawer Request Charts, Open/Close & Navigation */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var DRAWER_TRANSITION_MS = 240;

  function safeCssEscape(val) {
    if (typeof App.cssEscape === 'function') return App.cssEscape(val);
    var str = String(val === null || val === undefined ? '' : val);
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') return CSS.escape(str);
    return str.replace(/["\\]/g, '\\$&');
  }

  function renderDrawerSpeedBar(C, dom, payload, sem, spdW) {
    var fmtFull = App.fmtFull;
    var validSpeedCount = typeof App.countValidSpeedSamples === 'function'
      ? App.countValidSpeedSamples(payload.speeds)
      : (Number(payload.validCount) || 0);
    var spdInfo = C.bar(dom.drawerSpeedChart, {
      labels: payload.labels, values: payload.speeds, bucketWeights: payload.durs,
      color: sem.speed, format: App.fmtSpeedAxis, tooltipFormat: App.fmtSpeed,
      metricLabel: '输出速度', bucketMode: 'avg', allowZero: true, showZeroSamples: true,
      missingText: '— (无有效样本)',
      emptyText: payload.count ? '无有效速度样本' : '当前筛选范围内无请求记录',
      width: spdW
    });
    var spdCountText = '有效样本 ' + fmtFull(validSpeedCount) + ' / ' + fmtFull(payload.count);
    if (spdInfo && spdInfo.bucketed) spdCountText += ' · 按每 ' + fmtFull(spdInfo.bucketSize) + ' 步加权聚合';
    dom.drawerSpeedCount.textContent = spdCountText;
  }

  function formatDrawerTtftAxis(val) {
    if (typeof App.formatTtftAxis === 'function') return App.formatTtftAxis(val);
    var n = Number(val);
    if (!isFinite(n) || n <= 0) return '0';
    return n < 1 ? Math.round(n * 1000) + 'ms' : (n >= 10 ? Math.round(n) + 's' : Number(n.toFixed(1)) + 's');
  }

  function renderDrawerTtftBar(C, dom, payload, sem, ttftW) {
    if (!dom.drawerTtftChart || !dom.drawerTtftCount) return;
    var fmtFull = App.fmtFull;
    var ttfts = Array.isArray(payload.ttfts) ? payload.ttfts : [];
    var validTtftCount = typeof App.countValidTtftSamples === 'function'
      ? App.countValidTtftSamples(ttfts)
      : (Number(payload.ttftValidCount) || 0);
    var ttftInfo = C.bar(dom.drawerTtftChart, {
      labels: payload.labels, values: ttfts,
      color: sem.accent, format: formatDrawerTtftAxis,
      tooltipFormat: typeof App.formatTtft === 'function' ? App.formatTtft : formatDrawerTtftAxis,
      metricLabel: '首字延迟', bucketMode: 'avg', allowZero: false,
      missingText: '— (无首字计时)',
      emptyText: payload.count ? '暂无首字计时样本' : '当前筛选范围内无请求记录',
      width: ttftW
    });
    var ttftCountText = '有效样本 ' + fmtFull(validTtftCount) + ' / ' + fmtFull(payload.count);
    if (ttftInfo && ttftInfo.bucketed) ttftCountText += ' · 按每 ' + fmtFull(ttftInfo.bucketSize) + ' 步均值聚合';
    dom.drawerTtftCount.textContent = ttftCountText;
  }

  function renderDrawerCharts(payload) {
    if (!window.Charts || typeof window.Charts.bar !== 'function' || !payload) return;
    var dom = App.dom;
    var sem = App.getSemanticColors();
    var C = window.Charts;
    var fmtFull = App.fmtFull;
    var readWidth = App.readWidth;

    // 严格在任何 DOM 写之前批量读取抽屉图表容器宽度，杜绝强制同步回流
    var reqW = readWidth(dom.drawerRequestChart) || undefined;
    var spdW = readWidth(dom.drawerSpeedChart) || undefined;
    var ttftW = dom.drawerTtftChart ? (readWidth(dom.drawerTtftChart) || undefined) : undefined;

    var reqInfo = C.bar(dom.drawerRequestChart, {
      labels: payload.labels, values: payload.values, color: sem.accent, format: C.fmt,
      unit: 'Token', metricLabel: 'Token', bucketMode: 'sum',
      emptyText: '当前筛选范围内无请求记录', width: reqW
    });
    var reqCountText = '共 ' + fmtFull(payload.count) + ' 次请求' + (payload.hasSubs ? '（含子代理）' : '');
    if (reqInfo && reqInfo.bucketed) reqCountText += ' · 按每 ' + fmtFull(reqInfo.bucketSize) + ' 步均值聚合';
    dom.drawerChartCount.textContent = reqCountText;

    renderDrawerSpeedBar(C, dom, payload, sem, spdW);
    renderDrawerTtftBar(C, dom, payload, sem, ttftW);
  }

  function syncTableActiveRow() {
    var state = App.state;
    var dom = App.dom;
    var activeRootId = state.drawer && state.drawer.rootId ? state.drawer.rootId : '';
    var trs = dom.convTableBody.querySelectorAll('tr[data-conv-id]');
    for (var i = 0; i < trs.length; i++) {
      var on = Boolean(activeRootId) && trs[i].getAttribute('data-conv-id') === activeRootId;
      trs[i].classList.toggle('row-active', on);
    }
  }

  function saveDrawerReturnFocus(dom, state, wasClosed) {
    if (!wasClosed) return;
    var activeEl = document.activeElement;
    if (activeEl && activeEl !== document.body && !dom.detailDrawer.contains(activeEl)) {
      state.drawerReturnFocusEl = activeEl;
    }
  }

  function presentDrawerShell(dom, state, wasClosed) {
    if (typeof App.syncQuickNavVisibility === 'function') App.syncQuickNavVisibility();
    if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
    if (dom.drawerBody) dom.drawerBody.scrollTop = 0;

    dom.detailDrawer.removeAttribute('inert');
    dom.detailDrawer.setAttribute('aria-hidden', 'false');
    dom.drawerBackdrop.hidden = false;
    requestAnimationFrame(function () {
      if (!state.drawer) return;
      dom.drawerBackdrop.classList.add('visible');
      dom.detailDrawer.classList.add('open');
      if (wasClosed && dom.drawerCloseBtn) dom.drawerCloseBtn.focus();
    });
    syncTableActiveRow();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
  }

  function openDrawer(convIdx, convId, titleHint) {
    var state = App.state;
    var dom = App.dom;
    if (!state.raw) return;
    var cid = convId ? String(convId) : '';
    if (!cid && state.serverConvPage) {
      for (var si = 0; si < state.serverConvPage.items.length; si++) {
        if (state.serverConvPage.items[si].convIdx === convIdx) {
          cid = state.serverConvPage.items[si].id;
          if (!titleHint) titleHint = state.serverConvPage.items[si].title;
          break;
        }
      }
    }
    if (!cid) return;
    if (typeof App.closeAllPopovers === 'function') App.closeAllPopovers(null);
    var wasClosed = !state.drawer;
    saveDrawerReturnFocus(dom, state, wasClosed);

    state.drawer = {
      convId: cid,
      rootId: cid,
      rollup: true,
      convIdx: typeof convIdx === 'number' ? convIdx : -1,
      rootIdx: typeof convIdx === 'number' ? convIdx : -1,
      titleHint: titleHint || '',
      detail: null,
      loading: true,
      error: ''
    };
    state.drawerLastSubId = '';
    presentDrawerShell(dom, state, wasClosed);
    if (typeof App.refreshServerDrawer === 'function') App.refreshServerDrawer();
  }

  function closeDrawer() {
    var state = App.state;
    var dom = App.dom;
    if (!state.drawer) return;
    var lastRootId = state.drawer.rootId || '';
    if (App.ApiClient) App.ApiClient.abortChannel('drawer');
    if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
    state.drawer = null;
    state.drawerItems = null;
    state.drawerTools = null;
    state.drawerHasSubs = false;
    state.drawerLastSubId = '';
    if (typeof App.syncQuickNavVisibility === 'function') App.syncQuickNavVisibility();

    dom.detailDrawer.classList.remove('open');
    dom.detailDrawer.setAttribute('aria-hidden', 'true');
    dom.detailDrawer.setAttribute('inert', '');
    dom.drawerBackdrop.classList.remove('visible');
    setTimeout(function () {
      if (!state.drawer) dom.drawerBackdrop.hidden = true;
    }, DRAWER_TRANSITION_MS);
    syncTableActiveRow();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();

    var returnEl = state.drawerReturnFocusEl;
    state.drawerReturnFocusEl = null;
    if (typeof App.restoreFocus !== 'function' || !App.restoreFocus(returnEl)) {
      var row = lastRootId
        ? dom.convTableBody.querySelector('tr[data-conv-id="' + safeCssEscape(lastRootId) + '"]')
        : null;
      if (row) row.focus();
    }
  }

  function handleDrawerBackClick() {
    var state = App.state;
    if (!state.drawer) return;
    if (!state.drawer.rollup && !state.drawerLastSubId) state.drawerLastSubId = state.drawer.convId;
    var rootId = state.drawer.rootId ||
      (state.drawer.detail && state.drawer.detail.conv && state.drawer.detail.conv.root_id) ||
      state.drawer.convId;
    if (rootId && typeof App.navigateDrawerToServer === 'function') {
      App.navigateDrawerToServer(String(rootId), true, 'sub');
    }
  }

  function bindDrawer() {
    var state = App.state;
    var dom = App.dom;
    if (dom.detailDrawer && dom.detailDrawer.dataset && dom.detailDrawer.dataset.drawerBound === '1') return;
    if (dom.detailDrawer && dom.detailDrawer.dataset) dom.detailDrawer.dataset.drawerBound = '1';
    if (dom.drawerCloseBtn) dom.drawerCloseBtn.addEventListener('click', closeDrawer);
    if (dom.drawerBackdrop) dom.drawerBackdrop.addEventListener('click', closeDrawer);
    if (dom.drawerCopyIdBtn) {
      dom.drawerCopyIdBtn.addEventListener('click', function () {
        if (typeof App.copyText === 'function') App.copyText(dom.drawerConvId.textContent, dom.drawerCopyIdBtn);
      });
    }
    if (dom.drawerBackBtn) dom.drawerBackBtn.addEventListener('click', handleDrawerBackClick);
    if (dom.drawerSubList) {
      dom.drawerSubList.addEventListener('click', function (e) {
        var row = e.target.closest('[data-sub-id]');
        if (!row) return;
        var subId = row.getAttribute('data-sub-id');
        if (!subId) return;
        state.drawerLastSubId = subId;
        if (typeof App.navigateDrawerToServer === 'function') App.navigateDrawerToServer(subId, false, 'back');
      });
    }
    if (dom.drawerMetaGrid) {
      dom.drawerMetaGrid.addEventListener('click', function (e) {
        var linkSrv = e.target.closest('[data-nav-conv-id]');
        if (!linkSrv) return;
        var navId = linkSrv.getAttribute('data-nav-conv-id');
        var navRollup = linkSrv.getAttribute('data-nav-rollup') === '1';
        if (navId && typeof App.navigateDrawerToServer === 'function') App.navigateDrawerToServer(navId, navRollup, 'back');
      });
    }
  }

  App.renderDrawerCharts = renderDrawerCharts;
  App.syncTableActiveRow = syncTableActiveRow;
  App.openDrawer = openDrawer;
  App.closeDrawer = closeDrawer;
  App.bindDrawer = bindDrawer;
})(typeof window !== 'undefined' ? window : globalThis);

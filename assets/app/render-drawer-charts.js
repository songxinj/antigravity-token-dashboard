/* Antigravity Token Dashboard - Drawer Request Charts, Open/Close & Navigation */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  function safeCssEscape(val) {
    if (typeof App.cssEscape === 'function') return App.cssEscape(val);
    var str = String(val === null || val === undefined ? '' : val);
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') return CSS.escape(str);
    return str.replace(/["\\]/g, '\\$&');
  }

  function renderDrawerCharts(payload) {
    if (!window.Charts || typeof window.Charts.bar !== 'function' || !payload) return;
    var dom = App.dom;
    var sem = App.getSemanticColors();
    var C = window.Charts;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtSpeedAxis = App.fmtSpeedAxis;
    var readWidth = App.readWidth;

    // Read both chart container widths in a single batch BEFORE any DOM writes (zero forced reflow)
    var reqW = readWidth(dom.drawerRequestChart) || undefined;
    var spdW = readWidth(dom.drawerSpeedChart) || undefined;

    var reqInfo = C.bar(dom.drawerRequestChart, {
      labels: payload.labels,
      values: payload.values,
      color: sem.accent,
      format: C.fmt,
      unit: 'Token',
      metricLabel: 'Token',
      bucketMode: 'sum',
      emptyText: '当前筛选范围内无请求记录',
      width: reqW
    });

    var reqCountText = '共 ' + fmtFull(payload.count) + ' 次请求' + (payload.hasSubs ? '（含子代理）' : '');
    if (reqInfo && reqInfo.bucketed) {
      reqCountText += ' · 按每 ' + fmtFull(reqInfo.bucketSize) + ' 步均值聚合';
    }
    dom.drawerChartCount.textContent = reqCountText;

    var validSpeedCount = typeof App.countValidSpeedSamples === 'function'
      ? App.countValidSpeedSamples(payload.speeds)
      : (Number(payload.validCount) || 0);

    var spdInfo = C.bar(dom.drawerSpeedChart, {
      labels: payload.labels,
      values: payload.speeds,
      bucketWeights: payload.durs,
      color: sem.cache,
      format: fmtSpeedAxis,
      tooltipFormat: fmtSpeed,
      metricLabel: '输出速度',
      bucketMode: 'avg',
      allowZero: true,
      showZeroSamples: true,
      missingText: '— (无有效样本)',
      emptyText: payload.count ? '无有效速度样本' : '当前筛选范围内无请求记录',
      width: spdW
    });

    var spdCountText = '有效样本 ' + fmtFull(validSpeedCount) + ' / ' + fmtFull(payload.count);
    if (spdInfo && spdInfo.bucketed) {
      spdCountText += ' · 按每 ' + fmtFull(spdInfo.bucketSize) + ' 步加权聚合';
    }
    dom.drawerSpeedCount.textContent = spdCountText;
  }

  function syncTableActiveRow() {
    var state = App.state;
    var dom = App.dom;
    var isServer = state.dataMode === 'server';
    var activeRoot = state.drawer && typeof state.drawer.rootIdx === 'number' ? state.drawer.rootIdx : -1;
    var activeRootId = state.drawer && state.drawer.rootId ? state.drawer.rootId : '';
    var trs = dom.convTableBody.querySelectorAll('tr[data-conv-idx]');
    for (var i = 0; i < trs.length; i++) {
      var on = isServer
        ? (Boolean(activeRootId) && trs[i].getAttribute('data-conv-id') === activeRootId)
        : (Number(trs[i].getAttribute('data-conv-idx')) === activeRoot);
      trs[i].classList.toggle('row-active', on);
    }
  }

  function openDrawer(convIdx, convId, titleHint) {
    var state = App.state;
    var dom = App.dom;
    if (!state.raw) return;
    if (state.dataMode === 'server') {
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
      var wasClosedSrv = !state.drawer;
      if (wasClosedSrv) {
        var activeElSrv = document.activeElement;
        if (activeElSrv && activeElSrv !== document.body && !dom.detailDrawer.contains(activeElSrv)) {
          state.drawerReturnFocusEl = activeElSrv;
        }
      }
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
      state.drawerLastSubIdx = -1;
      state.drawerLastSubId = '';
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
        if (wasClosedSrv && dom.drawerCloseBtn) dom.drawerCloseBtn.focus();
      });
      syncTableActiveRow();
      if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
      if (typeof App.refreshServerDrawer === 'function') App.refreshServerDrawer();
      return;
    }

    if (!state.raw.conversations[convIdx]) return;
    if (typeof App.closeAllPopovers === 'function') App.closeAllPopovers(null);
    var wasClosed = !state.drawer;
    if (wasClosed) {
      var activeEl = document.activeElement;
      if (activeEl && activeEl !== document.body && !dom.detailDrawer.contains(activeEl)) {
        state.drawerReturnFocusEl = activeEl;
      }
    }
    state.drawer = { viewIdx: convIdx, rootIdx: state.convRoot[convIdx] };
    state.drawerLastSubIdx = -1;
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

  function navigateDrawerTo(convIdx, focusTarget) {
    var state = App.state;
    var dom = App.dom;
    if (!state.drawer || !state.raw || !state.raw.conversations[convIdx]) return;
    state.drawer = { viewIdx: convIdx, rootIdx: state.convRoot[convIdx] };
    if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
    if (dom.drawerBody) dom.drawerBody.scrollTop = 0;
    syncTableActiveRow();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
    var target = null;
    if (focusTarget === 'sub' && state.drawerLastSubIdx >= 0 && dom.drawerSubList) {
      target = dom.drawerSubList.querySelector('.drawer-sub-row[data-sub-idx="' + safeCssEscape(state.drawerLastSubIdx) + '"]');
      if (target && typeof target.scrollIntoView === 'function') target.scrollIntoView({ block: 'nearest' });
    }
    if (!target) target = !dom.drawerBackBtn.hidden ? dom.drawerBackBtn : dom.drawerCloseBtn;
    if (target) target.focus();
  }

  function closeDrawer() {
    var state = App.state;
    var dom = App.dom;
    if (!state.drawer) return;
    var lastRoot = state.drawer.rootIdx;
    var lastRootId = state.drawer.rootId || '';
    if (App.ApiClient) App.ApiClient.abortChannel('drawer');
    if (typeof App.setDrawerLoadingUI === 'function') App.setDrawerLoadingUI(false);
    state.drawer = null;
    state.drawerItems = null;
    state.drawerLastSubIdx = -1;
    state.drawerLastSubId = '';
    if (typeof App.syncQuickNavVisibility === 'function') App.syncQuickNavVisibility();
    dom.detailDrawer.classList.remove('open');
    dom.detailDrawer.setAttribute('aria-hidden', 'true');
    dom.detailDrawer.setAttribute('inert', '');
    dom.drawerBackdrop.classList.remove('visible');
    setTimeout(function () {
      if (!state.drawer) dom.drawerBackdrop.hidden = true;
    }, 240);
    syncTableActiveRow();
    if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();

    var returnEl = state.drawerReturnFocusEl;
    state.drawerReturnFocusEl = null;
    // 原触发行可能已因重新渲染而脱离文档：回退到同一主会话的新行
    if (typeof App.restoreFocus !== 'function' || !App.restoreFocus(returnEl)) {
      var row = lastRootId
        ? dom.convTableBody.querySelector('tr[data-conv-id="' + safeCssEscape(lastRootId) + '"]')
        : dom.convTableBody.querySelector('tr[data-conv-idx="' + safeCssEscape(lastRoot) + '"]');
      if (row) row.focus();
    }
  }

  // 抽屉内导航：下钻子代理 / 返回主会话 / 跳转父会话
  function bindDrawer() {
    var state = App.state;
    var dom = App.dom;
    dom.drawerCloseBtn.addEventListener('click', closeDrawer);
    dom.drawerBackdrop.addEventListener('click', closeDrawer);
    dom.drawerCopyIdBtn.addEventListener('click', function () {
      if (typeof App.copyText === 'function') App.copyText(dom.drawerConvId.textContent, dom.drawerCopyIdBtn);
    });
    dom.drawerBackBtn.addEventListener('click', function () {
      if (!state.drawer) return;
      if (state.dataMode === 'server') {
        if (typeof App.navigateDrawerToServer === 'function') {
          App.navigateDrawerToServer(state.drawer.rootId || state.drawer.convId, true, 'sub');
        }
      } else {
        navigateDrawerTo(state.drawer.rootIdx, 'sub');
      }
    });
    dom.drawerSubList.addEventListener('click', function (e) {
      var row = e.target.closest('[data-sub-idx], [data-sub-id]');
      if (!row) return;
      if (state.dataMode === 'server') {
        var subId = row.getAttribute('data-sub-id');
        if (!subId) return;
        state.drawerLastSubId = subId;
        if (typeof App.navigateDrawerToServer === 'function') {
          App.navigateDrawerToServer(subId, false, 'back');
        }
      } else {
        var idx = Number(row.getAttribute('data-sub-idx'));
        state.drawerLastSubIdx = idx;
        navigateDrawerTo(idx, 'back');
      }
    });
    dom.drawerMetaGrid.addEventListener('click', function (e) {
      var linkSrv = e.target.closest('[data-nav-conv-id]');
      if (linkSrv && state.dataMode === 'server') {
        var navId = linkSrv.getAttribute('data-nav-conv-id');
        var navRollup = linkSrv.getAttribute('data-nav-rollup') === '1';
        if (navId && typeof App.navigateDrawerToServer === 'function') {
          App.navigateDrawerToServer(navId, navRollup, 'back');
        }
        return;
      }
      var link = e.target.closest('[data-nav-conv]');
      if (!link) return;
      navigateDrawerTo(Number(link.getAttribute('data-nav-conv')), 'back');
    });
  }

  App.renderDrawerCharts = renderDrawerCharts;
  App.syncTableActiveRow = syncTableActiveRow;
  App.openDrawer = openDrawer;
  App.navigateDrawerTo = navigateDrawerTo;
  App.closeDrawer = closeDrawer;
  App.bindDrawer = bindDrawer;
})(typeof window !== 'undefined' ? window : globalThis);

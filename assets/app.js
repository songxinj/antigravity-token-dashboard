/* Antigravity Token Dashboard - Bootstrap & Event Wiring Entrypoint */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function bindInfoPopoverButton(wrapEl, btnEl, popoverName) {
    if (!wrapEl || !btnEl) return;
    wrapEl.addEventListener('click', function (e) {
      e.stopPropagation();
    });
    btnEl.addEventListener('click', function () {
      if (state.activePopover === popoverName) {
        App.closeAllPopovers(null);
      } else {
        App.openPopover(popoverName);
      }
    });
  }

  function bindSyncAndGuideEvents() {
    App.bindSyncControls();
    if (typeof App.bindCrossTabSyncListener === 'function') App.bindCrossTabSyncListener();
    if (dom.syncGuideBackdrop) dom.syncGuideBackdrop.addEventListener('click', function () { App.closeSyncGuideModal(); });
    if (dom.syncGuideCloseBtn) dom.syncGuideCloseBtn.addEventListener('click', function () { App.closeSyncGuideModal(); });
    if (dom.syncGuideCancelBtn) dom.syncGuideCancelBtn.addEventListener('click', function () { App.closeSyncGuideModal(); });
    if (dom.emptySyncBtn) {
      dom.emptySyncBtn.addEventListener('click', function () { App.performSync('incremental'); });
    }
  }

  function bindFilterEvents() {
    // 时间预设：阻止冒泡到 document，否则“自定义”刚打开的日历会被同一次点击立即关闭
    dom.datePresetGroup.addEventListener('click', function (e) {
      var btn = e.target.closest('.seg-btn');
      if (!btn || !state.raw) return;
      e.stopPropagation();
      var preset = btn.getAttribute('data-preset');
      if (!preset) return;
      App.applyDatePreset(preset);
      if (preset === 'custom') {
        dom.startDate.focus();
        if (state.activePopover !== 'startCal') App.openPopover('startCal');
      }
    });

    App.bindDateField('start');
    App.bindDateField('end');
    App.bindModelDropdown();
    App.bindWorkspaceDropdown();

    document.addEventListener('click', function () {
      if (state.activePopover) App.closeAllPopovers(null);
    });

    dom.resetFiltersBtn.addEventListener('click', function () {
      if (!state.raw) return;
      App.resetFiltersToDefault(true);
    });
  }

  function bindChartModeEvents() {
    if (dom.toolsMetricSwitch) {
      dom.toolsMetricSwitch.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-tools-metric]');
        if (btn && typeof App.setToolsMetric === 'function') App.setToolsMetric(btn.getAttribute('data-tools-metric'));
      });
    }
    if (typeof App.bindToolsInteractions === 'function') App.bindToolsInteractions();

    // 抽屉内工具度量切换仅局部刷新工具列表与切换按钮，避免重算整棵会话树和重绘全部 SVG 图表
    if (dom.drawerToolMetricGroup) {
      dom.drawerToolMetricGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-drawer-tool-metric]');
        if (!btn || !state.drawer) return;
        var mode = btn.getAttribute('data-drawer-tool-metric');
        if ((mode !== 'calls' && mode !== 'tokens' && mode !== 'dur') || state.drawerToolMetric === mode) return;
        state.drawerToolMetric = mode;
        if (typeof App.rerenderDrawerToolsOnly === 'function') App.rerenderDrawerToolsOnly();
        else if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
      });
    }
    if (dom.trendModeGroup) {
      dom.trendModeGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-trend-mode]');
        if (!btn || !state.agg) return;
        var mode = btn.getAttribute('data-trend-mode');
        if ((mode !== 'split' && mode !== 'cumulative') || state.trendMode === mode) return;
        state.trendMode = mode;
        App.renderTrendChart(state.agg);
        if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
      });
    }
    if (dom.heatmapScopeGroup) {
      dom.heatmapScopeGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-heatmap-scope]');
        if (btn && typeof App.setHeatmapScope === 'function') App.setHeatmapScope(btn.getAttribute('data-heatmap-scope'));
      });
    }
    if (dom.heatmapMetricGroup) {
      dom.heatmapMetricGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-heatmap-metric]');
        if (btn && typeof App.setHeatmapMetric === 'function') App.setHeatmapMetric(btn.getAttribute('data-heatmap-metric'));
      });
    }
    if (typeof App.bindHeatmapBandHover === 'function') App.bindHeatmapBandHover();
  }

  function bindWorkspaceCardEvents() {
    if (dom.wsToggleAllBtn) {
      dom.wsToggleAllBtn.addEventListener('click', function () {
        if (!state.agg) return;
        state.wsExpanded = !state.wsExpanded;
        App.renderWorkspaceCard(state.agg);
      });
    }
    if (!dom.chartWorkspaces) return;

    var activeWsTile = null;
    dom.chartWorkspaces.addEventListener('click', function (e) {
      var tile = e.target.closest('.ws-tile[data-ws-key]');
      if (!tile) return;
      if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
      activeWsTile = null;
      App.toggleSoloWorkspace(tile.getAttribute('data-ws-key'));
    });
    dom.chartWorkspaces.addEventListener('pointerover', function (e) {
      var tile = e.target.closest('.ws-tile[data-ws-idx]');
      if (!tile || tile === activeWsTile) return;
      activeWsTile = tile;
      var idx = Number(tile.getAttribute('data-ws-idx'));
      var item = state.wsVisibleItems[idx];
      if (!item || !window.Charts || !window.Charts.tooltip) return;
      var accent = App.getSemanticColors().accent;
      window.Charts.tooltip.show(e, tile, function (tip, tokens, h) {
        var subLine = item.sub + (item.path && item.path !== item.name ? (' · ' + item.path) : '');
        h.title(tip, '#' + (idx + 1) + ' ' + item.name, subLine, tokens.muted);
        h.row(tip, 'Token 用量', h.formatCount(item.value, 'Token'), accent);
        h.row(tip, '占比', item.share);
      }, function () {
        activeWsTile = null;
      });
    });
    dom.chartWorkspaces.addEventListener('pointermove', function (e) {
      if (activeWsTile && window.Charts && window.Charts.tooltip) {
        window.Charts.tooltip.move(e.clientX, e.clientY);
      }
    });
    dom.chartWorkspaces.addEventListener('pointerout', function (e) {
      if (!activeWsTile) return;
      var next = e.relatedTarget;
      if (next && activeWsTile.contains(next)) return;
      activeWsTile = null;
      if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
    });
  }

  function focusPopoverTrigger(prev) {
    var focusMap = {
      model: dom.modelFilterBtn,
      workspace: dom.workspaceFilterBtn,
      speedInfo: dom.speedInfoBtn,
      toolsInfo: dom.toolsInfoBtn,
      syncMenu: dom.syncMenuBtn,
      autoSync: dom.autoSyncBtn,
      startCal: dom.startDate,
      endCal: dom.endDate
    };
    var target = focusMap[prev];
    if (target && typeof target.focus === 'function') target.focus();
  }

  function handleOverlayKeydown(e) {
    if (e.key === 'Tab') {
      if (state.pricingModalOpen && dom.pricingModal) App.trapTabKey(dom.pricingModal, e);
      else if (state.syncGuideOpen && dom.syncGuideModal) App.trapTabKey(dom.syncGuideModal, e);
      else if (state.drawer && dom.detailDrawer) App.trapTabKey(dom.detailDrawer, e);
      return;
    }
    if (e.key !== 'Escape') return;
    if (state.pricingModalOpen) {
      App.closePricingModal();
    } else if (state.syncGuideOpen) {
      App.closeSyncGuideModal();
    } else if (state.activePopover) {
      var prev = state.activePopover;
      App.closeAllPopovers(null);
      focusPopoverTrigger(prev);
    } else if (state.drawer) {
      App.closeDrawer();
    }
  }

  function bindViewportResize() {
    var lastViewportWidth = window.innerWidth;
    var resizeTimer = null;
    var resizeIndicatorRafId = 0;
    window.addEventListener('resize', function () {
      if (window.innerWidth === lastViewportWidth) return;
      lastViewportWidth = window.innerWidth;
      if (!resizeIndicatorRafId) {
        resizeIndicatorRafId = requestAnimationFrame(function () {
          resizeIndicatorRafId = 0;
          App.updateQuickNavIndicator(true);
        });
      }
      if (resizeTimer) clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        resizeTimer = null;
        App.redrawChartsOnly();
        App.updateQuickNavIndicator(true);
      }, 200);
    });
  }

  function bindEvents() {
    dom.themeToggleBtn.addEventListener('click', function () {
      App.applyTheme(App.getTheme() === 'dark' ? 'light' : 'dark', true);
    });
    bindSyncAndGuideEvents();
    bindInfoPopoverButton(dom.speedInfoWrap, dom.speedInfoBtn, 'speedInfo');
    bindInfoPopoverButton(dom.toolsInfoWrap, dom.toolsInfoBtn, 'toolsInfo');
    bindFilterEvents();
    bindChartModeEvents();
    bindWorkspaceCardEvents();
    App.bindTable();
    App.bindDrawer();
    App.bindPricingControls();
    App.bindQuickNav();
    if (typeof App.bindGlobalShortcuts === 'function') App.bindGlobalShortcuts();
    document.addEventListener('keydown', handleOverlayKeydown);
    bindViewportResize();
  }

  function init() {
    App.cacheDom();
    if (typeof App.readSavedPageSize === 'function') {
      state.pageSize = App.readSavedPageSize();
      if (dom.pageSizeSelect) dom.pageSizeSelect.value = String(state.pageSize);
    }
    App.loadPricingConfig();
    var bootPricingSeq = typeof App.getPricingMutationSeq === 'function'
      ? App.getPricingMutationSeq()
      : 0;
    App.syncCurrencyToggleUI();
    App.syncTableTabUI();
    App.applyTheme(App.getTheme(), false);
    bindEvents();

    var savedAutoSec = App.readSavedAutoSyncSec();
    state.autoSyncSec = savedAutoSec;
    state.lastSyncDoneAt = Date.now();
    App.syncAutoSyncUI();

    App.probeSyncHealth().then(function (ok) {
      if (ok && savedAutoSec > 0) {
        state.autoSyncSec = savedAutoSec;
        App.syncAutoSyncUI();
        App.scheduleNextAutoSync();
      } else if (!ok && state.autoSyncSec > 0) {
        state.autoSyncSec = 0;
        App.syncAutoSyncUI();
      }
      var afterSettings = (ok && typeof App.hydrateSettingsFromServer === 'function')
        ? App.hydrateSettingsFromServer({ sinceSeq: bootPricingSeq })
        : Promise.resolve(false);
      afterSettings.then(function () {
        if (state.pricing && state.pricing.autoSync && typeof App.maybeInitLivePricing === 'function') {
          App.maybeInitLivePricing();
        }
      });
    });

    App.tryBootstrapInitialData();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})(typeof window !== 'undefined' ? window : globalThis);

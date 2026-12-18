/* Antigravity Token Dashboard - Bootstrap & Event Wiring Entrypoint */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function bindEvents() {
    dom.themeToggleBtn.addEventListener('click', function () {
      App.applyTheme(App.getTheme() === 'dark' ? 'light' : 'dark', true);
    });

    App.bindSyncControls();
    if (dom.syncGuideBackdrop) dom.syncGuideBackdrop.addEventListener('click', function () { App.closeSyncGuideModal(); });
    if (dom.syncGuideCloseBtn) dom.syncGuideCloseBtn.addEventListener('click', function () { App.closeSyncGuideModal(); });
    if (dom.syncGuideCancelBtn) dom.syncGuideCancelBtn.addEventListener('click', function () { App.closeSyncGuideModal(); });
    if (dom.syncGuideImportBtn) {
      dom.syncGuideImportBtn.addEventListener('click', function () {
        App.closeSyncGuideModal();
        dom.jsonFileInput.value = '';
        dom.jsonFileInput.click();
      });
    }

    if (dom.speedInfoWrap && dom.speedInfoBtn) {
      dom.speedInfoWrap.addEventListener('click', function (e) {
        e.stopPropagation();
      });
      dom.speedInfoBtn.addEventListener('click', function () {
        if (state.activePopover === 'speedInfo') {
          App.closeAllPopovers(null);
        } else {
          App.openPopover('speedInfo');
        }
      });
    }

    if (dom.toolsInfoWrap && dom.toolsInfoBtn) {
      dom.toolsInfoWrap.addEventListener('click', function (e) {
        e.stopPropagation();
      });
      dom.toolsInfoBtn.addEventListener('click', function () {
        if (state.activePopover === 'toolsInfo') {
          App.closeAllPopovers(null);
        } else {
          App.openPopover('toolsInfo');
        }
      });
    }

    if (dom.toolsMetricSwitch) {
      dom.toolsMetricSwitch.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-tools-metric]');
        if (!btn) return;
        if (typeof App.setToolsMetric === 'function') App.setToolsMetric(btn.getAttribute('data-tools-metric'));
      });
    }

    if (typeof App.bindToolsInteractions === 'function') {
      App.bindToolsInteractions();
    }

    if (dom.drawerToolMetricGroup) {
      dom.drawerToolMetricGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-drawer-tool-metric]');
        if (!btn || !state.drawer) return;
        var mode = btn.getAttribute('data-drawer-tool-metric');
        if (mode !== 'calls' && mode !== 'tokens' && mode !== 'dur') return;
        if (state.drawerToolMetric === mode) return;
        state.drawerToolMetric = mode;
        if (typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
      });
    }

    dom.importJsonBtn.addEventListener('click', function () {
      dom.jsonFileInput.value = '';
      dom.jsonFileInput.click();
    });
    dom.jsonFileInput.addEventListener('change', function (e) {
      if (e.target.files && e.target.files[0]) App.handleJsonFile(e.target.files[0]);
    });
    dom.emptyJsonFileInput.addEventListener('change', function (e) {
      if (e.target.files && e.target.files[0]) App.handleJsonFile(e.target.files[0]);
      e.target.value = '';
    });
    App.bindDropZone();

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

    // 点击外部关闭任意展开弹层
    document.addEventListener('click', function () {
      if (state.activePopover) App.closeAllPopovers(null);
    });

    dom.resetFiltersBtn.addEventListener('click', function () {
      if (!state.raw) return;
      App.resetFiltersToDefault(true);
    });

    if (dom.trendModeGroup) {
      dom.trendModeGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-trend-mode]');
        if (!btn || !state.agg) return;
        var mode = btn.getAttribute('data-trend-mode');
        if (mode !== 'split' && mode !== 'cumulative') return;
        if (state.trendMode === mode) return;
        state.trendMode = mode;
        App.renderTrendChart(state.agg);
        if (typeof App.scheduleUrlStateSync === 'function') App.scheduleUrlStateSync();
      });
    }

    if (dom.heatmapScopeGroup) {
      dom.heatmapScopeGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-heatmap-scope]');
        if (!btn) return;
        if (typeof App.setHeatmapScope === 'function') {
          App.setHeatmapScope(btn.getAttribute('data-heatmap-scope'));
        }
      });
    }

    if (dom.heatmapMetricGroup) {
      dom.heatmapMetricGroup.addEventListener('click', function (e) {
        var btn = e.target.closest('.seg-btn[data-heatmap-metric]');
        if (!btn) return;
        if (typeof App.setHeatmapMetric === 'function') {
          App.setHeatmapMetric(btn.getAttribute('data-heatmap-metric'));
        }
      });
    }

    if (dom.heatmapInsights && dom.chartHeatmap) {
      var activeHeatBand = null;
      dom.heatmapInsights.addEventListener('pointerover', function (e) {
        var band = e.target.closest('.heat-band[data-band-idx]');
        if (!band || band === activeHeatBand) return;
        activeHeatBand = band;
        var svg = dom.chartHeatmap.querySelector('svg');
        if (svg) svg.setAttribute('data-active-band', band.getAttribute('data-band-idx'));
      });
      dom.heatmapInsights.addEventListener('pointerout', function (e) {
        if (!activeHeatBand) return;
        var next = e.relatedTarget;
        if (next && activeHeatBand.contains(next)) return;
        var nextBand = next && typeof next.closest === 'function' ? next.closest('.heat-band[data-band-idx]') : null;
        if (nextBand && dom.heatmapInsights.contains(nextBand)) {
          activeHeatBand = nextBand;
          var svgNext = dom.chartHeatmap.querySelector('svg');
          if (svgNext) svgNext.setAttribute('data-active-band', nextBand.getAttribute('data-band-idx'));
          return;
        }
        activeHeatBand = null;
        var svg = dom.chartHeatmap.querySelector('svg');
        if (svg) svg.removeAttribute('data-active-band');
      });
    }

    if (dom.wsToggleAllBtn) {
      dom.wsToggleAllBtn.addEventListener('click', function () {
        if (!state.agg) return;
        state.wsExpanded = !state.wsExpanded;
        App.renderWorkspaceCard(state.agg);
      });
    }

    // 工作区卡片交互：点击筛选 + 悬浮共享图表提示框
    if (dom.chartWorkspaces) {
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
        if (!activeWsTile || !window.Charts || !window.Charts.tooltip) return;
        window.Charts.tooltip.move(e.clientX, e.clientY);
      });
      dom.chartWorkspaces.addEventListener('pointerout', function (e) {
        if (!activeWsTile) return;
        var next = e.relatedTarget;
        if (next && activeWsTile.contains(next)) return;
        activeWsTile = null;
        if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
      });
    }

    App.bindTable();
    App.bindDrawer();
    App.bindPricingControls();
    App.bindQuickNav();
    if (typeof App.bindGlobalShortcuts === 'function') App.bindGlobalShortcuts();

    // Esc 与模态框 / 抽屉 Tab 焦点陷阱统一处理
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Tab') {
        if (state.pricingModalOpen && dom.pricingModal) {
          App.trapTabKey(dom.pricingModal, e);
          return;
        }
        if (state.syncGuideOpen && dom.syncGuideModal) {
          App.trapTabKey(dom.syncGuideModal, e);
          return;
        }
        if (state.drawer && dom.detailDrawer) {
          App.trapTabKey(dom.detailDrawer, e);
          return;
        }
      }
      if (e.key === 'Escape') {
        if (state.pricingModalOpen) {
          App.closePricingModal();
        } else if (state.syncGuideOpen) {
          App.closeSyncGuideModal();
        } else if (state.activePopover) {
          var prev = state.activePopover;
          App.closeAllPopovers(null);
          if (prev === 'model') dom.modelFilterBtn.focus();
          else if (prev === 'workspace') dom.workspaceFilterBtn.focus();
          else if (prev === 'speedInfo') dom.speedInfoBtn.focus();
          else if (prev === 'toolsInfo') dom.toolsInfoBtn.focus();
          else if (prev === 'syncMenu') dom.syncMenuBtn.focus();
          else if (prev === 'autoSync') dom.autoSyncBtn.focus();
          else if (prev === 'startCal') dom.startDate.focus();
          else if (prev === 'endCal') dom.endDate.focus();
        } else if (state.drawer) {
          App.closeDrawer();
        }
      }
    });

    // 视口宽度变化：rAF 节流校正底部导览条指示器 + 防抖重绘图形（复用聚合缓存）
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

  function init() {
    App.cacheDom();
    if (typeof App.readSavedPageSize === 'function') {
      state.pageSize = App.readSavedPageSize();
      if (dom.pageSizeSelect) dom.pageSizeSelect.value = String(state.pageSize);
    }
    App.loadPricingConfig();
    App.syncCurrencyToggleUI();
    App.syncTableTabUI();
    App.applyTheme(App.getTheme(), false);
    bindEvents();

    var savedAutoSec = App.readSavedAutoSyncSec();
    state.autoSyncSec = App.isHttpPage() ? savedAutoSec : 0;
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
        ? App.hydrateSettingsFromServer()
        : Promise.resolve(false);
      afterSettings.then(function () {
        // 默认不偷偷联网；仅当用户显式开启“启动时自动同步最新价格”时才执行静默同步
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

/* Antigravity Token Dashboard - Theme, Toast, Focus Trap & Chart Measurement Utilities */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function showToast(msg, isError) {
    if (!dom.toastBox) return;
    var el = document.createElement('div');
    el.className = 'toast' + (isError ? ' toast-error' : '');
    el.setAttribute('role', isError ? 'alert' : 'status');
    el.textContent = msg;
    dom.toastBox.appendChild(el);
    setTimeout(function () {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, isError ? 4800 : 3600);
  }

  function getTheme() {
    return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
  }

  function getActivePalette() {
    var isLight = getTheme() === 'light';
    if (window.Charts && typeof window.Charts.getPalette === 'function') {
      var p = window.Charts.getPalette(isLight);
      if (Array.isArray(p) && p.length) return p;
    }
    return [isLight ? '#6c5ce7' : '#a58bf9'];
  }

  function getSemanticColors() {
    if (getTheme() === 'light') {
      return {
        accent: '#7c3aed',
        input: '#38bdf8',
        cache: '#a78bfa',
        output: '#f43f5e',
        requests: '#10b981',
        convs: '#f59e0b',
        rate: '#14b8a6',
        avg: '#71717a',
        speed: '#f97316',
        speedA: '#7c3aed',
        speedB: '#f43f5e',
        other: '#71717a'
      };
    }
    return {
      accent: '#a58bf9',
      input: '#51b7fe',
      cache: '#a58bf9',
      output: '#f4727e',
      requests: '#35d298',
      convs: '#f2ba50',
      rate: '#2dd3c0',
      avg: '#8f96a6',
      speed: '#fb923c',
      speedA: '#a58bf9',
      speedB: '#f4727e',
      other: '#8f96a6'
    };
  }

  function rebuildModelColorMap() {
    var modelsLen = state.raw && Array.isArray(state.raw.models) ? state.raw.models.length : state.sortedModels.length;
    var palette = getActivePalette();
    state.modelColorMap = new Array(modelsLen);
    for (var sm = 0; sm < state.sortedModels.length; sm++) {
      state.modelColorMap[state.sortedModels[sm].idx] = palette[sm % palette.length];
    }
  }

  function updateThemeButtonUI(theme) {
    if (!dom.themeToggleBtn) return;
    var nextLabel = theme === 'dark' ? '切换到亮色模式' : '切换到深色模式';
    if (dom.themeLabel) dom.themeLabel.textContent = nextLabel;
    dom.themeToggleBtn.setAttribute('aria-label', nextLabel);
    dom.themeToggleBtn.title = nextLabel;
    if (dom.themeIcon) {
      dom.themeIcon.innerHTML = theme === 'dark'
        ? '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
            '<circle cx="10" cy="10" r="3.6" />' +
            '<path d="M10 2.5v1.8M10 15.7v1.8M2.5 10h1.8M15.7 10h1.8M4.7 4.7l1.3 1.3M14 14l1.3 1.3M15.3 4.7L14 6M6 14l-1.3 1.3" />' +
          '</svg>'
        : '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M16.5 11.8A6.8 6.8 0 0 1 8.2 3.5a6.8 6.8 0 1 0 8.3 8.3z" />' +
          '</svg>';
    }
  }

  function applyTheme(theme, redraw) {
    var next = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try {
      localStorage.setItem(App.THEME_STORAGE_KEY, next);
    } catch (e) {}
    updateThemeButtonUI(next);
    if (window.Charts && typeof window.Charts.invalidateThemeCache === 'function') {
      window.Charts.invalidateThemeCache();
    }
    if (state.raw) {
      rebuildModelColorMap();
    }
    if (redraw && state.agg) {
      if (typeof App.renderModelOptions === 'function') App.renderModelOptions();
      requestAnimationFrame(function () {
        // 抽屉打开时 renderDrawerContent 会重绘抽屉图表，此处跳过避免同一帧内重绘抽屉图表 2 次
        redrawChartsOnly({ skipDrawer: Boolean(state.drawer) });
        if (typeof App.renderTableUI === 'function') App.renderTableUI();
        if (typeof App.renderModelTableUI === 'function') App.renderModelTableUI();
        if (typeof App.renderToolTableUI === 'function') App.renderToolTableUI();
        if (state.drawer && typeof App.renderDrawerContent === 'function') App.renderDrawerContent();
        if (state.pricingModalOpen && typeof App.renderPricingModalTable === 'function') App.renderPricingModalTable();
      });
    }
  }

  // 主题 / 尺寸变化时只重绘图形（复用 agg.derived 缓存，不重新聚合或排序）
  function redrawChartsOnly(opts) {
    if (!state.agg) return;
    var skipDrawer = Boolean(opts && opts.skipDrawer);
    var widths = measureDashboardChartWidths();
    if (typeof App.renderSparklines === 'function') App.renderSparklines(state.agg, widths);
    if (typeof App.renderSpeedCharts === 'function') App.renderSpeedCharts(state.agg, widths);
    if (typeof App.renderCharts === 'function') App.renderCharts(state.agg, widths);
    if (typeof App.renderToolsSection === 'function') App.renderToolsSection(state.agg);
    if (!skipDrawer && state.drawer && state.drawerItems && typeof App.renderDrawerCharts === 'function') {
      App.renderDrawerCharts(state.drawerItems);
    }
  }

  function clearDebounceTimers() {
    if (state.modelSearchDebounceTimer) {
      clearTimeout(state.modelSearchDebounceTimer);
      state.modelSearchDebounceTimer = null;
    }
    if (state.wsSearchDebounceTimer) {
      clearTimeout(state.wsSearchDebounceTimer);
      state.wsSearchDebounceTimer = null;
    }
    if (state.searchDebounceTimer) {
      clearTimeout(state.searchDebounceTimer);
      state.searchDebounceTimer = null;
    }
  }

  function getFocusableElements(container) {
    if (!container) return [];
    var sel = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
    var nodes = Array.prototype.slice.call(container.querySelectorAll(sel));
    return nodes.filter(function (el) {
      return !el.hidden && el.offsetParent !== null;
    });
  }

  function trapTabKey(container, e) {
    if (e.key !== 'Tab' || !container) return;
    var focusables = getFocusableElements(container);
    if (focusables.length === 0) {
      e.preventDefault();
      if (typeof container.focus === 'function') container.focus();
      return;
    }
    var first = focusables[0];
    var last = focusables[focusables.length - 1];
    var active = document.activeElement;
    if (e.shiftKey) {
      if (active === first || !container.contains(active)) {
        e.preventDefault();
        last.focus();
      }
    } else if (active === last || !container.contains(active)) {
      e.preventDefault();
      first.focus();
    }
  }

  function restoreFocus(el) {
    if (el && el.isConnected && typeof el.focus === 'function') {
      try {
        el.focus();
        return true;
      } catch (e) {}
    }
    return false;
  }

  function readWidth(el) {
    return el && el.clientWidth > 0 ? el.clientWidth : 0;
  }

  function measureDashboardChartWidths() {
    return {
      sparkTotal: readWidth(dom.sparkTotal),
      sparkInput: readWidth(dom.sparkInput),
      sparkCache: readWidth(dom.sparkCache),
      sparkOutput: readWidth(dom.sparkOutput),
      sparkRequests: readWidth(dom.sparkRequests),
      sparkConversations: readWidth(dom.sparkConversations),
      sparkCacheRate: readWidth(dom.sparkCacheRate),
      sparkAvg: readWidth(dom.sparkAvg),
      sparkSpeed: readWidth(dom.sparkSpeed),
      chartSpeedTrend: readWidth(dom.chartSpeedTrend),
      chartSpeedHist: readWidth(dom.chartSpeedHist),
      chartSpeedModels: readWidth(dom.chartSpeedModels),
      chartSpeedModels2: readWidth(dom.chartSpeedModels2),
      chartTrend: readWidth(dom.chartTrend),
      chartModels: readWidth(dom.chartModels),
      chartHeatmap: readWidth(dom.chartHeatmap),
      chartWorkspaces: readWidth(dom.chartWorkspaces)
    };
  }

  App.showToast = showToast;
  App.getTheme = getTheme;
  App.getActivePalette = getActivePalette;
  App.getSemanticColors = getSemanticColors;
  App.rebuildModelColorMap = rebuildModelColorMap;
  App.updateThemeButtonUI = updateThemeButtonUI;
  App.applyTheme = applyTheme;
  App.redrawChartsOnly = redrawChartsOnly;
  App.clearDebounceTimers = clearDebounceTimers;
  App.getFocusableElements = getFocusableElements;
  App.trapTabKey = trapTabKey;
  App.restoreFocus = restoreFocus;
  App.readWidth = readWidth;
  App.measureDashboardChartWidths = measureDashboardChartWidths;
})(typeof window !== 'undefined' ? window : globalThis);

/* Antigravity Token Dashboard - Shared Constants, Reactive State & DOM Cache */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var THEME_STORAGE_KEY = 'agy_token_dashboard_theme';
  var AUTO_SYNC_STORAGE_KEY = 'agy_token_dashboard_auto_sync_sec';
  var SYNC_BROADCAST_STORAGE_KEY = 'agy_token_dashboard_sync_broadcast';
  var PRICING_STORAGE_KEY = 'agy_token_dashboard_pricing_v2';
  var DEFAULT_USD_CNY_RATE = 6.7075;
  var AUTO_SYNC_OPTIONS = [0, 30, 60, 300, 900, 1800];

  var AUTO_SYNC_SHORT_LABELS = {
    0: '自动: 关',
    30: '自动: 30秒',
    60: '自动: 1分',
    300: '自动: 5分',
    900: '自动: 15分',
    1800: '自动: 30分'
  };

  var AUTO_SYNC_FULL_LABELS = {
    0: '关闭',
    30: '每 30 秒',
    60: '每 1 分钟',
    300: '每 5 分钟',
    900: '每 15 分钟',
    1800: '每 30 分钟'
  };

  var PAGE_SIZE = 10;
  var PAGE_SIZE_OPTIONS = [10, 20, 50, 100];
  var PAGE_SIZE_STORAGE_KEY = 'agy_token_dashboard_page_size';
  var NO_WS = '(无工作区)';
  var WEEKDAY_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  var CAL_WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];

  var HOUR_LABELS = Array.from({ length: 24 }, function (_, i) {
    return (i < 10 ? '0' : '') + i;
  });
  var HOUR_AXIS_LABELS = HOUR_LABELS.map(function (h) { return h + ':00'; });

  var SPEED_BIN_LABELS = ['<10', '10–25', '25–50', '50–75', '75–100', '100–150', '150–200', '200–300', '300+'];
  var SPEED_CHART_HEIGHT = 240;
  var TREND_CHART_HEIGHT = 224;
  var WS_DEFAULT_LIMIT = 9;
  var QNAV_SECTIONS = ['kpiGrid', 'trendSection', 'toolsSection', 'workspaceSection', 'heatmapSection', 'speedSection', 'tableSection'];

  var HEAT_PERIODS = [
    { name: '凌晨', range: '0–6时', start: 0, end: 5 },
    { name: '上午', range: '6–12时', start: 6, end: 11 },
    { name: '下午', range: '12–18时', start: 12, end: 17 },
    { name: '晚间', range: '18–24时', start: 18, end: 23 }
  ];

  // 时间戳合法区间：2000-01-01 之后、当前时间 + 366 天之前
  var MIN_VALID_TS = 946684800;
  var SYNC_TIMEOUT_MS = { incremental: 5 * 60 * 1000, full: 15 * 60 * 1000 };
  var DATA_TIMEOUT_MS = 60 * 1000;

  var CHECK_SVG =
    '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">' +
      '<path d="M3.5 8.5L6.6 11.5L12.8 4.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />' +
    '</svg>';

  var DOM_IDS = [
    'generatedAtBadge', 'dataSummaryBadge',
    'syncSplitWrap', 'syncDataBtn', 'syncBtnText', 'syncMenuBtn', 'syncMenu',
    'autoSyncWrap', 'autoSyncBtn', 'autoSyncLabel', 'autoSyncMenu', 'autoSyncHint',
    'themeToggleBtn', 'themeIcon', 'themeLabel',
    'datePresetGroup',
    'startDateWrap', 'startDateField', 'startDate', 'startDateBtn', 'startDateError', 'startCalPopover',
    'endDateWrap', 'endDateField', 'endDate', 'endDateBtn', 'endDateError', 'endCalPopover',
    'modelFilterWrap', 'modelFilterBtn', 'modelFilterText', 'modelFilterMenu',
    'modelSearchInput', 'modelSelectAll', 'modelClearAll', 'modelSelectedCount', 'modelCheckboxList',
    'workspaceFilterWrap', 'workspaceFilterBtn', 'workspaceFilterText', 'workspaceFilterMenu',
    'workspaceSearchInput', 'workspaceSelectAll', 'workspaceClearAll', 'workspaceSelectedCount', 'workspaceOptionList',
    'resetFiltersBtn',
    'emptyState', 'emptySyncBtn', 'dashboardContent',
    'kpiValTotal', 'kpiExactTotal', 'kpiSubTotal', 'kpiDeltaTotal', 'sparkTotal',
    'kpiValInput', 'kpiExactInput', 'kpiSubInput', 'kpiDeltaInput', 'sparkInput',
    'kpiValCache', 'kpiExactCache', 'kpiSubCache', 'kpiDeltaCache', 'sparkCache',
    'kpiValOutput', 'kpiExactOutput', 'kpiSubOutput', 'kpiDeltaOutput', 'sparkOutput',
    'kpiValRequests', 'kpiExactRequests', 'kpiSubRequests', 'kpiDeltaRequests', 'sparkRequests',
    'kpiValConversations', 'kpiExactConversations', 'kpiSubConversations', 'kpiDeltaConversations', 'sparkConversations',
    'kpiValCacheRate', 'kpiExactCacheRate', 'kpiSubCacheRate', 'kpiDeltaCacheRate', 'sparkCacheRate',
    'kpiValAvg', 'kpiExactAvg', 'kpiSubAvg', 'kpiDeltaAvg', 'sparkAvg',
    'kpiCardSpeed', 'kpiValSpeed', 'kpiExactSpeed', 'kpiSubSpeed', 'kpiDeltaSpeed', 'sparkSpeed',
    'costStrip', 'costStripNote', 'costCurrencyGroup', 'openPricingBtn',
    'costDeltaTotal', 'costValTotal', 'costSubTotal',
    'costValSaved', 'costSavedBadge', 'costSubSaved',
    'costMixCell', 'costMixHint', 'costMixBar', 'costBarIn', 'costBarCache', 'costBarOut', 'costMixLegend',
    'costMixValIn', 'costMixPctIn', 'costMixValCache', 'costMixPctCache', 'costMixValOut', 'costMixPctOut',
    'costValAvg', 'costAvgUnit', 'costSubAvg',
    'speedSection', 'speedInfoWrap', 'speedInfoBtn', 'speedInfoPopover', 'speedSampleBadge',
    'speedValWeighted', 'speedSubWeighted', 'speedValP50', 'speedSubP50',
    'speedValP90', 'speedSubP90', 'speedValAvgDur', 'speedSubAvgDur', 'speedValCoverage', 'speedSubCoverage',
    'speedTrendTitle', 'speedTrendSub', 'chartSpeedTrend',
    'chartSpeedHist', 'chartSpeedModels', 'chartSpeedModels2', 'speedModelsSub',
    'trendTitle', 'trendSub', 'trendLegend', 'trendModeGroup', 'chartTrend',
    'modelsSub', 'chartModels', 'heatmapLayout', 'heatmapSub', 'heatmapScopePill', 'heatmapScopeGroup',
    'heatmapMetricGroup', 'wsToggleAllBtn', 'heatmapLegend', 'heatmapInsights', 'chartHeatmap', 'workspacesSub', 'chartWorkspaces',
    'toolsSection', 'toolsInfoWrap', 'toolsInfoBtn', 'toolsInfoPopover', 'toolsBadge', 'toolsMetricSwitch',
    'toolsValCalls', 'toolsSubCalls', 'toolsValSuccess', 'toolsSubSuccess', 'toolsValDur', 'toolsSubDur', 'toolsValTokens', 'toolsSubTokens',
    'toolsPanel', 'toolsMixSub', 'toolsCatClearBtn', 'toolsCatGrid', 'toolsBoardTitle', 'toolsBoardSub',
    'toolsBoard', 'toolsBoardFoot', 'toolsMoreBtn', 'toolsMoreText', 'toolsOpenTableBtn',
    'tableTabGroup', 'tabBtnConv', 'tabBtnModel', 'tabBtnTool', 'tabConvCount', 'tabModelCount', 'tabToolCount',
    'tableCountBadge', 'convSearchInput', 'convSearchClear', 'exportCsvBtn',
    'convTablePanel', 'convTableBody', 'tableEmptyMsg', 'paginationInfo', 'pageSizeSelect', 'paginationControls',
    'modelTablePanel', 'modelTableBody', 'modelTableEmptyMsg', 'modelTableFoot', 'modelTableFootInfo',
    'toolTablePanel', 'toolTableBody', 'toolTableEmptyMsg', 'toolTableFoot', 'toolTableFootInfo',
    'drawerBackdrop', 'detailDrawer', 'drawerBackBtn', 'drawerBackText', 'drawerBadges', 'drawerTitle', 'drawerCloseBtn',
    'drawerBody', 'drawerConvId', 'drawerCopyIdBtn', 'drawerMetaGrid', 'drawerStatsGrid', 'drawerCostBar', 'drawerCtxGrid',
    'drawerSplitSection', 'drawerSplitSub', 'drawerSplit',
    'drawerSubSection', 'drawerSubCount', 'drawerSubList',
    'drawerModelSub', 'drawerModelBreakdown',
    'drawerToolSection', 'drawerToolSub', 'drawerToolMetricGroup', 'drawerToolSummary', 'drawerToolBreakdown',
    'drawerChartCount', 'drawerRequestChart', 'drawerSpeedCount', 'drawerSpeedChart',
    'syncGuideBackdrop', 'syncGuideModal', 'syncGuideCloseBtn', 'syncGuideCancelBtn',
    'pricingBackdrop', 'pricingModal', 'pricingModalSub', 'pricingCloseBtn', 'pricingCurrencyGroup', 'pricingRateInput',
    'pricingSearchInput', 'pricingSyncBtn', 'pricingAutoSyncToggle', 'pricingTableBody', 'pricingEmptyMsg',
    'pricingFooterSummary', 'pricingResetBtn', 'pricingDoneBtn',
    'quickNavDock', 'quickNavIndicator', 'quickNavTopBtn', 'toastBox'
  ];

  var state = {
    dataMode: 'server',
    serverMeta: null,
    dataVersion: '',
    serverConvPage: null,
    convPageDirty: false,
    convLoading: false,
    drawerLoading: false,
    csvExporting: false,
    raw: null,
    lastRenderHourKey: '',
    lastRenderMinuteKey: '',
    globalMinDate: '',
    globalMaxDate: '',
    sortedModels: [],
    ccModelIdx: -1,
    modelColorMap: [],
    workspaces: [],
    preset: 'today',
    startDate: '',
    endDate: '',
    rolling24hEndSec: 0,
    selectedModels: new Set(),
    modelSearch: '',
    selectedWorkspaces: new Set(),
    workspaceSearch: '',
    wsExpanded: false,
    wsVisibleItems: [],
    trendMode: 'split',
    heatmapScope: 'all',
    heatmapMetric: 'tokens',
    toolsMetricMode: 'calls',
    toolsCategory: null,
    toolsShowAll: false,
    toolsOpenKey: null,
    toolsCategoryMap: {},
    drawerToolMetric: 'calls',
    tableTab: 'conv',
    search: '',
    modelTableSearch: '',
    toolTableSearch: '',
    sortKey: 'total',
    sortDir: 'desc',
    modelSortKey: 'total',
    modelSortDir: 'desc',
    toolSortKey: 'calls',
    toolSortDir: 'desc',
    page: 1,
    pageSize: PAGE_SIZE,
    activePopover: null,
    wsFocusIdx: -1,
    modelFocusIdx: -1,
    cal: {
      viewYear: new Date().getFullYear(),
      viewMonth: new Date().getMonth(),
      mode: 'days',
      ymDecadeStart: Math.floor(new Date().getFullYear() / 12) * 12,
      kbdDate: ''
    },
    syncAvailable: false,
    isSyncing: false,
    autoSyncSec: 0,
    autoSyncTimerId: null,
    lastSyncDoneAt: 0,
    lastSyncMs: null,
    syncGuideOpen: false,
    pricingModalOpen: false,
    pricingDirty: false,
    pricingSyncing: false,
    pricingInitAttempted: false,
    pricingDebounceTimer: null,
    overlayLocked: false,
    pricingSearch: '',
    pricingFamilies: [],
    pricing: {
      currency: 'USD',
      rate: DEFAULT_USD_CNY_RATE,
      autoSync: false,
      overrides: Object.create(null),
      live: null
    },
    drawerReturnFocusEl: null,
    modalReturnFocusEl: null,
    pricingReturnFocusEl: null,
    agg: null,
    filteredRows: [],
    filteredModelRows: [],
    filteredToolRows: [],
    drawer: null,
    drawerItems: null,
    drawerTools: null,
    drawerHasSubs: false,
    drawerLastSubId: '',
    copyTimer: null,
    recomputeRafId: null,
    modelSearchDebounceTimer: null,
    wsSearchDebounceTimer: null,
    searchDebounceTimer: null,
    qnavActiveId: 'kpiGrid',
    qnavLockUntil: 0,
    qnavScrollRafId: 0,
    qnavAnimRafId: 0
  };

  var dom = {};

  function queryList(parent, selector) {
    return parent ? Array.prototype.slice.call(parent.querySelectorAll(selector)) : [];
  }

  function cacheDom() {
    for (var i = 0; i < DOM_IDS.length; i++) {
      dom[DOM_IDS[i]] = document.getElementById(DOM_IDS[i]);
    }
    dom.presetButtons = queryList(dom.datePresetGroup, '.seg-btn');
    dom.trendModeButtons = queryList(dom.trendModeGroup, '.seg-btn[data-trend-mode]');
    dom.heatmapScopeButtons = queryList(dom.heatmapScopeGroup, '.seg-btn[data-heatmap-scope]');
    dom.heatmapMetricButtons = queryList(dom.heatmapMetricGroup, '.seg-btn[data-heatmap-metric]');
    dom.autoSyncItems = queryList(dom.autoSyncMenu, '.auto-sync-item[data-auto-sec]');
    dom.quickNavButtons = queryList(dom.quickNavDock, '.qnav-btn[data-nav-target]');
    dom.tableTabButtons = queryList(dom.tableTabGroup, '.table-tab[data-table-tab]');
    dom.costCurrencyButtons = queryList(document, '.cost-currency-group .seg-btn[data-currency]');
    dom.sortHeaders = queryList(document, '#convTablePanel th.sortable[data-sort]');
    dom.modelSortHeaders = queryList(document, '#modelTablePanel th.sortable[data-model-sort]');
    dom.toolSortHeaders = queryList(document, '#toolTablePanel th.sortable[data-tool-sort]');
    dom.toolsMetricButtons = queryList(dom.toolsMetricSwitch, '.seg-btn[data-tools-metric]');
    dom.drawerToolMetricButtons = queryList(dom.drawerToolMetricGroup, '.seg-btn[data-drawer-tool-metric]');
  }

  App.THEME_STORAGE_KEY = THEME_STORAGE_KEY;
  App.AUTO_SYNC_STORAGE_KEY = AUTO_SYNC_STORAGE_KEY;
  App.SYNC_BROADCAST_STORAGE_KEY = SYNC_BROADCAST_STORAGE_KEY;
  App.PRICING_STORAGE_KEY = PRICING_STORAGE_KEY;
  App.DEFAULT_USD_CNY_RATE = DEFAULT_USD_CNY_RATE;
  App.AUTO_SYNC_OPTIONS = AUTO_SYNC_OPTIONS;
  App.AUTO_SYNC_SHORT_LABELS = AUTO_SYNC_SHORT_LABELS;
  App.AUTO_SYNC_FULL_LABELS = AUTO_SYNC_FULL_LABELS;
  App.PAGE_SIZE = PAGE_SIZE;
  App.PAGE_SIZE_OPTIONS = PAGE_SIZE_OPTIONS;
  App.PAGE_SIZE_STORAGE_KEY = PAGE_SIZE_STORAGE_KEY;
  App.NO_WS = NO_WS;
  App.WEEKDAY_LABELS = WEEKDAY_LABELS;
  App.CAL_WEEKDAYS = CAL_WEEKDAYS;
  App.HOUR_LABELS = HOUR_LABELS;
  App.HOUR_AXIS_LABELS = HOUR_AXIS_LABELS;
  App.SPEED_BIN_LABELS = SPEED_BIN_LABELS;
  App.SPEED_CHART_HEIGHT = SPEED_CHART_HEIGHT;
  App.TREND_CHART_HEIGHT = TREND_CHART_HEIGHT;
  App.WS_DEFAULT_LIMIT = WS_DEFAULT_LIMIT;
  App.QNAV_SECTIONS = QNAV_SECTIONS;
  App.HEAT_PERIODS = HEAT_PERIODS;
  App.MIN_VALID_TS = MIN_VALID_TS;
  App.SYNC_TIMEOUT_MS = SYNC_TIMEOUT_MS;
  App.DATA_TIMEOUT_MS = DATA_TIMEOUT_MS;
  App.CHECK_SVG = CHECK_SVG;
  App.state = state;
  App.dom = dom;
  App.cacheDom = cacheDom;
})(typeof window !== 'undefined' ? window : globalThis);

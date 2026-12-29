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

  var SPEED_BIN_LABELS = ['<10', '10–25', '25–50', '50–75', '75–100', '100–150', '150–200', '200–300', '300+'];
  var TTFT_BIN_LABELS = ['<1s', '1–2s', '2–5s', '5–10s', '10–20s', '20s+'];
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
    'modelSearchInput', 'modelSelectAll', 'modelClearAll', 'modelSelectedCount', 'modelGroupBar', 'modelCheckboxList',
    'workspaceFilterWrap', 'workspaceFilterBtn', 'workspaceFilterText', 'workspaceFilterMenu',
    'workspaceSearchInput', 'workspaceSelectAll', 'workspaceClearAll', 'workspaceSelectedCount', 'workspaceOptionList',
    'resetFiltersBtn',
    'emptyState', 'emptySyncBtn', 'dashboardContent',
    'quotaStrip', 'quotaStatusNote', 'quotaSummaryPills', 'quotaUpdatedAt',
    'quotaCollapseBtn', 'quotaBody', 'quotaGroups',
    'kpiValTotal', 'kpiExactTotal', 'kpiSubTotal', 'kpiDeltaTotal', 'sparkTotal', 'tokenTrack',
    'kpiSubTtft', 'kpiDeltaTtft', 'sparkTtft',
    'kpiValInput', 'kpiExactInput', 'kpiSubInput', 'kpiDeltaInput', 'sparkInput',
    'kpiValCache', 'kpiExactCache', 'kpiSubCache', 'kpiDeltaCache', 'sparkCache',
    'kpiValOutput', 'kpiExactOutput', 'kpiSubOutput', 'kpiDeltaOutput', 'sparkOutput',
    'kpiValRequests', 'kpiExactRequests', 'kpiSubRequests', 'kpiDeltaRequests', 'sparkRequests',
    'kpiValConversations', 'kpiExactConversations', 'kpiSubConversations', 'kpiDeltaConversations', 'sparkConversations',
    'kpiValCacheRate', 'kpiExactCacheRate', 'kpiSubCacheRate', 'kpiDeltaCacheRate', 'sparkCacheRate',
    'kpiValAvg', 'kpiExactAvg', 'kpiSubAvg', 'kpiDeltaAvg', 'sparkAvg',
    'kpiCardSpeed', 'kpiValSpeed', 'kpiValTtft', 'kpiSubSpeed', 'kpiDeltaSpeed', 'sparkSpeed',
    'costStrip', 'costStripNote', 'costCurrencyGroup', 'openPricingBtn',
    'costDeltaTotal', 'costValTotal', 'costSubTotal',
    'costValSaved', 'costSavedBadge', 'costSubSaved',
    'costMixCell', 'costMixHint', 'costMixBar', 'costBarIn', 'costBarCache', 'costBarOut', 'costMixLegend',
    'costMixValIn', 'costMixPctIn', 'costMixValCache', 'costMixPctCache', 'costMixValOut', 'costMixPctOut',
    'costValAvg', 'costAvgUnit', 'costSubAvg',
    'speedSection', 'speedInfoWrap', 'speedInfoBtn', 'speedInfoPopover', 'speedSampleBadge',
    'speedValWeighted', 'speedSubWeighted', 'speedValP50', 'speedSubP50',
    'speedValP90', 'speedSubP90', 'speedValAvgDur', 'speedSubAvgDur', 'speedValCoverage', 'speedSubCoverage',
    'speedValTtftP50', 'speedSubTtftP50', 'speedValTtftP90', 'speedSubTtftP90', 'speedValTtftAvg', 'speedSubTtftAvg',
    'speedTrendTitle', 'speedTrendSub', 'chartSpeedTrend',
    'chartSpeedHist', 'ttftTrendTitle', 'ttftTrendSub', 'chartTtftTrend', 'chartTtftHist',
    'speedModelsTitle', 'speedModelsModeGroup', 'chartSpeedModels', 'chartSpeedModels2', 'speedModelsSub',
    'trendTitle', 'trendSub', 'trendLegend', 'trendModeGroup', 'chartTrend',
    'modelsSub', 'chartModels', 'heatmapLayout', 'heatmapSub', 'heatmapScopePill', 'heatmapScopeGroup',
    'heatmapMetricGroup', 'wsToggleAllBtn', 'heatmapLegend', 'heatmapInsights', 'chartHeatmap', 'workspacesSub', 'chartWorkspaces',
    'toolsSection', 'toolsInfoWrap', 'toolsInfoBtn', 'toolsInfoPopover', 'toolsBadge', 'toolsMetricSwitch',
    'toolsStats', 'toolsValCalls', 'toolsSubCalls', 'toolsValSuccess', 'toolsSubSuccess', 'toolsValDur', 'toolsSubDur', 'toolsValTokens', 'toolsSubTokens',
    'toolsPanel', 'toolsMixSub', 'toolsCatClearBtn', 'toolsCatGrid', 'toolsBoardTitle', 'toolsBoardSub',
    'toolsBoard', 'toolsBoardFoot', 'toolsMoreBtn', 'toolsMoreText', 'toolsOpenTableBtn',
    'toolsEmpty', 'toolsEmptyTitle', 'toolsEmptyDesc', 'toolsEmptyDims', 'toolsEmptyActions', 'toolsEmptyAllTimeBtn', 'toolsEmptyResetScopeBtn',
    'tableTabGroup', 'tabBtnConv', 'tabBtnModel', 'tabBtnTool', 'tabConvCount', 'tabModelCount', 'tabToolCount',
    'tableCountBadge', 'convSearchInput', 'convSearchClear',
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
    'drawerTtftSection', 'drawerTtftCount', 'drawerTtftChart',
    'syncGuideBackdrop', 'syncGuideModal', 'syncGuideCloseBtn', 'syncGuideCancelBtn',
    'pricingBackdrop', 'pricingModal', 'pricingModalSub', 'pricingCloseBtn', 'pricingCurrencyGroup', 'pricingRateInput',
    'pricingSearchInput', 'pricingSyncBtn', 'pricingAutoSyncToggle', 'pricingTableBody', 'pricingEmptyMsg',
    'pricingFooterSummary', 'pricingResetBtn', 'pricingDoneBtn',
    'quickNavDock', 'quickNavIndicator', 'quickNavTopBtn', 'toastBox'
  ];

  // 按 筛选/数据状态、UI/浮层状态、运行时句柄 三层分组，保持扁平属性向后兼容
  var state = {
    // 1. 业务数据与筛选状态
    dataMode: 'server',
    serverMeta: null,
    dataVersion: '',
    raw: null,
    agg: null,
    serverConvPage: null,
    filteredRows: [],
    filteredModelRows: [],
    filteredToolRows: [],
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
    modelCategoryFilter: 'all',
    selectedWorkspaces: new Set(),
    workspaceSearch: '',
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
    pricing: {
      currency: 'USD',
      rate: DEFAULT_USD_CNY_RATE,
      rateCustom: false,
      autoSync: false,
      overrides: Object.create(null),
      live: null
    },
    quota: null,

    // 2. 视图模式、抽屉与浮层 UI 状态
    quotaPopoverOpen: false,
    wsExpanded: false,
    wsVisibleItems: [],
    trendMode: 'split',
    speedModelsMode: 'speed',
    heatmapScope: 'all',
    heatmapMetric: 'tokens',
    toolsMetricMode: 'calls',
    toolsCategory: null,
    toolsShowAll: false,
    toolsOpenKey: null,
    toolsCategoryMap: {},
    drawerToolMetric: 'calls',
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
    syncGuideOpen: false,
    pricingModalOpen: false,
    pricingDirty: false,
    pricingSearch: '',
    pricingFamilies: [],
    overlayLocked: false,
    drawer: null,
    drawerItems: null,
    drawerTools: null,
    drawerHasSubs: false,
    drawerLastSubId: '',
    drawerReturnFocusEl: null,
    modalReturnFocusEl: null,
    pricingReturnFocusEl: null,
    qnavActiveId: 'kpiGrid',

    // 3. 运行时同步标志、时钟与异步定时器/rAF 句柄
    lastRenderHourKey: '',
    lastRenderMinuteKey: '',
    convPageDirty: false,
    convLoading: false,
    drawerLoading: false,
    quotaLoading: false,
    syncAvailable: false,
    isSyncing: false,
    autoSyncSec: 0,
    autoSyncTimerId: null,
    lastSyncDoneAt: 0,
    lastSyncMs: null,
    pricingSyncing: false,
    pricingInitAttempted: false,
    pricingDebounceTimer: null,
    copyTimer: null,
    recomputeRafId: null,
    modelSearchDebounceTimer: null,
    wsSearchDebounceTimer: null,
    searchDebounceTimer: null,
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
    dom.speedModelsModeButtons = queryList(dom.speedModelsModeGroup, '.seg-btn[data-speed-rank]');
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
  App.SPEED_BIN_LABELS = SPEED_BIN_LABELS;
  App.TTFT_BIN_LABELS = TTFT_BIN_LABELS;
  App.SPEED_CHART_HEIGHT = SPEED_CHART_HEIGHT;
  App.TREND_CHART_HEIGHT = TREND_CHART_HEIGHT;
  App.WS_DEFAULT_LIMIT = WS_DEFAULT_LIMIT;
  App.QNAV_SECTIONS = QNAV_SECTIONS;
  App.HEAT_PERIODS = HEAT_PERIODS;
  App.SYNC_TIMEOUT_MS = SYNC_TIMEOUT_MS;
  App.DATA_TIMEOUT_MS = DATA_TIMEOUT_MS;
  App.CHECK_SVG = CHECK_SVG;
  App.state = state;
  App.dom = dom;
  App.cacheDom = cacheDom;
})(typeof window !== 'undefined' ? window : globalThis);

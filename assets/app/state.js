/* Antigravity Token Dashboard - Shared Constants, Reactive State & DOM Cache */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var THEME_STORAGE_KEY = 'agy_token_dashboard_theme';

  var AUTO_SYNC_STORAGE_KEY = 'agy_token_dashboard_auto_sync_sec';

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

  var HOUR_AXIS_LABELS = HOUR_LABELS.map(function (h) {
    return h + ':00';
  });

  var SPEED_BIN_LABELS = [
    '<10', '10–25', '25–50', '50–75', '75–100',
    '100–150', '150–200', '200–300', '300+'
  ];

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

  // 时间戳合法区间：2000-01-01 之后、当前时间 + 366 天之前（防止 0 / 异常值把趋势轴拉回 1970）
  var MIN_VALID_TS = 946684800;

  var SYNC_TIMEOUT_MS = { incremental: 5 * 60 * 1000, full: 15 * 60 * 1000 };

  var DATA_TIMEOUT_MS = 60 * 1000;

  var CHECK_SVG =
    '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">' +
      '<path d="M3.5 8.5L6.6 11.5L12.8 4.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />' +
    '</svg>';

  var state = {
    dataMode: 'client',    // 'server' | 'client'
    serverMeta: null,      // /api/meta payload in server mode
    dataVersion: '',       // server data_version hash
    serverConvPage: null,  // current /api/conversations page payload
    convPageDirty: false,  // true when filters changed on 'model' tab so 'conv' fetches lazily on switch
    convLoading: false,
    drawerLoading: false,
    raw: null,
    sourceName: '',
    // 预处理后的记录并行数组（loadData 中一次性构建）
    recTs: null,
    recKind: null,
    recDayKeys: [],
    recWeekdays: null,
    recHours: null,
    lastRenderHourKey: '',
    // 会话索引：父子关系、根会话、记录下标
    convIdById: new Map(),
    convParent: null,      // Int32Array：父会话下标（-1 = 无 / 缺失）
    convRoot: null,        // Int32Array：根（主）会话下标
    convDepth: null,       // Int32Array：嵌套层级（主会话 = 0）
    convOrphanSub: null,   // Uint8Array：声明了 parent 但父会话不在数据中的孤立子代理
    convWs: [],            // 以根会话工作区为准
    convRecIdx: [],        // 每个会话的记录下标数组
    convToolIdx: [],       // 每个会话的工具调用下标数组
    rootDescendants: [],   // 根会话 -> 全部后代子代理下标（任意层级）
    rootSearchText: [],    // 根会话 -> 预先小写化的搜索文本（含子代理）
    globalMinDate: '',
    globalMaxDate: '',
    sortedModels: [],      // [{ idx, name, total }]
    ccModelIdx: -1,        // 'Context Compaction' 模型下标（用于兜底统计压缩）
    modelColorMap: [],
    workspaces: [],        // [{ name, total, convCount, path }]
    // 筛选状态（默认选中今天）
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
    trendMode: 'split', // 'split' | 'cumulative'
    heatmapScope: 'all', // 'all' | '30d' | '7d' | 'follow'
    heatmapMetric: 'tokens', // 'tokens' | 'requests'
    toolsMetricMode: 'calls', // 'calls' | 'tokens' | 'dur'
    toolsCategory: null, // null | category key
    toolsShowAll: false,
    toolsOpenKey: null,
    toolsCategoryMap: {},
    drawerToolMetric: 'calls', // 'calls' | 'tokens' | 'dur'
    tableTab: 'conv',   // 'conv' | 'model' | 'tool'
    search: '',
    modelTableSearch: '',
    toolTableSearch: '',
    // 排序与分页
    sortKey: 'total',
    sortDir: 'desc',
    modelSortKey: 'total',
    modelSortDir: 'desc',
    toolSortKey: 'calls',
    toolSortDir: 'desc',
    page: 1,
    pageSize: PAGE_SIZE,
    // 弹层（同一时间只能展开一个）
    activePopover: null, // 'model' | 'workspace' | 'startCal' | 'endCal' | 'speedInfo' | 'syncMenu' | null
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
    offlineImportSeq: 0,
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
      overrides: {},
      live: null
    },
    drawerReturnFocusEl: null,
    modalReturnFocusEl: null,
    pricingReturnFocusEl: null,
    // 聚合产物
    agg: null,
    filteredRows: [],
    filteredModelRows: [],
    filteredToolRows: [],
    // 抽屉：{ viewIdx, rootIdx }；viewIdx === rootIdx 表示主会话合并视图
    drawer: null,
    drawerItems: null,
    drawerLastSubIdx: -1,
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

  function cacheDom() {
    var ids = [
      'generatedAtBadge', 'dataSummaryBadge',
      'syncSplitWrap', 'syncDataBtn', 'syncBtnText', 'syncMenuBtn', 'syncMenu',
      'autoSyncWrap', 'autoSyncBtn', 'autoSyncLabel', 'autoSyncMenu', 'autoSyncHint',
      'jsonFileInput', 'importJsonBtn',
      'themeToggleBtn', 'themeIcon', 'themeLabel',
      'datePresetGroup',
      'startDateWrap', 'startDateField', 'startDate', 'startDateBtn', 'startDateError', 'startCalPopover',
      'endDateWrap', 'endDateField', 'endDate', 'endDateBtn', 'endDateError', 'endCalPopover',
      'modelFilterWrap', 'modelFilterBtn', 'modelFilterText', 'modelFilterMenu',
      'modelSearchInput', 'modelSelectAll', 'modelClearAll', 'modelSelectedCount', 'modelCheckboxList',
      'workspaceFilterWrap', 'workspaceFilterBtn', 'workspaceFilterText', 'workspaceFilterMenu',
      'workspaceSearchInput', 'workspaceSelectAll', 'workspaceClearAll', 'workspaceSelectedCount', 'workspaceOptionList',
      'resetFiltersBtn',
      'emptyState', 'emptyDropZone', 'emptyJsonFileInput', 'dashboardContent',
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
      'speedValWeighted', 'speedSubWeighted',
      'speedValP50', 'speedSubP50',
      'speedValP90', 'speedSubP90',
      'speedValAvgDur', 'speedSubAvgDur',
      'speedValCoverage', 'speedSubCoverage',
      'speedTrendTitle', 'speedTrendSub', 'chartSpeedTrend',
      'chartSpeedHist', 'chartSpeedModels', 'chartSpeedModels2', 'speedModelsSub',
      'trendTitle', 'trendSub', 'trendLegend', 'trendModeGroup', 'chartTrend',
      'modelsSub', 'chartModels', 'heatmapLayout', 'heatmapSub', 'heatmapScopePill', 'heatmapScopeGroup', 'heatmapMetricGroup', 'wsToggleAllBtn', 'heatmapLegend', 'heatmapInsights', 'chartHeatmap', 'workspacesSub', 'chartWorkspaces',
      'toolsSection', 'toolsInfoWrap', 'toolsInfoBtn', 'toolsInfoPopover', 'toolsBadge', 'toolsMetricSwitch',
      'toolsValCalls', 'toolsSubCalls', 'toolsValSuccess', 'toolsSubSuccess', 'toolsValDur', 'toolsSubDur', 'toolsValTokens', 'toolsSubTokens',
      'toolsPanel', 'toolsMixSub', 'toolsCatClearBtn', 'toolsCatGrid', 'toolsBoardTitle', 'toolsBoardSub', 'toolsBoard', 'toolsBoardFoot', 'toolsMoreBtn', 'toolsMoreText', 'toolsOpenTableBtn',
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
      'drawerChartCount', 'drawerRequestChart',
      'drawerSpeedCount', 'drawerSpeedChart',
      'syncGuideBackdrop', 'syncGuideModal', 'syncGuideCloseBtn', 'syncGuideCancelBtn', 'syncGuideImportBtn',
      'pricingBackdrop', 'pricingModal', 'pricingModalSub', 'pricingCloseBtn', 'pricingCurrencyGroup', 'pricingRateInput',
      'pricingSearchInput', 'pricingSyncBtn', 'pricingAutoSyncToggle', 'pricingTableBody', 'pricingEmptyMsg',
      'pricingFooterSummary', 'pricingResetBtn', 'pricingDoneBtn',
      'quickNavDock', 'quickNavIndicator', 'quickNavTopBtn',
      'toastBox'
    ];
    for (var i = 0; i < ids.length; i++) {
      dom[ids[i]] = document.getElementById(ids[i]);
    }
    dom.presetButtons = dom.datePresetGroup
      ? Array.prototype.slice.call(dom.datePresetGroup.querySelectorAll('.seg-btn'))
      : [];
    dom.trendModeButtons = dom.trendModeGroup
      ? Array.prototype.slice.call(dom.trendModeGroup.querySelectorAll('.seg-btn[data-trend-mode]'))
      : [];
    dom.heatmapScopeButtons = dom.heatmapScopeGroup
      ? Array.prototype.slice.call(dom.heatmapScopeGroup.querySelectorAll('.seg-btn[data-heatmap-scope]'))
      : [];
    dom.heatmapMetricButtons = dom.heatmapMetricGroup
      ? Array.prototype.slice.call(dom.heatmapMetricGroup.querySelectorAll('.seg-btn[data-heatmap-metric]'))
      : [];
    dom.autoSyncItems = dom.autoSyncMenu
      ? Array.prototype.slice.call(dom.autoSyncMenu.querySelectorAll('.auto-sync-item[data-auto-sec]'))
      : [];
    dom.quickNavButtons = dom.quickNavDock
      ? Array.prototype.slice.call(dom.quickNavDock.querySelectorAll('.qnav-btn[data-nav-target]'))
      : [];
    dom.tableTabButtons = dom.tableTabGroup
      ? Array.prototype.slice.call(dom.tableTabGroup.querySelectorAll('.table-tab[data-table-tab]'))
      : [];
    dom.costCurrencyButtons = Array.prototype.slice.call(document.querySelectorAll('.cost-currency-group .seg-btn[data-currency]'));
    dom.sortHeaders = Array.prototype.slice.call(document.querySelectorAll('#convTablePanel th.sortable[data-sort]'));
    dom.modelSortHeaders = Array.prototype.slice.call(document.querySelectorAll('#modelTablePanel th.sortable[data-model-sort]'));
    dom.toolSortHeaders = Array.prototype.slice.call(document.querySelectorAll('#toolTablePanel th.sortable[data-tool-sort]'));
    dom.toolsMetricButtons = dom.toolsMetricSwitch
      ? Array.prototype.slice.call(dom.toolsMetricSwitch.querySelectorAll('.seg-btn[data-tools-metric]'))
      : [];
    dom.drawerToolMetricButtons = dom.drawerToolMetricGroup
      ? Array.prototype.slice.call(dom.drawerToolMetricGroup.querySelectorAll('.seg-btn[data-drawer-tool-metric]'))
      : [];
  }

  App.THEME_STORAGE_KEY = THEME_STORAGE_KEY;
  App.AUTO_SYNC_STORAGE_KEY = AUTO_SYNC_STORAGE_KEY;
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

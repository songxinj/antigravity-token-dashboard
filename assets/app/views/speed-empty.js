/* Antigravity Token Dashboard - Speed Workspace & Model Ranking Empty States */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var emptyBound = false;

  var ICON_SPEED = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17l5-6 4 3 5-7 4 3" /><path d="M3 20h18" /></svg>';
  var ICON_TTFT = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="13" r="7.5" /><path d="M10 2.5h4M12 2.5V5.5M12 10v3.5l2.5 1.4" /></svg>';

  function byId(id) {
    return (typeof document !== 'undefined' && typeof document.getElementById === 'function')
      ? document.getElementById(id)
      : null;
  }

  function narrowDate() {
    return typeof App.hasNarrowDateFilter === 'function'
      ? App.hasNarrowDateFilter()
      : Boolean(App.state && App.state.preset && App.state.preset !== 'all');
  }

  function narrowScope() {
    return typeof App.hasNarrowScopeFilter === 'function' && App.hasNarrowScopeFilter();
  }

  function bindSpeedEmptyInteractions() {
    if (emptyBound) return;
    emptyBound = true;
    var wsSwitch = byId('speedWorkspaceSwitchBtn');
    var wsAll = byId('speedWorkspaceAllTimeBtn');
    var wsScope = byId('speedWorkspaceResetScopeBtn');
    var mdSwitch = byId('speedModelsSwitchBtn');
    var mdAll = byId('speedModelsAllTimeBtn');
    var mdScope = byId('speedModelsResetScopeBtn');

    if (wsSwitch) {
      wsSwitch.addEventListener('click', function () {
        var next = wsSwitch.getAttribute('data-target-view');
        if (next && typeof App.setSpeedViewMode === 'function') App.setSpeedViewMode(next);
      });
    }
    if (mdSwitch) {
      mdSwitch.addEventListener('click', function () {
        var next = mdSwitch.getAttribute('data-target-rank');
        if (next && typeof App.setSpeedModelsMode === 'function') App.setSpeedModelsMode(next);
      });
    }
    var onAllTime = function () {
      if (typeof App.applyDatePreset === 'function') App.applyDatePreset('all');
    };
    var onResetScope = function () {
      if (typeof App.resetScopeFilters === 'function') App.resetScopeFilters();
    };
    if (wsAll) wsAll.addEventListener('click', onAllTime);
    if (mdAll) mdAll.addEventListener('click', onAllTime);
    if (wsScope) wsScope.addEventListener('click', onResetScope);
    if (mdScope) mdScope.addEventListener('click', onResetScope);
  }

  function setSwitchBtn(btn, targetAttr, targetVal, label) {
    if (!btn) return;
    btn.hidden = !label;
    if (!label) return;
    btn.setAttribute(targetAttr, targetVal);
    btn.textContent = label;
  }

  function syncSpeedWorkspaceEmpty(agg, viewMode) {
    bindSpeedEmptyInteractions();
    var speedCnt = Number(agg && agg.speedSampleCount) || 0;
    var ttftCnt = Number(agg && agg.ttftSamples) || 0;
    var isTtft = viewMode === 'ttft';
    var activeEmpty = isTtft ? !(ttftCnt > 0) : !(speedCnt > 0);
    var bothEmpty = !(speedCnt > 0) && !(ttftCnt > 0);

    var ws = byId('speedWorkspace');
    var group = byId('speedViewModeGroup');
    var bandSpeed = byId('speedBandThroughput');
    var bandTtft = byId('speedBandLatency');
    var emptyEl = byId('speedWorkspaceEmpty');

    if (ws && ws.classList) ws.classList.toggle('is-empty', activeEmpty);
    if (group) group.hidden = bothEmpty;
    if (bandSpeed) bandSpeed.hidden = activeEmpty || isTtft;
    if (bandTtft) bandTtft.hidden = activeEmpty || !isTtft;
    if (!emptyEl) return activeEmpty;

    emptyEl.hidden = !activeEmpty;
    if (!activeEmpty) return false;
    if (emptyEl.classList) emptyEl.classList.toggle('is-throughput', !isTtft);

    var iconEl = byId('speedWorkspaceEmptyIcon');
    var titleEl = byId('speedWorkspaceEmptyTitle');
    var descEl = byId('speedWorkspaceEmptyDesc');
    var dimsEl = byId('speedWorkspaceEmptyDims');
    var actionsEl = byId('speedWorkspaceEmptyActions');
    var switchBtn = byId('speedWorkspaceSwitchBtn');
    var allBtn = byId('speedWorkspaceAllTimeBtn');
    var scopeBtn = byId('speedWorkspaceResetScopeBtn');

    if (iconEl) iconEl.innerHTML = isTtft ? ICON_TTFT : ICON_SPEED;
    if (titleEl) titleEl.textContent = isTtft ? '暂无首字延迟样本' : '暂无有效速度样本';
    var reqCount = Number(agg && agg.reqCount) || 0;
    if (descEl) {
      if (isTtft) {
        descEl.textContent = '仅统计具备原生首字计时且含有效输出 Token 的请求，纯工具调用与旧日志会自动过滤。';
      } else if (reqCount > 0) {
        descEl.textContent = '当前范围命中 ' + App.fmtFull(reqCount) + ' 次请求，但均不符合 0.1s–600s 有效生成口径，纯工具调用与空输出已过滤。';
      } else {
        descEl.textContent = '当前筛选范围内暂无有效请求，可扩大时间或调整模型与工作区筛选后查看走势与区间分布。';
      }
    }

    var otherHasData = isTtft ? (speedCnt > 0) : (ttftCnt > 0);
    setSwitchBtn(switchBtn, 'data-target-view', isTtft ? 'speed' : 'ttft',
      otherHasData ? (isTtft ? '查看输出速度走势' : '查看首字延迟走势') : '');
    var showAll = !otherHasData && narrowDate();
    var showScope = !otherHasData && narrowScope();
    var hasActions = otherHasData || showAll || showScope;
    if (allBtn) allBtn.hidden = !showAll;
    if (scopeBtn) scopeBtn.hidden = !showScope;
    if (actionsEl) actionsEl.hidden = !hasActions;
    if (dimsEl) {
      dimsEl.hidden = hasActions;
      if (!hasActions) {
        dimsEl.innerHTML = isTtft
          ? '<span class="panel-empty-dim">中位数 / P90 走势</span><span class="panel-empty-dim">等待区间分布</span><span class="panel-empty-dim">原生首字计时</span>'
          : '<span class="panel-empty-dim">中位数 / P90 走势</span><span class="panel-empty-dim">速率区间分布</span><span class="panel-empty-dim">0.1s–600s 有效采样</span>';
      }
    }
    return true;
  }

  function syncSpeedModelsEmpty(agg, ms, mode, otherMs) {
    bindSpeedEmptyInteractions();
    var isTtft = mode === 'ttft';
    var isEmpty = !ms || !Array.isArray(ms.items) || !ms.items.length;
    var otherHasItems = Boolean(otherMs && Array.isArray(otherMs.items) && otherMs.items.length > 0);
    var bothEmpty = isEmpty && !otherHasItems;
    var wsEl = byId('speedWorkspace');
    var wsAlsoEmpty = Boolean(wsEl && wsEl.classList && wsEl.classList.contains('is-empty'));

    var card = byId('speedModelsCard');
    var group = byId('speedModelsModeGroup');
    var bodyEl = byId('speedModelsBody');
    var emptyEl = byId('speedModelsEmpty');

    if (card && card.classList) card.classList.toggle('is-empty', isEmpty);
    if (group) group.hidden = bothEmpty;
    if (bodyEl) bodyEl.hidden = isEmpty;
    if (!emptyEl) return isEmpty;

    emptyEl.hidden = !isEmpty;
    if (!isEmpty) return false;
    if (emptyEl.classList) emptyEl.classList.toggle('is-throughput', !isTtft);

    var titleEl = byId('speedModelsEmptyTitle');
    var descEl = byId('speedModelsEmptyDesc');
    var metricDimEl = byId('speedModelsEmptyMetricDim');
    var dimsEl = byId('speedModelsEmptyDims');
    var actionsEl = byId('speedModelsEmptyActions');
    var switchBtn = byId('speedModelsSwitchBtn');
    var allBtn = byId('speedModelsAllTimeBtn');
    var scopeBtn = byId('speedModelsResetScopeBtn');

    var hasFewSamples = Boolean(ms && ms.hasAnySamples);
    if (titleEl) {
      titleEl.textContent = hasFewSamples
        ? '单模型样本不足 10 条'
        : (isTtft ? '暂无模型首字延迟排行榜' : '暂无模型速度排行榜');
    }
    if (descEl) {
      descEl.textContent = hasFewSamples
        ? '为避免少量波动拉偏排名，每个模型需累计至少 10 条有效样本后才参与对比排行。'
        : '当前筛选范围内尚未累计到足够的有效样本，达标后将自动按中位数生成模型性能对比。';
    }
    if (metricDimEl) metricDimEl.textContent = isTtft ? '按中位数升序（越低越快）' : '按中位数降序对比';

    setSwitchBtn(switchBtn, 'data-target-rank', isTtft ? 'speed' : 'ttft',
      otherHasItems ? (isTtft ? '查看输出速度排行榜' : '查看首字延迟排行榜') : '');
    // 上方「趋势与分布」已处于空状态并展示恢复筛选按钮时，下方排行卡不重复渲染相同按钮
    var allowFilterActions = !otherHasItems && !wsAlsoEmpty;
    var showAll = allowFilterActions && narrowDate();
    var showScope = allowFilterActions && narrowScope();
    var hasActions = otherHasItems || showAll || showScope;
    if (allBtn) allBtn.hidden = !showAll;
    if (scopeBtn) scopeBtn.hidden = !showScope;
    if (actionsEl) actionsEl.hidden = !hasActions;
    if (dimsEl) dimsEl.hidden = hasActions;
    return true;
  }

  function syncSpeedSectionEmpty(agg) {
    var speedCnt = Number(agg && agg.speedSampleCount) || 0;
    var ttftCnt = Number(agg && agg.ttftSamples) || 0;
    var bothEmpty = !(speedCnt > 0) && !(ttftCnt > 0);
    var section = byId('speedSection');
    var pillars = byId('speedPillars');
    var ws = byId('speedWorkspace');
    var modelsCard = byId('speedModelsCard');
    var emptyEl = byId('speedSectionEmpty');

    if (section && section.classList) section.classList.toggle('is-empty', bothEmpty);
    if (pillars) pillars.hidden = bothEmpty;
    if (ws) ws.hidden = bothEmpty;
    if (modelsCard) modelsCard.hidden = bothEmpty;
    if (!emptyEl) return bothEmpty;

    emptyEl.hidden = !bothEmpty;
    if (!bothEmpty) return false;

    var titleEl = byId('speedSectionEmptyTitle');
    var descEl = byId('speedSectionEmptyDesc');
    var reqCount = Number(agg && agg.reqCount) || 0;
    if (titleEl) {
      titleEl.textContent = reqCount > 0 ? '当前请求无有效速度与首字样本' : '当前筛选范围内暂无有效速度样本';
    }
    if (descEl) {
      descEl.textContent = reqCount > 0
        ? ('当前范围命中 ' + App.fmtFull(reqCount) + ' 次请求，但均不符合 0.1s–600s 有效生成与原生首字计时口径。')
        : '所选时间、模型或工作区下暂无有效生成记录，产生样本后将自动呈现吞吐速度、首字延迟与排行。';
    }
    if (typeof App.syncEmptyActionButtons === 'function') {
      App.syncEmptyActionButtons(emptyEl, { 'all-time': narrowDate(), 'reset-scope': narrowScope() });
    }
    return true;
  }

  App.syncSpeedSectionEmpty = syncSpeedSectionEmpty;
  App.syncSpeedWorkspaceEmpty = syncSpeedWorkspaceEmpty;
  App.syncSpeedModelsEmpty = syncSpeedModelsEmpty;
})(typeof window !== 'undefined' ? window : globalThis);

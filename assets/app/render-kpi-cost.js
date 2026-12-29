/* Antigravity Token Dashboard - KPI Bento Cards & Period-over-Period Delta Badges */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var activeKpiTip = null;

  function syncKpiTooltips() {
    var root = document.getElementById('kpiGrid');
    var tooltip = global.Charts && global.Charts.tooltip;
    if (!root || !tooltip) return;
    // Shared metric helpers also render outside the overview. Only replace native
    // titles within KPI cards, leaving the chart's own hover targets untouched.
    root.querySelectorAll('.kpi-card [title]').forEach(function (el) {
      el.dataset.kpiTip = el.title;
      el.removeAttribute('title');
    });
    if (root.dataset.tipsBound) return;
    root.dataset.tipsBound = '1';
    root.addEventListener('pointerover', function (evt) {
      if (!evt || evt.pointerType === 'touch' || !evt.target || typeof evt.target.closest !== 'function') return;
      var target = evt.target.closest('[data-kpi-tip], .kpi-card .kpi-exact');
      if (!target || target === activeKpiTip) return;
      var card = typeof target.closest === 'function' ? target.closest('.kpi-card') : null;
      var heading = card && typeof card.querySelector === 'function' ? card.querySelector('.kpi-title') : null;
      var detail = (target.dataset && target.dataset.kpiTip) || target.textContent;
      if (!heading || !detail) return;
      tooltip.show(evt, target, function (tip, tokens, h) {
        h.title(tip, heading.textContent, detail, tokens.muted);
      }, function () { activeKpiTip = null; });
      activeKpiTip = target;
    });
    root.addEventListener('pointermove', function (evt) {
      if (activeKpiTip) tooltip.move(evt.clientX, evt.clientY);
    });
    root.addEventListener('pointerout', function (evt) {
      if (!activeKpiTip) return;
      var related = evt && evt.relatedTarget;
      if (!related || typeof activeKpiTip.contains !== 'function' || !activeKpiTip.contains(related)) {
        tooltip.hide();
      }
    });
  }

  var DELTA_SVG_UP =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M3 9L9 3M4.5 3H9v4.5" />' +
    '</svg>';

  var DELTA_SVG_DOWN =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M3 3l6 6M9 4.5V9H4.5" />' +
    '</svg>';

  var DELTA_SVG_FLAT =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">' +
      '<path d="M2.5 6h7" />' +
    '</svg>';

  var DELTA_SVG_NEW =
    '<svg class="delta-ico" viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">' +
      '<path d="M6 2.5v7M2.5 6h7" />' +
    '</svg>';

  function setDualMetric(valEl, exactEl, n, titleExtra) {
    if (!valEl) return;
    var p = App.dualParts(n);
    valEl.textContent = p.compact;
    valEl.title = p.full + (titleExtra ? ' · ' + titleExtra : '');
    if (exactEl) {
      exactEl.textContent = p.same ? '' : p.full;
      exactEl.classList.toggle('is-empty', p.same);
    }
  }

  function setSubText(el, text, title) {
    if (!el) return;
    el.textContent = text;
    el.title = title || text;
  }

  function setVolumeDeltaBadge(el, currVal, prevVal, prevMeta, fmtValFn) {
    if (!el) return;
    if (!prevMeta || (currVal === 0 && prevVal === 0)) {
      el.hidden = true;
      el.innerHTML = '';
      el.title = '';
      el.className = 'kpi-delta tabular-nums';
      return;
    }
    var fmt = typeof fmtValFn === 'function' ? fmtValFn : App.fmtCompact;
    var currStr = fmt(currVal);
    var prevStr = fmt(prevVal);
    var prefix = prevMeta.label + '（' + prevMeta.rangeText + '）：';
    var cls = 'kpi-delta tabular-nums ';

    if (prevVal === 0 && currVal > 0) {
      el.innerHTML = DELTA_SVG_NEW + '<span>新增</span>';
      el.className = cls + 'is-new';
      el.title = prefix + '上期为 0，本期 ' + currStr;
      el.hidden = false;
      return;
    }

    var pct = ((currVal - prevVal) / prevVal) * 100;
    var absPct = Math.abs(pct);
    var signedPct = (pct >= 0 ? '+' : '') + pct.toFixed(1) + '%';
    var multNote = '';
    if (absPct < 0.05) {
      el.innerHTML = DELTA_SVG_FLAT + '<span>0.0%</span>';
      el.className = cls + 'is-flat';
    } else if (pct >= 1000) {
      var mult = currVal / prevVal;
      var multStr = (mult >= 100 ? String(Math.round(mult)) : mult.toFixed(1)) + '×';
      el.innerHTML = DELTA_SVG_UP + '<span>' + multStr + '</span>';
      el.className = cls + 'is-up';
      multNote = '，' + (mult >= 100 ? String(Math.round(mult)) : mult.toFixed(1)) + ' 倍';
    } else if (pct > 0) {
      el.innerHTML = DELTA_SVG_UP + '<span>' + absPct.toFixed(1) + '%</span>';
      el.className = cls + 'is-up';
    } else {
      el.innerHTML = DELTA_SVG_DOWN + '<span>' + absPct.toFixed(1) + '%</span>';
      el.className = cls + 'is-down';
    }
    el.title = prefix + prevStr + ' → ' + currStr + '（' + signedPct + multNote + '）';
    el.hidden = false;
  }

  function setRateDeltaBadge(el, currRate, prevRate, currNonOut, prevNonOut, prevMeta) {
    if (!el) return;
    if (!prevMeta || !(currNonOut > 0) || !(prevNonOut > 0)) {
      el.hidden = true;
      el.innerHTML = '';
      el.title = '';
      el.className = 'kpi-delta tabular-nums';
      return;
    }
    var currPct = currRate * 100;
    var prevPct = prevRate * 100;
    var diffPt = currPct - prevPct;
    var absPt = Math.abs(diffPt);
    var signedPt = (diffPt >= 0 ? '+' : '') + diffPt.toFixed(1) + ' 个百分点';
    var cls = 'kpi-delta tabular-nums ';
    if (absPt < 0.05) {
      el.innerHTML = DELTA_SVG_FLAT + '<span>0.0 pt</span>';
      el.className = cls + 'is-flat';
    } else if (diffPt > 0) {
      el.innerHTML = DELTA_SVG_UP + '<span>' + absPt.toFixed(1) + ' pt</span>';
      el.className = cls + 'is-up';
    } else {
      el.innerHTML = DELTA_SVG_DOWN + '<span>' + absPt.toFixed(1) + ' pt</span>';
      el.className = cls + 'is-down';
    }
    el.title = prevMeta.label + '（' + prevMeta.rangeText + '）：' + prevPct.toFixed(1) + '% → ' + currPct.toFixed(1) + '%（' + signedPt + '）';
    el.hidden = false;
  }

  function renderRequestsSubKpi(agg) {
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var perDay = agg.activeDays > 0 ? agg.reqCount / agg.activeDays : 0;
    var perConv = agg.rootConvCount > 0 ? agg.reqCount / agg.rootConvCount : 0;
    if (agg.intraday) {
      var slotUnit = agg.intraday.bucketMin < 60 ? ('每 ' + agg.intraday.bucketMin + ' 分钟') : '小时';
      setSubText(
        dom.kpiSubRequests,
        '活跃 ' + agg.intraday.activeSlots + ' 个时段 · 每会话 ' + fmtCompact(Math.round(perConv)) + ' 次',
        '活跃 ' + agg.intraday.activeSlots + ' 个' + slotUnit + '时段；每个主会话平均 ' + fmtFull(Math.round(perConv)) + ' 次请求'
      );
      return;
    }
    if (agg.activeDays <= 1) {
      setSubText(
        dom.kpiSubRequests,
        '活跃 ' + agg.activeHours + ' 个时段 · 每会话 ' + fmtCompact(Math.round(perConv)) + ' 次',
        '活跃 ' + agg.activeHours + ' 个小时时段；每个主会话平均 ' + fmtFull(Math.round(perConv)) + ' 次请求'
      );
      return;
    }
    setSubText(
      dom.kpiSubRequests,
      '日均 ' + fmtCompact(Math.round(perDay)) + ' 次 · 每会话 ' + fmtCompact(Math.round(perConv)) + ' 次',
      '活跃 ' + fmtFull(agg.activeDays) + ' 天，日均 ' + fmtFull(Math.round(perDay)) + ' 次；每个主会话平均 ' + fmtFull(Math.round(perConv)) + ' 次请求'
    );
  }

  function formatTtft(seconds) {
    if (!(seconds > 0)) return '—';
    if (seconds < 0.001) return '<1 ms';
    return seconds < 1 ? Math.round(seconds * 1000) + ' ms' : seconds.toFixed(2) + ' s';
  }

  function renderTtftCard(agg, prev) {
    if (!dom.kpiValTtft) return;
    var count = agg.ttftSamples || 0;
    var valid = count > 0 && agg.ttftP50 > 0;
    dom.kpiValTtft.textContent = valid ? formatTtft(agg.ttftP50) : '—';
    setSubText(dom.kpiSubTtft, valid
      ? 'P90 ' + formatTtft(agg.ttftP90) + ' · ' + App.fmtFull(count) + ' 次'
      : '暂无首 Token 计时');
    dom.kpiValTtft.title = valid && agg.reqCount > 0
      ? '首 Token 延迟中位数 · 计时覆盖 ' + (count / agg.reqCount * 100).toFixed(1) + '%'
      : '暂无首 Token 计时';

    if (valid && prev && prev.ttftP50 !== null && prev.ttftP50 !== undefined && prev.ttftP50 > 0) {
      setVolumeDeltaBadge(dom.kpiDeltaTtft, agg.ttftP50, prev.ttftP50, prev, formatTtft);
    } else if (dom.kpiDeltaTtft) {
      dom.kpiDeltaTtft.hidden = true;
      dom.kpiDeltaTtft.innerHTML = '';
      dom.kpiDeltaTtft.title = '';
      dom.kpiDeltaTtft.className = 'kpi-delta tabular-nums';
    }
  }

  function renderSpeedKpiCard(agg, prev) {
    if (!dom.kpiValSpeed) return;
    var fmtFull = App.fmtFull;
    var fmtSpeed = App.fmtSpeed;
    var fmtSpeedNum = App.fmtSpeedNum;
    var hasSpeed = (agg.speedSampleCount || 0) > 0 && agg.speedWeighted !== null && agg.speedWeighted !== undefined && isFinite(agg.speedWeighted);

    if (hasSpeed) dom.kpiValSpeed.innerHTML = App.escapeHtml(fmtSpeedNum(agg.speedWeighted)) + '<span class="kpi-unit">tok/s</span>';
    else dom.kpiValSpeed.textContent = '—';

    dom.kpiValSpeed.title = hasSpeed
      ? ('加权平均输出速度 ' + fmtSpeed(agg.speedWeighted) + '（有效输出 ' + fmtFull(agg.speedValidOutSum) + ' / 总耗时 ' + App.fmtDuration(agg.speedValidDurSum) + '）')
      : '当前筛选范围无有效输出速度样本';


    if (hasSpeed && prev && prev.speedWeighted !== null && prev.speedWeighted !== undefined && prev.speedWeighted > 0) {
      setVolumeDeltaBadge(dom.kpiDeltaSpeed, agg.speedWeighted, prev.speedWeighted, prev, fmtSpeed);
    } else if (dom.kpiDeltaSpeed) {
      dom.kpiDeltaSpeed.hidden = true;
      dom.kpiDeltaSpeed.innerHTML = '';
      dom.kpiDeltaSpeed.title = '';
      dom.kpiDeltaSpeed.className = 'kpi-delta tabular-nums';
    }

    if (dom.kpiSubSpeed) {
      var covTxt = (agg.reqCount > 0 && isFinite(agg.speedCoverage)) ? (agg.speedCoverage.toFixed(0) + '%') : '0%';
      setSubText(
        dom.kpiSubSpeed,
        hasSpeed ? ('中位 ' + fmtSpeedNum(agg.speedP50) + ' · P90 ' + fmtSpeedNum(agg.speedP90)) : '暂无有效速度样本',
        hasSpeed
          ? ('中位数 ' + fmtSpeed(agg.speedP50) + ' · P90 ' + fmtSpeed(agg.speedP90) + ' · 覆盖 ' + covTxt + '（' + fmtFull(agg.speedSampleCount) + ' / ' + fmtFull(agg.reqCount) + '）')
          : '当前筛选范围暂无 dur > 0 的有效速度样本'
      );
    }
  }

  function renderBreakdownKpiCards(agg, prev, fmtTok) {
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var pctStr = App.pctStr;

    if (dom.tokenTrack) {
      dom.tokenTrack.innerHTML = [agg.totalInput, agg.totalCache, agg.totalOutput].map(function (amount) {
        var share = agg.totalTokens > 0 ? amount / agg.totalTokens * 100 : 0;
        return '<i style="width:' + share.toFixed(4) + '%"></i>';
      }).join('');
    }
    setDualMetric(dom.kpiValInput, dom.kpiExactInput, agg.totalInput);
    setVolumeDeltaBadge(dom.kpiDeltaInput, agg.totalInput, prev ? prev.totalInput : 0, prev, fmtTok);
    setSubText(dom.kpiSubInput, '占总量 ' + pctStr(agg.totalInput, agg.totalTokens));
    setDualMetric(dom.kpiValCache, dom.kpiExactCache, agg.totalCache);
    setVolumeDeltaBadge(dom.kpiDeltaCache, agg.totalCache, prev ? prev.totalCache : 0, prev, fmtTok);
    setSubText(dom.kpiSubCache, '占总量 ' + pctStr(agg.totalCache, agg.totalTokens));
    setDualMetric(dom.kpiValOutput, dom.kpiExactOutput, agg.totalOutput);
    setVolumeDeltaBadge(dom.kpiDeltaOutput, agg.totalOutput, prev ? prev.totalOutput : 0, prev, fmtTok);
    setSubText(dom.kpiSubOutput, '占总量 ' + pctStr(agg.totalOutput, agg.totalTokens));

    var avgRounded = Math.round(agg.avgPerReq);
    var avgOut = agg.reqCount > 0 ? Math.round(agg.totalOutput / agg.reqCount) : 0;
    setDualMetric(dom.kpiValAvg, dom.kpiExactAvg, avgRounded);
    setVolumeDeltaBadge(dom.kpiDeltaAvg, agg.avgPerReq, prev ? prev.avgPerReq : 0, prev, fmtTok);
    setSubText(dom.kpiSubAvg, '其中输出均值 ' + fmtCompact(avgOut), '每请求平均输出 ' + fmtFull(avgOut) + ' Token（总 Token / 请求次数 = ' + fmtFull(avgRounded) + '）');
  }

  function renderKpis(agg) {
    var prev = agg.prev || null;
    var fmtCompact = App.fmtCompact;
    var fmtFull = App.fmtFull;
    var pctStr = App.pctStr;
    var fmtCount = function (n) { return fmtFull(Math.round(n)); };
    var fmtTok = function (n) {
      var p = App.dualParts(Math.round(n));
      return p.same ? p.full : (p.compact + ' (' + p.full + ')');
    };

    setDualMetric(dom.kpiValTotal, dom.kpiExactTotal, agg.totalTokens);
    setVolumeDeltaBadge(dom.kpiDeltaTotal, agg.totalTokens, prev ? prev.totalTokens : 0, prev, fmtTok);
    setSubText(dom.kpiSubTotal, agg.rootConvCount
      ? '每会话平均 ' + fmtCompact(Math.round(agg.totalTokens / agg.rootConvCount)) + ' Token'
      : '暂无会话');
    dom.kpiSubTotal.title = 'Token 构成：输入 ' + fmtFull(agg.totalInput) + ' · 缓存读取 ' + fmtFull(agg.totalCache) + ' · 输出 ' + fmtFull(agg.totalOutput);

    setDualMetric(dom.kpiValRequests, dom.kpiExactRequests, agg.reqCount);
    setVolumeDeltaBadge(dom.kpiDeltaRequests, agg.reqCount, prev ? prev.reqCount : 0, prev, fmtCount);
    renderRequestsSubKpi(agg);

    setDualMetric(dom.kpiValConversations, dom.kpiExactConversations, agg.rootConvCount, '主会话数（子代理已合并）');
    setVolumeDeltaBadge(dom.kpiDeltaConversations, agg.rootConvCount, prev ? prev.mainConvs : 0, prev, fmtCount);
    setSubText(
      dom.kpiSubConversations,
      agg.includedSubCount > 0 ? '已合并 ' + fmtFull(agg.includedSubCount) + ' 个子代理会话' : '主会话 · 无子代理',
      '按主会话统计：' + fmtFull(agg.rootConvCount) + ' 个（含孤立子代理），另有 ' + fmtFull(agg.includedSubCount) + ' 个子代理的用量已合并到其主会话'
    );

    var rateText = (agg.cacheRate * 100).toFixed(1) + '%';
    dom.kpiValCacheRate.textContent = rateText;
    dom.kpiValCacheRate.title = '缓存读取 ÷（输入 + 缓存读取）= ' + rateText;
    setRateDeltaBadge(dom.kpiDeltaCacheRate, agg.cacheRate, prev ? prev.cacheRate : 0, agg.totalInput + agg.totalCache, prev ? (prev.totalInput + prev.totalCache) : 0, prev);
    setSubText(
      dom.kpiSubCacheRate,
      '命中 ' + fmtCompact(agg.totalCache) + ' / ' + fmtCompact(agg.totalInput + agg.totalCache),
      '缓存读取 ' + fmtFull(agg.totalCache) + ' / (输入 + 缓存读取) ' + fmtFull(agg.totalInput + agg.totalCache)
    );

    renderBreakdownKpiCards(agg, prev, fmtTok);
    renderSpeedKpiCard(agg, prev);
    renderTtftCard(agg, prev);
    syncKpiTooltips();
  }

  App.setDualMetric = setDualMetric;
  App.formatTtft = formatTtft;
  App.setSubText = setSubText;
  App.DELTA_SVG_UP = DELTA_SVG_UP;
  App.DELTA_SVG_DOWN = DELTA_SVG_DOWN;
  App.DELTA_SVG_FLAT = DELTA_SVG_FLAT;
  App.DELTA_SVG_NEW = DELTA_SVG_NEW;
  App.setVolumeDeltaBadge = setVolumeDeltaBadge;
  App.setRateDeltaBadge = setRateDeltaBadge;
  App.renderKpis = renderKpis;
})(typeof window !== 'undefined' ? window : globalThis);

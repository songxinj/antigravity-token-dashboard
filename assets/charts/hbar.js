/* Antigravity Token Dashboard - Horizontal Ranked Bar Chart Orchestrator */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var safeColor = H.safeColor;
  var fmt = H.fmt;
  var fmtFull = H.fmtFull;
  var getActivePalette = H.getActivePalette;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var hideTooltip = H.hideTooltip;
  var isTokenUnit = H.isTokenUnit;
  var formatTooltipValue = H.formatTooltipValue;
  var compactFormatter = H.compactFormatter;
  var emptyMessage = H.emptyMessage;
  var addTipRow = H.addTipRow;
  var addTipTitle = H.addTipTitle;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var estimateTextWidth = H.estimateTextWidth;
  var bindHover = H.bindHover;
  var makeClickable = H.makeClickable;
  var hasActiveKey = H.hasActiveKey;

  function normalizeHBarItems(rawItems, useActiveKey, activeKey) {
    var items = [];
    var maxVal = 0;
    var activeIdx = -1;
    for (var i = 0; i < rawItems.length; i++) {
      var it = rawItems[i] || {};
      var val = Math.max(0, safeNumber(it.value));
      if (val > maxVal) maxVal = val;
      if (useActiveKey && activeIdx < 0 && it.key !== undefined && it.key === activeKey) {
        activeIdx = items.length;
      }
      items.push({
        name: String(it.name || '(未命名)'),
        value: val,
        sub: it.sub ? String(it.sub) : '',
        share: it.share ? String(it.share) : '',
        raw: rawItems[i]
      });
    }
    return { items: items, maxVal: maxVal, activeIdx: activeIdx };
  }

  function measureHBarRightCols(items, topFmt, dualValue, dualIsCount) {
    var valTexts = new Array(items.length);
    var exactTexts = new Array(items.length);
    var anyExact = false;
    var anyShare = false;
    var maxTopValW = 0;
    var maxSubValW = 0;
    var topFs = dualValue ? 12.5 : 12;

    for (var vi = 0; vi < items.length; vi++) {
      var vt = String(topFmt(items[vi].value));
      valTexts[vi] = vt;
      var ex = (dualIsCount && fmtFull(items[vi].value) !== vt) ? fmtFull(items[vi].value) : '';
      exactTexts[vi] = ex;
      if (ex) anyExact = true;
      if (items[vi].share) anyShare = true;
      var vw = Math.ceil(estimateTextWidth(vt, topFs) * 1.12) + 14;
      if (vw > maxTopValW) maxTopValW = vw;
      if (ex) {
        var ew = Math.ceil(estimateTextWidth(ex, 11) * 1.1) + 14;
        if (ew > maxSubValW) maxSubValW = ew;
      }
    }
    return {
      valTexts: valTexts,
      exactTexts: exactTexts,
      stackedRow: dualValue && (anyExact || anyShare),
      maxTopValW: maxTopValW,
      maxSubValW: maxSubValW
    };
  }

  function bindHBarRowEvents(cfg, rowIdx, dItem, bgEl, rowEl, rowActive) {
    function restore() {
      bgEl.setAttribute('opacity', rowActive ? '1' : '0');
      rowEl.style.opacity = cfg.activeIdx < 0 || rowActive ? '1' : '0.6';
    }
    function highlight() {
      bgEl.setAttribute('opacity', '1');
      rowEl.style.opacity = '1';
    }
    restore();
    bindHover(
      rowEl, cfg.svg, cfg.tokens, highlight,
      function (tip) {
        addTipTitle(tip, '#' + (rowIdx + cfg.rankStart) + ' ' + dItem.name, dItem.sub, cfg.tokens.muted);
        addTipRow(tip, cfg.tipMetricLabel, formatTooltipValue(dItem.value, cfg.rawFormatOpt, cfg.unit, cfg.tooltipFormatOpt), cfg.accentColor);
        if (dItem.share) addTipRow(tip, '占比', dItem.share);
      },
      restore,
      cfg.onItemClick ? 'pointer' : 'default'
    );
    if (!cfg.onItemClick) return;
    var aria = '#' + (rowIdx + cfg.rankStart) + ' ' + dItem.name + ' ' +
      formatTooltipValue(dItem.value, cfg.rawFormatOpt, cfg.unit, cfg.tooltipFormatOpt);
    makeClickable(rowEl, function () {
      hideTooltip();
      cfg.onItemClick(dItem.raw, rowIdx);
    }, aria, rowActive, true);
    rowEl.addEventListener('focus', highlight);
    rowEl.addEventListener('blur', restore);
  }

  function buildHBarContexts(svg, tokens, opts, norm, measured, vbW) {
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var sharedMax = opts && Number(opts.maxValue) > 0 ? Number(opts.maxValue) : 0;
    var maxVal = sharedMax > norm.maxVal ? sharedMax : norm.maxVal;
    var rankStart = opts && Number(opts.rankStart) > 0 ? Math.floor(Number(opts.rankStart)) : 1;
    var padX = 8;
    var trackW = Math.max(60, vbW - padX * 2);
    var defaultColor = getActivePalette(tokens)[0];
    var accentColor = opts && opts.color ? safeColor(opts.color, defaultColor) : defaultColor;
    var maxRankStr = String(norm.items.length + rankStart - 1);

    return {
      rankStart: rankStart,
      accentColor: accentColor,
      hoverBg: tokens.light ? 'rgba(24, 24, 27, 0.032)' : 'rgba(255, 255, 255, 0.045)',
      activeBg: tokens.light ? 'rgba(108, 92, 231, 0.08)' : 'rgba(165, 139, 249, 0.13)',
      rowCtx: {
        tokens: tokens, vbW: vbW, padX: padX, trackW: trackW, maxVal: maxVal,
        accentColor: accentColor,
        trackBg: tokens.light ? 'rgba(24, 24, 27, 0.05)' : 'rgba(255, 255, 255, 0.08)',
        availLeftW: Math.max(0, trackW - measured.maxTopValW),
        maxTopValW: measured.maxTopValW,
        maxSubValW: measured.maxSubValW,
        rankColW: measured.stackedRow ? Math.max(20, Math.ceil(estimateTextWidth(maxRankStr, 11.5) * 1.1) + 10) : 0
      },
      evtCfg: {
        svg: svg, tokens: tokens, activeIdx: norm.activeIdx, rankStart: rankStart, accentColor: accentColor,
        rawFormatOpt: rawFormatOpt, tooltipFormatOpt: tooltipFormatOpt, unit: unit,
        onItemClick: opts && typeof opts.onItemClick === 'function' ? opts.onItemClick : null,
        tipMetricLabel: opts && typeof opts.metricLabel === 'string' && opts.metricLabel
          ? opts.metricLabel
          : ((isTokenUnit(unit) || !rawFormatOpt || rawFormatOpt === fmt || rawFormatOpt === fmtFull) ? 'Token 用量' : '数值')
      }
    };
  }

  function hBar(el, opts) {
    var vbW = resolveWidth(el, opts, 560, 280);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rawItems = opts && Array.isArray(opts.items) ? opts.items : [];
    var useActiveKey = hasActiveKey(opts);
    var norm = normalizeHBarItems(rawItems, useActiveKey, useActiveKey ? opts.activeKey : null);
    if (!norm.items.length || norm.maxVal <= 0) {
      renderEmpty(el, tokens, vbW, 200, emptyMessage(opts));
      return;
    }

    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var dualValue = Boolean(opts && opts.dualValue === true);
    var topFmt = dualValue ? compactFormatter(rawFormatOpt) : (rawFormatOpt || fmt);
    var measured = measureHBarRightCols(norm.items, topFmt, dualValue, dualValue && topFmt === fmt);

    var rowH = measured.stackedRow ? 54 : 38;
    var padT = 4;
    var svg = createResponsiveSvg(vbW, padT + norm.items.length * rowH + 4);
    var ctx = buildHBarContexts(svg, tokens, opts, norm, measured, vbW);

    for (var r = 0; r < norm.items.length; r++) {
      var y = padT + r * rowH;
      var isActive = r === norm.activeIdx;
      var rowG = createSvgEl('g');
      rowG.style.transition = 'opacity 0.15s ease';
      var bg = createSvgEl('rect', {
        x: 1, y: y + 1, width: vbW - 2, height: rowH - 4, rx: 8,
        fill: isActive ? ctx.activeBg : ctx.hoverBg, stroke: isActive ? ctx.accentColor : null,
        'stroke-opacity': isActive ? '0.45' : null, 'stroke-width': isActive ? '1' : null,
        opacity: isActive ? '1' : '0'
      });
      rowG.appendChild(bg);

      if (measured.stackedRow) {
        H.renderStackedHBarRow(rowG, ctx.rowCtx, norm.items[r], measured.valTexts[r], measured.exactTexts[r], y, r + ctx.rankStart, isActive);
      } else {
        H.renderCompactHBarRow(rowG, ctx.rowCtx, norm.items[r], measured.valTexts[r], y, r + ctx.rankStart, isActive);
      }
      svg.appendChild(rowG);
      bindHBarRowEvents(ctx.evtCfg, r, norm.items[r], bg, rowG, isActive);
    }

    el.appendChild(svg);
  }

  Charts.hBar = hBar;
})(typeof window !== 'undefined' ? window : globalThis);

/* Antigravity Token Dashboard - Stacked Bar Chart */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var safeColor = H.safeColor;
  var fmt = H.fmt;
  var getActivePalette = H.getActivePalette;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var formatTooltipValue = H.formatTooltipValue;
  var emptyMessage = H.emptyMessage;
  var addTipRow = H.addTipRow;
  var addTipTitle = H.addTipTitle;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var estimateTextWidth = H.estimateTextWidth;
  var niceScale = H.niceScale;
  var computeLeftPad = H.computeLeftPad;
  var attachPlotHover = H.attachPlotHover;
  var drawGridAndYAxis = H.drawGridAndYAxis;
  var drawXAxisLabels = H.drawXAxisLabels;
  var drawTopLegend = H.drawTopLegend;
  var bindSeriesLegendHover = H.bindSeriesLegendHover;
  var roundedTopRectPath = H.roundedTopRectPath;

  function stackedBar(el, opts) {
    var vbW = resolveWidth(el, opts, 660, 320);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var labels = opts && Array.isArray(opts.labels) ? opts.labels : [];
    var tooltipLabels = opts && Array.isArray(opts.tooltipLabels) && opts.tooltipLabels.length === labels.length
      ? opts.tooltipLabels
      : labels;
    var rawSeries = opts && Array.isArray(opts.series) ? opts.series : [];
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var formatFn = rawFormatOpt || fmt;
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var integerTicks = Boolean(opts && opts.integerTicks);
    var hideLegend = Boolean(opts && opts.hideLegend);
    var showSparseLabels = Boolean(opts && opts.showSparseLabels);
    var showZeroTicks = Boolean(opts && opts.showZeroTicks);
    var ensureLastTick = Boolean(opts && opts.ensureLastTick);
    var palette = getActivePalette(tokens);

    var vbH = opts && Number(opts.height) > 100 ? Math.round(Number(opts.height)) : 280;

    if (!labels.length || !rawSeries.length) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var n = labels.length;
    var series = [];
    var colTotals = new Array(n);
    for (var c = 0; c < n; c++) colTotals[c] = 0;

    var grandTotal = 0;
    for (var s = 0; s < rawSeries.length; s++) {
      var item = rawSeries[s] || {};
      var vals = new Array(n);
      for (var i = 0; i < n; i++) {
        var v = Math.max(0, safeNumber(item.values && item.values[i]));
        vals[i] = v;
        colTotals[i] += v;
        grandTotal += v;
      }
      series.push({
        name: String(item.name || ('序列 ' + (s + 1))),
        color: safeColor(item.color, palette[s % palette.length]),
        values: vals
      });
    }

    if (grandTotal <= 0) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var maxCol = 0;
    var nonZeroCount = 0;
    for (var m = 0; m < n; m++) {
      if (colTotals[m] > 0) nonZeroCount += 1;
      if (colTotals[m] > maxCol) maxCol = colTotals[m];
    }

    var drawValueTags = showSparseLabels && nonZeroCount >= 1 && nonZeroCount <= 6;
    var scale = niceScale(maxCol, 4, integerTicks);
    var padR = 14;
    var padL = computeLeftPad(scale, formatFn, vbW, padR);
    var padB = 30;

    var svg = createResponsiveSvg(vbW, vbH);
    var seriesGroups = null;
    var padT;
    if (hideLegend) {
      padT = drawValueTags ? 24 : 14;
    } else {
      var legendInfo = drawTopLegend(svg, tokens, series, padL, vbW, padR);
      seriesGroups = legendInfo.groups;
      padT = legendInfo.legendY > 14 ? legendInfo.legendY + 22 : 38;
      if (drawValueTags) padT = Math.max(padT, 44);
    }
    var plotW = Math.max(40, vbW - padL - padR);
    var plotH = Math.max(40, vbH - padT - padB);

    drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn);

    var step = plotW / n;
    var barW = step < 2.2
      ? Math.min(step, Math.max(0.75, step * 0.78))
      : Math.max(2, Math.min(34, step * 0.64));
    var bandW = Math.max(step, 3);

    var highlightBand = createSvgEl('rect', {
      x: 0,
      y: padT,
      width: bandW.toFixed(1),
      height: plotH,
      fill: tokens.light ? 'rgba(24, 24, 27, 0.05)' : 'rgba(255, 255, 255, 0.065)',
      rx: step >= 6 ? 4 : 1,
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(highlightBand);

    // One <g> per series: legend hover toggles opacity on O(series) groups instead of O(rects)
    var seriesLayers = new Array(series.length);
    for (var sl = 0; sl < series.length; sl++) {
      var layer = createSvgEl('g', { 'data-series': sl });
      layer.style.transition = 'opacity 0.15s ease';
      svg.appendChild(layer);
      seriesLayers[sl] = layer;
      if (seriesGroups) seriesGroups[sl].els.push(layer);
    }

    var zeroLayer = showZeroTicks && step >= 8 ? createSvgEl('g', { 'pointer-events': 'none' }) : null;
    if (zeroLayer) svg.appendChild(zeroLayer);
    var tagLayer = drawValueTags ? createSvgEl('g', { 'pointer-events': 'none' }) : null;
    if (tagLayer) svg.appendChild(tagLayer);

    var yBase = padT + plotH;
    var yBaseRounded = Number(yBase.toFixed(2));
    var padTRounded = Number(padT.toFixed(2));
    var zeroTickW = Math.max(6, Math.min(barW, 18));
    var tagCandidates = [];

    for (var col = 0; col < n; col++) {
      var cx = padL + (col + 0.5) * step;
      var bx = cx - barW / 2;
      var posSegs = [];
      for (var si = 0; si < series.length; si++) {
        var val = series[si].values[col];
        if (val > 0) {
          posSegs.push({ si: si, val: val, h: 0 });
        }
      }
      if (!posSegs.length) {
        if (zeroLayer) {
          zeroLayer.appendChild(createSvgEl('rect', {
            x: (cx - zeroTickW / 2).toFixed(1),
            y: (yBaseRounded - 2).toFixed(2),
            width: zeroTickW.toFixed(1),
            height: '2',
            rx: '1',
            fill: tokens.grid,
            opacity: tokens.light ? '0.9' : '0.75'
          }));
        }
        continue;
      }

      // 严格在单柱真实 Y 轴总高 targetColH 内分配段间隙与最小段高，确保堆叠柱顶永不超过真实刻度线
      var trueTotalH = Math.min(plotH, (colTotals[col] / scale.max) * plotH);
      var targetColH = Math.max(Math.min(plotH, 1.5), trueTotalH);
      var targetTopY = Number(Math.max(padTRounded, yBaseRounded - targetColH).toFixed(2));
      var gapCount = posSegs.length - 1;
      var segGap = (barW >= 4 && gapCount > 0) ? 1.5 : 0;
      if (segGap > 0) {
        if (targetColH <= posSegs.length * 1.5) {
          segGap = 0;
        } else {
          var maxGapByShare = (targetColH * 0.25) / gapCount;
          var maxGapByFloor = Math.max(0, (targetColH - posSegs.length) / gapCount);
          segGap = Math.min(segGap, maxGapByShare, maxGapByFloor);
        }
      }
      var totalGap = segGap * gapCount;
      var availSegH = Math.max(0.5, targetColH - totalGap);
      var minSegH = Math.min(1.5, availSegH / posSegs.length);
      var colValTotal = colTotals[col];
      var sumH = 0;
      for (var pi = 0; pi < posSegs.length; pi++) {
        var segH = colValTotal > 0 ? (posSegs[pi].val / colValTotal) * availSegH : 0;
        if (segH < minSegH) {
          segH = minSegH;
        }
        posSegs[pi].h = segH;
        sumH += segH;
      }

      if (sumH > availSegH + 1e-6) {
        var excess = sumH - availSegH;
        var slack = sumH - posSegs.length * minSegH;
        if (slack > 1e-6) {
          var shrinkFactor = Math.max(0, 1 - excess / slack);
          for (var ci = 0; ci < posSegs.length; ci++) {
            posSegs[ci].h = minSegH + (posSegs[ci].h - minSegH) * shrinkFactor;
          }
        } else {
          var compressRatio = availSegH / sumH;
          for (var cr = 0; cr < posSegs.length; cr++) {
            posSegs[cr].h *= compressRatio;
          }
        }
      }

      var cursorY = yBaseRounded;
      var colTopY = yBaseRounded;
      for (var j = 0; j < posSegs.length; j++) {
        var seg = posSegs[j];
        var isTopSeg = j === posSegs.length - 1;
        if (j > 0 && segGap > 0) {
          cursorY = Number(Math.max(targetTopY, cursorY - segGap).toFixed(2));
        }
        var rawTop = isTopSeg ? targetTopY : Math.max(targetTopY, cursorY - seg.h);
        var yTop = Number(Math.min(cursorY, rawTop).toFixed(2));
        var rectH = Number((cursorY - yTop).toFixed(2));
        if (rectH <= 0) continue;

        if (isTopSeg && barW >= 4 && rectH >= 2) {
          var topRad = Math.min(4, barW / 2, rectH);
          seriesLayers[seg.si].appendChild(createSvgEl('path', {
            d: roundedTopRectPath(bx, yTop, barW, rectH, topRad),
            fill: series[seg.si].color
          }));
        } else {
          seriesLayers[seg.si].appendChild(createSvgEl('rect', {
            x: bx.toFixed(1),
            y: yTop.toFixed(2),
            width: barW.toFixed(1),
            height: rectH.toFixed(2),
            fill: series[seg.si].color
          }));
        }
        cursorY = yTop;
        colTopY = yTop;
      }

      if (tagLayer && colTotals[col] > 0) {
        var tagStr = String(formatFn(colTotals[col]));
        var tagW = estimateTextWidth(tagStr, 10.5) * 1.1;
        var tagX = Math.max(padL + tagW / 2, Math.min(padL + plotW - tagW / 2, cx));
        tagCandidates.push({
          val: colTotals[col],
          col: col,
          str: tagStr,
          x: tagX,
          y: Math.max(10, colTopY - 6),
          left: tagX - tagW / 2,
          right: tagX + tagW / 2
        });
      }
    }

    // 稀疏柱值标签按数值降序贪心排布，确保相邻柱子碰撞时优先保留峰值
    if (tagLayer && tagCandidates.length) {
      tagCandidates.sort(function (a, b) { return b.val - a.val || a.col - b.col; });
      var placedTags = [];
      for (var ti = 0; ti < tagCandidates.length; ti++) {
        var tc = tagCandidates[ti];
        var overlaps = false;
        for (var pj = 0; pj < placedTags.length; pj++) {
          var pt = placedTags[pj];
          if (tc.left < pt.right + 6 && tc.right + 6 > pt.left) {
            overlaps = true;
            break;
          }
        }
        if (overlaps) continue;
        placedTags.push(tc);
        tagLayer.appendChild(createSvgEl('text', {
          x: tc.x.toFixed(1),
          y: tc.y.toFixed(1),
          'text-anchor': 'middle',
          'dominant-baseline': 'auto',
          fill: tokens.numSub || tokens.muted,
          'font-size': '10.5',
          'font-weight': '600',
          'font-family': 'inherit',
          style: 'font-variant-numeric: tabular-nums'
        }, tc.str));
      }
    }

    attachPlotHover(
      svg,
      vbW,
      vbH,
      function (svgX, svgY) {
        if (svgX < padL || svgX > padL + plotW || svgY < padT || svgY > padT + plotH) return -1;
        return Math.min(n - 1, Math.max(0, Math.floor((svgX - padL) / step)));
      },
      function (idx) {
        if (idx < 0) {
          highlightBand.setAttribute('opacity', '0');
        } else {
          var bandX = step >= 3
            ? (padL + idx * step)
            : (padL + (idx + 0.5) * step - bandW / 2);
          highlightBand.setAttribute('x', bandX.toFixed(1));
          highlightBand.setAttribute('opacity', '1');
        }
      },
      function (tip, colIdx) {
        addTipTitle(tip, tooltipLabels[colIdx]);
        for (var sIdx = 0; sIdx < series.length; sIdx++) {
          addTipRow(
            tip,
            series[sIdx].name,
            formatTooltipValue(series[sIdx].values[colIdx], rawFormatOpt, unit, tooltipFormatOpt),
            series[sIdx].color
          );
        }
        var sep = document.createElement('div');
        sep.style.height = '1px';
        sep.style.margin = '5px 0';
        sep.style.background = tokens.grid;
        tip.appendChild(sep);
        addTipRow(tip, '合计', formatTooltipValue(colTotals[colIdx], rawFormatOpt, unit, tooltipFormatOpt), null, true);
      },
      tokens
    );

    if (seriesGroups) bindSeriesLegendHover(seriesGroups);
    drawXAxisLabels(svg, tokens, labels, padL, padT + plotH + 9, step, plotW, false, ensureLastTick);
    el.appendChild(svg);
  }

  Charts.stackedBar = stackedBar;
})(typeof window !== 'undefined' ? window : globalThis);

/* Antigravity Token Dashboard - Stacked Bar Column Geometry & Sparse Value Tag Helpers */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var safeColor = H.safeColor;
  var createSvgEl = H.createSvgEl;
  var estimateTextWidth = H.estimateTextWidth;
  var roundedTopRectPath = H.roundedTopRectPath;

  function normalizeStackedSeries(rawSeries, n, palette) {
    var series = [];
    var colTotals = new Array(n).fill(0);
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
    return { series: series, colTotals: colTotals, grandTotal: grandTotal };
  }

  function allocateColumnSegmentHeights(posSegs, colValTotal, targetColH, barW) {
    var gapCount = posSegs.length - 1;
    var segGap = (barW >= 4 && gapCount > 0) ? 1.5 : 0;
    if (segGap > 0) {
      if (targetColH <= posSegs.length * 1.5) {
        segGap = 0;
      } else {
        segGap = Math.min(segGap, (targetColH * 0.25) / gapCount, Math.max(0, (targetColH - posSegs.length) / gapCount));
      }
    }
    var availSegH = Math.max(0.5, targetColH - segGap * gapCount);
    var minSegH = Math.min(1.5, availSegH / posSegs.length);
    var sumH = 0;
    for (var pi = 0; pi < posSegs.length; pi++) {
      var segH = colValTotal > 0 ? (posSegs[pi].val / colValTotal) * availSegH : 0;
      posSegs[pi].h = segH < minSegH ? minSegH : segH;
      sumH += posSegs[pi].h;
    }
    if (sumH > availSegH + 1e-6) {
      var slack = sumH - posSegs.length * minSegH;
      if (slack > 1e-6) {
        var shrinkFactor = Math.max(0, 1 - (sumH - availSegH) / slack);
        for (var ci = 0; ci < posSegs.length; ci++) {
          posSegs[ci].h = minSegH + (posSegs[ci].h - minSegH) * shrinkFactor;
        }
      } else {
        var compressRatio = availSegH / sumH;
        for (var cr = 0; cr < posSegs.length; cr++) posSegs[cr].h *= compressRatio;
      }
    }
    return segGap;
  }

  function appendStackedSegmentEl(layer, bx, yTop, barW, rectH, color, isTopSeg) {
    if (isTopSeg && barW >= 4 && rectH >= 2) {
      layer.appendChild(createSvgEl('path', {
        d: roundedTopRectPath(bx, yTop, barW, rectH, Math.min(4, barW / 2, rectH)),
        fill: color
      }));
      return;
    }
    layer.appendChild(createSvgEl('rect', {
      x: bx.toFixed(1), y: yTop.toFixed(2), width: barW.toFixed(1), height: rectH.toFixed(2), fill: color
    }));
  }

  function paintStackedColumn(ctx, col) {
    var cx = ctx.padL + (col + 0.5) * ctx.step;
    var bx = cx - ctx.barW / 2;
    var posSegs = [];
    for (var si = 0; si < ctx.series.length; si++) {
      var val = ctx.series[si].values[col];
      if (val > 0) posSegs.push({ si: si, val: val, h: 0 });
    }
    if (!posSegs.length) {
      if (ctx.zeroLayer) {
        ctx.zeroLayer.appendChild(createSvgEl('rect', {
          x: (cx - ctx.zeroTickW / 2).toFixed(1), y: (ctx.yBaseRounded - 2).toFixed(2),
          width: ctx.zeroTickW.toFixed(1), height: '2', rx: '1',
          fill: ctx.tokens.grid, opacity: ctx.tokens.light ? '0.9' : '0.75'
        }));
      }
      return null;
    }

    var trueTotalH = Math.min(ctx.plotH, (ctx.colTotals[col] / ctx.scaleMax) * ctx.plotH);
    var targetColH = Math.max(Math.min(ctx.plotH, 1.5), trueTotalH);
    var targetTopY = Number(Math.max(ctx.padTRounded, ctx.yBaseRounded - targetColH).toFixed(2));
    var segGap = allocateColumnSegmentHeights(posSegs, ctx.colTotals[col], targetColH, ctx.barW);

    var cursorY = ctx.yBaseRounded;
    var colTopY = ctx.yBaseRounded;
    for (var j = 0; j < posSegs.length; j++) {
      var seg = posSegs[j];
      var isTopSeg = j === posSegs.length - 1;
      if (j > 0 && segGap > 0) cursorY = Number(Math.max(targetTopY, cursorY - segGap).toFixed(2));
      var yTop = Number(Math.min(cursorY, isTopSeg ? targetTopY : Math.max(targetTopY, cursorY - seg.h)).toFixed(2));
      var rectH = Number((cursorY - yTop).toFixed(2));
      if (rectH <= 0) continue;
      appendStackedSegmentEl(ctx.seriesLayers[seg.si], bx, yTop, ctx.barW, rectH, ctx.series[seg.si].color, isTopSeg);
      cursorY = yTop;
      colTopY = yTop;
    }
    return { cx: cx, topY: colTopY };
  }

  function renderSparseValueTags(tagLayer, tagCandidates, tokens) {
    if (!tagLayer || !tagCandidates.length) return;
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

  function buildTagCandidate(colTotal, col, cx, colTopY, padL, plotW, formatFn) {
    var tagStr = String(formatFn(colTotal));
    var tagW = estimateTextWidth(tagStr, 10.5) * 1.1;
    var tagX = Math.max(padL + tagW / 2, Math.min(padL + plotW - tagW / 2, cx));
    return {
      val: colTotal,
      col: col,
      str: tagStr,
      x: tagX,
      y: Math.max(10, colTopY - 6),
      left: tagX - tagW / 2,
      right: tagX + tagW / 2
    };
  }

  H.normalizeStackedSeries = normalizeStackedSeries;
  H.paintStackedColumn = paintStackedColumn;
  H.buildTagCandidate = buildTagCandidate;
  H.renderSparseValueTags = renderSparseValueTags;
})(typeof window !== 'undefined' ? window : globalThis);

/* Antigravity Token Dashboard - Charts Axes, Gridlines, Legends & Geometry Primitives */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var createSvgEl = H.createSvgEl;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;

  var NICE_STRIDES_24 = [1, 2, 3, 4, 6, 8, 12, 24];
  var NICE_STRIDES_GEN = [1, 2, 3, 4, 5, 6, 7, 10, 12, 14, 15, 20, 28, 30, 45, 60, 90, 120];

  function drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn) {
    var axisG = createSvgEl('g');
    var scaleMax = (scale && Number.isFinite(scale.max) && scale.max > 0) ? scale.max : 1;
    var ticks = (scale && Array.isArray(scale.ticks) && scale.ticks.length) ? scale.ticks : [0, scaleMax];
    for (var i = 0; i < ticks.length; i++) {
      var tickVal = Number.isFinite(ticks[i]) ? ticks[i] : 0;
      var y = padT + plotH - (tickVal / scaleMax) * plotH;
      axisG.appendChild(createSvgEl('line', {
        x1: padL,
        y1: y.toFixed(1),
        x2: padL + plotW,
        y2: y.toFixed(1),
        stroke: tokens.grid,
        'stroke-width': i === 0 ? '1.2' : '1',
        'stroke-dasharray': i === 0 ? null : '3 3'
      }));
      axisG.appendChild(createSvgEl('text', {
        x: padL - 8,
        y: y.toFixed(1),
        'text-anchor': 'end',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '11',
        'font-family': 'inherit'
      }, String(formatFn(tickVal))));
    }
    svg.appendChild(axisG);
  }

  function buildXAxisTick(cfg, idx) {
    var text = truncateText(cfg.labels[idx], cfg.maxLabelPx, cfg.fontSize);
    var normStr = cfg.compact ? String(text).replace(/[\u2013\u2014~]/g, '-') : text;
    var w = estimateTextWidth(normStr, cfg.fontSize) * cfg.widthBuffer;
    var cx = cfg.padL + (idx + 0.5) * cfg.step;
    var anchor = 'middle';
    var xTxt = cx;

    if (cfg.n > 1 && idx === 0 && cx - w / 2 < cfg.padL - 6) {
      anchor = 'start';
      xTxt = Math.max(4, cx - cfg.step * 0.35);
    } else if (cfg.n > 1 && idx === cfg.n - 1 && cx + w / 2 > cfg.padL + cfg.plotW + 6) {
      anchor = 'end';
      xTxt = Math.min(cfg.padL + cfg.plotW + 4, cx + cfg.step * 0.35);
    }

    var left = anchor === 'start' ? xTxt : anchor === 'end' ? xTxt - w : xTxt - w / 2;
    var right = anchor === 'start' ? xTxt + w : anchor === 'end' ? xTxt : xTxt + w / 2;
    return { idx: idx, text: text, anchor: anchor, xTxt: xTxt, w: w, left: left, right: right };
  }

  function collectStrideCandidates(n, minStride) {
    var base = (n === 24 || n === 25) ? NICE_STRIDES_24 : NICE_STRIDES_GEN;
    var candidates = [];
    for (var i = 0; i < base.length; i++) {
      if (base[i] >= minStride) candidates.push(base[i]);
    }
    if (!candidates.length) candidates.push(minStride);
    var lastCand = candidates[candidates.length - 1];
    if (lastCand < n) candidates.push(Math.min(n, Math.max(lastCand + 1, Math.ceil(lastCand * 1.5))));
    if (candidates[candidates.length - 1] < n) candidates.push(n);
    return candidates;
  }

  function tryStrideTicks(cfg, stride) {
    var picks = [];
    var prevTick = null;
    for (var idx = 0; idx < cfg.n; idx += stride) {
      var tk = buildXAxisTick(cfg, idx);
      if (prevTick && tk.left < prevTick.right + cfg.safetyGap) return null;
      picks.push(tk);
      prevTick = tk;
    }
    return picks;
  }

  function selectXAxisTicks(cfg, ensureLast) {
    if (cfg.n === 1) return [buildXAxisTick(cfg, 0)];
    var maxLblPx = 0;
    for (var i = 0; i < cfg.n; i++) {
      var norm = cfg.compact ? String(cfg.labels[i]).replace(/[\u2013\u2014~]/g, '-') : cfg.labels[i];
      var lw = Math.min(cfg.maxLabelPx, estimateTextWidth(norm, cfg.fontSize)) * cfg.widthBuffer;
      if (lw > maxLblPx) maxLblPx = lw;
    }
    var minStride = Math.max(1, Math.ceil((maxLblPx + cfg.safetyGap) / Math.max(0.5, cfg.step)));
    var candidates = collectStrideCandidates(cfg.n, minStride);
    var selected = [];
    var chosenStride = candidates[candidates.length - 1];
    for (var ci = 0; ci < candidates.length; ci++) {
      var picks = tryStrideTicks(cfg, candidates[ci]);
      if (picks) {
        selected = picks;
        chosenStride = candidates[ci];
        break;
      }
    }
    if (!selected.length) selected.push(buildXAxisTick(cfg, 0));

    var lastSel = selected[selected.length - 1];
    if (lastSel && lastSel.idx < cfg.n - 1) {
      var lastTick = buildXAxisTick(cfg, cfg.n - 1);
      if (lastTick.left >= lastSel.right + cfg.safetyGap && (ensureLast || (cfg.n - 1 - lastSel.idx) >= chosenStride * 0.8)) {
        selected.push(lastTick);
      } else if (ensureLast && selected.length >= 2 && lastSel.idx === cfg.n - 2 && lastTick.left >= selected[selected.length - 2].right + cfg.safetyGap) {
        selected[selected.length - 1] = lastTick;
      }
    }
    return selected;
  }

  function drawXAxisLabels(svg, tokens, labels, padL, yPos, step, plotW, compact, ensureLast) {
    if (!labels.length) return;
    var cfg = {
      labels: labels,
      n: labels.length,
      padL: padL,
      step: step,
      plotW: plotW,
      compact: Boolean(compact),
      fontSize: compact ? 10 : 11,
      maxLabelPx: 96,
      safetyGap: compact ? 4 : 14,
      widthBuffer: compact ? 1.0 : 1.12
    };
    var selected = selectXAxisTicks(cfg, Boolean(ensureLast));
    for (var k = 0; k < selected.length; k++) {
      var tk = selected[k];
      svg.appendChild(createSvgEl('text', {
        x: tk.xTxt.toFixed(1),
        y: yPos,
        'text-anchor': tk.anchor,
        'dominant-baseline': 'hanging',
        fill: tokens.muted,
        'font-size': String(cfg.fontSize),
        'font-family': 'inherit'
      }, tk.text));
    }
  }

  function drawTopLegend(svg, tokens, series, padL, vbW, padR) {
    var legendX = padL;
    var legendY = 14;
    var groups = [];
    for (var li = 0; li < series.length; li++) {
      var sItem = series[li];
      var lblW = estimateTextWidth(sItem.name, 11.5);
      if (legendX + 16 + lblW > vbW - padR && li > 0) {
        legendX = padL;
        legendY += 18;
      }
      var legG = createSvgEl('g', { style: 'cursor:pointer' });
      legG.appendChild(createSvgEl('rect', { x: legendX, y: legendY - 5, width: 10, height: 10, rx: 3, fill: sItem.color }));
      legG.appendChild(createSvgEl('text', {
        x: legendX + 15,
        y: legendY,
        'dominant-baseline': 'central',
        fill: tokens.text,
        'font-size': '11.5',
        'font-family': 'inherit'
      }, sItem.name));
      svg.appendChild(legG);
      legendX += 15 + lblW + 18;
      groups.push({ legG: legG, els: [] });
    }
    return { legendY: legendY, groups: groups };
  }

  function applySeriesGroupOpacity(seriesGroups, activeIdx) {
    for (var j = 0; j < seriesGroups.length; j++) {
      var isAll = activeIdx < 0;
      var els = seriesGroups[j].els;
      var op = isAll ? '1' : (j === activeIdx ? '1' : '0.24');
      for (var r = 0; r < els.length; r++) els[r].style.opacity = op;
      seriesGroups[j].legG.style.opacity = isAll ? '1' : (j === activeIdx ? '1' : '0.45');
    }
  }

  function bindSeriesLegendHover(seriesGroups) {
    for (var sg = 0; sg < seriesGroups.length; sg++) {
      (function (idx) {
        var lg = seriesGroups[idx].legG;
        lg.addEventListener('pointerenter', function () { applySeriesGroupOpacity(seriesGroups, idx); });
        lg.addEventListener('pointerleave', function () { applySeriesGroupOpacity(seriesGroups, -1); });
      })(sg);
    }
  }

  function roundedTopRectPath(x, y, w, h, r) {
    var rad = Math.max(0, Math.min(r, w / 2, h));
    if (rad <= 0.2) {
      return 'M' + x.toFixed(1) + ' ' + y.toFixed(2) +
        'h' + w.toFixed(1) + 'v' + h.toFixed(2) + 'h-' + w.toFixed(1) + 'Z';
    }
    var x0 = x.toFixed(1);
    var x1 = (x + w).toFixed(1);
    var y0 = y.toFixed(2);
    var y1 = (y + h).toFixed(2);
    return 'M' + x0 + ' ' + y1 +
      'L' + x0 + ' ' + (y + rad).toFixed(2) +
      'Q' + x0 + ' ' + y0 + ' ' + (x + rad).toFixed(1) + ' ' + y0 +
      'L' + (x + w - rad).toFixed(1) + ' ' + y0 +
      'Q' + x1 + ' ' + y0 + ' ' + x1 + ' ' + (y + rad).toFixed(2) +
      'L' + x1 + ' ' + y1 + 'Z';
  }

  H.drawGridAndYAxis = drawGridAndYAxis;
  H.drawXAxisLabels = drawXAxisLabels;
  H.drawTopLegend = drawTopLegend;
  H.bindSeriesLegendHover = bindSeriesLegendHover;
  H.roundedTopRectPath = roundedTopRectPath;
})(typeof window !== 'undefined' ? window : globalThis);

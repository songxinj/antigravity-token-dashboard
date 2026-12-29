/* Antigravity Token Dashboard - Multi-Series Monotone Line & Area Chart */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var nextId = H.nextId;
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
  var isValidNumber = H.isValidNumber;
  var drawTopLegend = H.drawTopLegend;
  var bindSeriesLegendHover = H.bindSeriesLegendHover;
  var buildMonotonePath = H.buildMonotonePath;

  function normalizeLineSeries(rawSeries, n, palette) {
    var series = [];
    var hasValid = false;
    var minVal = Infinity;
    var maxVal = -Infinity;
    for (var s = 0; s < rawSeries.length; s++) {
      var item = rawSeries[s] || {};
      var vals = new Array(n);
      for (var i = 0; i < n; i++) {
        var raw = item.values && item.values[i];
        if (!isValidNumber(raw)) {
          vals[i] = null;
          continue;
        }
        var num = Number(raw);
        vals[i] = num;
        hasValid = true;
        if (num < minVal) minVal = num;
        if (num > maxVal) maxVal = num;
      }
      series.push({
        name: String(item.name || ('序列 ' + (s + 1))),
        color: safeColor(item.color, palette[s % palette.length]),
        values: vals,
        points: new Array(n)
      });
    }
    return { series: series, hasValid: hasValid, minVal: minVal, maxVal: maxVal };
  }

  function computeSignedNiceTicks(minVal, maxVal, integerTicks) {
    var halfSpan = (maxVal / 2) - (minVal / 2);
    if (!Number.isFinite(halfSpan) || !(halfSpan > 0)) {
      var base = Number.isFinite(minVal) ? minVal : 0;
      return { yMin: base, yMax: base + 1, scale: { max: base + 1, ticks: [base, base + 1] } };
    }
    var rawSpan = halfSpan * 2;
    if (!Number.isFinite(rawSpan)) {
      return { yMin: minVal, yMax: maxVal, scale: { max: maxVal, ticks: [minVal, 0, maxVal] } };
    }
    var rough = niceScale(rawSpan, 4, integerTicks);
    var step = rough.ticks.length > 1 ? (rough.ticks[1] - rough.ticks[0]) : (rawSpan / 4);
    if (!Number.isFinite(step) || !(step > 0)) step = rawSpan / 4;
    var yMin = Math.floor(minVal / step + 1e-9) * step;
    var yMax = Math.ceil(maxVal / step - 1e-9) * step;
    if (!Number.isFinite(yMin) || !Number.isFinite(yMax) || !(yMax > yMin)) {
      return { yMin: minVal, yMax: maxVal, scale: { max: maxVal, ticks: [minVal, maxVal] } };
    }
    var useFixed = step >= 1e-18 && step < 1e20;
    var decimals = useFixed ? Math.min(20, Math.max(0, 1 - Math.floor(Math.log10(step)))) : 0;
    var count = Math.min(20, Math.max(1, Math.round((yMax - yMin) / step)));
    var tickStep = (yMax - yMin) / count;
    var ticks = [];
    for (var i = 0; i <= count; i++) {
      var tv = i === count ? yMax : (yMin + i * tickStep);
      ticks.push(useFixed ? Number(tv.toFixed(decimals)) : tv);
    }
    return { yMin: ticks[0], yMax: ticks[ticks.length - 1], scale: { max: ticks[ticks.length - 1], ticks: ticks } };
  }

  function computeLineScale(minVal, maxVal, integerTicks) {
    if (!Number.isFinite(minVal) || !Number.isFinite(maxVal)) {
      var fallback = niceScale(1, 4, integerTicks);
      return { scale: fallback, yMin: 0, yMax: fallback.max };
    }
    if (minVal >= 0) {
      var scale0 = niceScale(maxVal > 0 ? maxVal : 1, 4, integerTicks);
      return { scale: scale0, yMin: 0, yMax: scale0.max };
    }
    return computeSignedNiceTicks(minVal, maxVal, integerTicks);
  }

  function projectLineY(val, padT, plotH, dom) {
    var span = dom.yMax - dom.yMin;
    if (!Number.isFinite(span) || !(span > 0)) {
      var halfSpan = (dom.yMax / 2) - (dom.yMin / 2);
      if (!Number.isFinite(halfSpan) || !(halfSpan > 0)) return padT + plotH / 2;
      return padT + plotH - (((val / 2) - (dom.yMin / 2)) / halfSpan) * plotH;
    }
    return padT + plotH - ((val - dom.yMin) / span) * plotH;
  }

  function drawSignedYAxis(svg, tokens, padL, padT, plotW, plotH, dom, formatFn) {
    if (dom.yMin === 0) {
      drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, dom.scale, formatFn);
      return;
    }
    var axisG = createSvgEl('g');
    for (var gi = 0; gi < dom.scale.ticks.length; gi++) {
      var tickV = dom.scale.ticks[gi];
      var gy = projectLineY(tickV, padT, plotH, dom);
      axisG.appendChild(createSvgEl('line', {
        x1: padL, y1: gy.toFixed(1), x2: padL + plotW, y2: gy.toFixed(1),
        stroke: tokens.grid, 'stroke-width': gi === 0 ? '1.2' : '1', 'stroke-dasharray': gi === 0 ? null : '3 3'
      }));
      axisG.appendChild(createSvgEl('text', {
        x: padL - 8, y: gy.toFixed(1), 'text-anchor': 'end', 'dominant-baseline': 'central',
        fill: tokens.muted, 'font-size': '11', 'font-family': 'inherit'
      }, String(formatFn(tickV))));
    }
    svg.appendChild(axisG);
  }

  function buildLineSeriesSegments(sr, geom, dom, connectNulls) {
    var segments = [];
    var currentSeg = [];
    for (var pi = 0; pi < geom.n; pi++) {
      var pv = sr.values[pi];
      if (pv === null) {
        sr.points[pi] = null;
        if (currentSeg.length && !connectNulls) {
          segments.push(currentSeg);
          currentSeg = [];
        }
        continue;
      }
      var px = geom.padL + (pi + 0.5) * geom.step;
      var py = projectLineY(pv, geom.padT, geom.plotH, dom);
      var ptObj = { x: px, y: py, val: pv };
      sr.points[pi] = ptObj;
      currentSeg.push(ptObj);
    }
    if (currentSeg.length) segments.push(currentSeg);
    return segments;
  }

  function paintLineSeriesSegments(ctx, si, sr, segments) {
    var seriesLayer = createSvgEl('g', { 'data-series': si });
    seriesLayer.style.transition = 'opacity 0.15s ease';
    ctx.lineLayer.appendChild(seriesLayer);
    if (ctx.seriesGroups) ctx.seriesGroups[si].els.push(seriesLayer);

    var areaGroup = null;
    for (var sgIdx = 0; sgIdx < segments.length; sgIdx++) {
      var seg = segments[sgIdx];
      if (seg.length === 1) {
        seriesLayer.appendChild(createSvgEl('circle', {
          cx: seg[0].x.toFixed(1), cy: seg[0].y.toFixed(1), r: '3.6',
          fill: sr.color, stroke: ctx.dotRing, 'stroke-width': '1.5'
        }));
        continue;
      }
      var lineD = buildMonotonePath(seg);
      if (si === 0) {
        if (!areaGroup) {
          areaGroup = createSvgEl('g', { 'data-series-area': si });
          areaGroup.style.transition = 'opacity 0.15s ease';
          ctx.areaLayer.appendChild(areaGroup);
          if (ctx.seriesGroups) ctx.seriesGroups[si].els.push(areaGroup);
        }
        var areaD = lineD +
          ' L ' + seg[seg.length - 1].x.toFixed(2) + ' ' + ctx.baseY.toFixed(2) +
          ' L ' + seg[0].x.toFixed(2) + ' ' + ctx.baseY.toFixed(2) + ' Z';
        areaGroup.appendChild(createSvgEl('path', { d: areaD, fill: 'url(#' + ctx.gradId + ')' }));
      }
      seriesLayer.appendChild(createSvgEl('path', {
        d: lineD, fill: 'none', stroke: sr.color, 'stroke-width': '2.2', 'stroke-linecap': 'round', 'stroke-linejoin': 'round'
      }));
    }
  }

  function createLineHoverElements(svg, geom, series, dotRing, tokens) {
    var guideLine = createSvgEl('line', {
      x1: 0, y1: geom.padT, x2: 0, y2: geom.padT + geom.plotH,
      stroke: tokens.muted, 'stroke-width': '1', 'stroke-dasharray': '3 3', opacity: '0', 'pointer-events': 'none'
    });
    svg.appendChild(guideLine);

    var hoverDots = new Array(series.length);
    for (var di = 0; di < series.length; di++) {
      var hDot = createSvgEl('circle', {
        cx: 0, cy: 0, r: '4.5', fill: series[di].color, stroke: dotRing, 'stroke-width': '2', opacity: '0', 'pointer-events': 'none'
      });
      svg.appendChild(hDot);
      hoverDots[di] = hDot;
    }
    return { guideLine: guideLine, hoverDots: hoverDots };
  }

  function bindLineHover(svg, geom, series, tipCfg, dotRing, tokens) {
    var els = createLineHoverElements(svg, geom, series, dotRing, tokens);
    attachPlotHover(
      svg, geom.vbW, geom.vbH,
      function (svgX, svgY) {
        if (svgX < geom.padL || svgX > geom.padL + geom.plotW || svgY < geom.padT || svgY > geom.padT + geom.plotH) return -1;
        return Math.min(geom.n - 1, Math.max(0, Math.floor((svgX - geom.padL) / geom.step)));
      },
      function (idx) {
        if (idx < 0) {
          els.guideLine.setAttribute('opacity', '0');
          for (var s0 = 0; s0 < els.hoverDots.length; s0++) els.hoverDots[s0].setAttribute('opacity', '0');
          return;
        }
        var guideX = (geom.padL + (idx + 0.5) * geom.step).toFixed(1);
        els.guideLine.setAttribute('x1', guideX);
        els.guideLine.setAttribute('x2', guideX);
        els.guideLine.setAttribute('opacity', '0.75');
        for (var j = 0; j < series.length; j++) {
          var p = series[j].points[idx];
          if (!p) { els.hoverDots[j].setAttribute('opacity', '0'); continue; }
          els.hoverDots[j].setAttribute('cx', p.x.toFixed(1));
          els.hoverDots[j].setAttribute('cy', p.y.toFixed(1));
          els.hoverDots[j].setAttribute('opacity', '1');
        }
      },
      function (tip, colIdx) {
        addTipTitle(tip, tipCfg.tooltipLabels[colIdx]);
        for (var sIdx = 0; sIdx < series.length; sIdx++) {
          var p = series[sIdx].points[colIdx];
          var txt = p ? formatTooltipValue(p.val, tipCfg.rawFormatOpt, tipCfg.unit, tipCfg.tooltipFormatOpt) : '—';
          addTipRow(tip, series[sIdx].name, txt, series[sIdx].color);
        }
      },
      tokens
    );
  }

  function appendLineGradientAndLayers(svg, series, geom, dom, seriesGroups, dotRing, connectNulls) {
    var gradId = nextId('line-area');
    var defs = createSvgEl('defs');
    var grad = createSvgEl('linearGradient', { id: gradId, x1: '0%', y1: '0%', x2: '0%', y2: '100%' });
    grad.appendChild(createSvgEl('stop', { offset: '0%', 'stop-color': series[0].color, 'stop-opacity': '0.28' }));
    grad.appendChild(createSvgEl('stop', { offset: '100%', 'stop-color': series[0].color, 'stop-opacity': '0.01' }));
    defs.appendChild(grad);
    svg.appendChild(defs);

    var areaLayer = createSvgEl('g');
    var lineLayer = createSvgEl('g');
    svg.appendChild(areaLayer);
    svg.appendChild(lineLayer);

    var paintCtx = {
      areaLayer: areaLayer, lineLayer: lineLayer, seriesGroups: seriesGroups,
      baseY: geom.padT + geom.plotH, gradId: gradId, dotRing: dotRing
    };
    for (var si = 0; si < series.length; si++) {
      var segs = buildLineSeriesSegments(series[si], geom, dom, connectNulls);
      paintLineSeriesSegments(paintCtx, si, series[si], segs);
    }
  }

  function prepareLineFrame(svg, tokens, series, yLabel, hideLegend, dom, formatFn, vbW, vbH) {
    var padR = 14;
    var padL = computeLeftPad(dom.scale, formatFn, vbW, padR);
    var seriesGroups = null;
    var padT = yLabel ? 24 : 14;
    if (!hideLegend) {
      var legendInfo = drawTopLegend(svg, tokens, series, padL, vbW, padR);
      seriesGroups = legendInfo.groups;
      padT = legendInfo.legendY > 14 ? legendInfo.legendY + 22 : 38;
      if (yLabel) padT = Math.max(padT, legendInfo.legendY + 28);
    }
    var plotW = Math.max(40, vbW - padL - padR);
    var plotH = Math.max(40, vbH - padT - (hideLegend ? 30 : 34));
    drawSignedYAxis(svg, tokens, padL, padT, plotW, plotH, dom, formatFn);
    if (yLabel) {
      var fitsRightAlign = estimateTextWidth(yLabel, 10.5) <= padL - 12;
      svg.appendChild(createSvgEl('text', {
        x: fitsRightAlign ? (padL - 8) : 6, y: padT - 13, 'text-anchor': fitsRightAlign ? 'end' : 'start',
        'dominant-baseline': 'central', fill: tokens.muted, 'font-size': '10.5', 'font-family': 'inherit'
      }, yLabel));
    }
    return { padL: padL, padT: padT, plotW: plotW, plotH: plotH, seriesGroups: seriesGroups };
  }

  function line(el, opts) {
    var vbW = resolveWidth(el, opts, 620, 300);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var labels = opts && Array.isArray(opts.labels) ? opts.labels : [];
    var tooltipLabels = opts && Array.isArray(opts.tooltipLabels) && opts.tooltipLabels.length === labels.length ? opts.tooltipLabels : labels;
    var rawSeries = opts && Array.isArray(opts.series) ? opts.series : [];
    var vbH = opts && Number(opts.height) > 80 ? Math.round(Number(opts.height)) : 260;
    if (!labels.length || !rawSeries.length) { renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts)); return; }

    var n = labels.length;
    var norm = normalizeLineSeries(rawSeries, n, getActivePalette(tokens));
    if (!norm.hasValid) { renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts)); return; }

    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var yLabel = opts && opts.yLabel !== undefined && opts.yLabel !== null ? String(opts.yLabel) : '';
    var dom = computeLineScale(norm.minVal, norm.maxVal, Boolean(opts && opts.integerTicks));

    var svg = createResponsiveSvg(vbW, vbH);
    var frame = prepareLineFrame(svg, tokens, norm.series, yLabel, Boolean(opts && opts.hideLegend), dom, rawFormatOpt || fmt, vbW, vbH);
    var geom = { vbW: vbW, vbH: vbH, padL: frame.padL, padT: frame.padT, plotW: frame.plotW, plotH: frame.plotH, step: frame.plotW / n, n: n };
    var dotRing = tokens.card || (tokens.light ? '#ffffff' : '#12141d');
    appendLineGradientAndLayers(svg, norm.series, geom, dom, frame.seriesGroups, dotRing, Boolean(opts && opts.connectNulls));

    bindLineHover(svg, geom, norm.series, {
      tooltipLabels: tooltipLabels, rawFormatOpt: rawFormatOpt, tooltipFormatOpt: tooltipFormatOpt,
      unit: opts && opts.unit ? String(opts.unit) : ''
    }, dotRing, tokens);

    if (frame.seriesGroups) bindSeriesLegendHover(frame.seriesGroups);
    drawXAxisLabels(svg, tokens, labels, frame.padL, frame.padT + frame.plotH + 9, geom.step, frame.plotW, false, Boolean(opts && opts.ensureLastTick));
    el.appendChild(svg);
  }

  Charts.line = line;
})(typeof window !== 'undefined' ? window : globalThis);

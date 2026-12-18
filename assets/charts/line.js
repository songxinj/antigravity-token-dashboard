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

  function line(el, opts) {
    var vbW = resolveWidth(el, opts, 620, 300);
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
    var yLabel = opts && opts.yLabel !== undefined && opts.yLabel !== null ? String(opts.yLabel) : '';
    var integerTicks = Boolean(opts && opts.integerTicks);
    var hideLegend = Boolean(opts && opts.hideLegend);
    var ensureLastTick = Boolean(opts && opts.ensureLastTick);
    var palette = getActivePalette(tokens);
    // connectNulls：跳过缺失点、把有效点连成一条连续曲线（避免碎片化线段与面积突兀截断）
    var connectNulls = Boolean(opts && opts.connectNulls);

    var vbH = opts && Number(opts.height) > 80 ? Math.round(Number(opts.height)) : 260;

    if (!labels.length || !rawSeries.length) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var n = labels.length;
    var series = [];
    var hasValid = false;
    var minVal = Infinity;
    var maxVal = -Infinity;

    for (var s = 0; s < rawSeries.length; s++) {
      var item = rawSeries[s] || {};
      var vals = new Array(n);
      for (var i = 0; i < n; i++) {
        var raw = item.values && item.values[i];
        if (isValidNumber(raw)) {
          var num = Number(raw);
          vals[i] = num;
          hasValid = true;
          if (num < minVal) minVal = num;
          if (num > maxVal) maxVal = num;
        } else {
          vals[i] = null;
        }
      }
      series.push({
        name: String(item.name || ('序列 ' + (s + 1))),
        color: safeColor(item.color, palette[s % palette.length]),
        values: vals,
        points: new Array(n)
      });
    }

    if (!hasValid) {
      renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts));
      return;
    }

    var scale;
    var yMin;
    var yMax;
    if (minVal >= 0) {
      scale = niceScale(maxVal > 0 ? maxVal : 1, 4, integerTicks);
      yMin = 0;
      yMax = scale.max;
    } else {
      var span = maxVal - minVal;
      var padSpan = span > 0 ? span : 1;
      yMin = minVal;
      yMax = minVal + padSpan;
      scale = {
        max: yMax,
        ticks: [yMin, yMin + padSpan * 0.25, yMin + padSpan * 0.5, yMin + padSpan * 0.75, yMax]
      };
    }

    var padR = 14;
    var padL = computeLeftPad(scale, formatFn, vbW, padR);
    var padB = hideLegend ? 30 : 34;

    var svg = createResponsiveSvg(vbW, vbH);
    var seriesGroups = null;
    var padT;
    if (hideLegend) {
      padT = yLabel ? 24 : 14;
    } else {
      var legendInfo = drawTopLegend(svg, tokens, series, padL, vbW, padR);
      seriesGroups = legendInfo.groups;
      padT = legendInfo.legendY > 14 ? legendInfo.legendY + 22 : 38;
      if (yLabel) {
        padT = Math.max(padT, legendInfo.legendY + 28);
      }
    }
    var plotW = Math.max(40, vbW - padL - padR);
    var plotH = Math.max(40, vbH - padT - padB);

    if (yMin === 0) {
      drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn);
    } else {
      var axisG = createSvgEl('g');
      for (var gi = 0; gi < scale.ticks.length; gi++) {
        var tickV = scale.ticks[gi];
        var gy = padT + plotH - ((tickV - yMin) / (yMax - yMin)) * plotH;
        axisG.appendChild(createSvgEl('line', {
          x1: padL,
          y1: gy.toFixed(1),
          x2: padL + plotW,
          y2: gy.toFixed(1),
          stroke: tokens.grid,
          'stroke-width': gi === 0 ? '1.2' : '1',
          'stroke-dasharray': gi === 0 ? null : '3 3'
        }));
        axisG.appendChild(createSvgEl('text', {
          x: padL - 8,
          y: gy.toFixed(1),
          'text-anchor': 'end',
          'dominant-baseline': 'central',
          fill: tokens.muted,
          'font-size': '11',
          'font-family': 'inherit'
        }, String(formatFn(tickV))));
      }
      svg.appendChild(axisG);
    }

    if (yLabel) {
      var yLabelW = estimateTextWidth(yLabel, 10.5);
      var fitsRightAlign = yLabelW <= padL - 12;
      svg.appendChild(createSvgEl('text', {
        x: fitsRightAlign ? (padL - 8) : 6,
        y: padT - 13,
        'text-anchor': fitsRightAlign ? 'end' : 'start',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '10.5',
        'font-family': 'inherit'
      }, yLabel));
    }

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

    var step = plotW / n;
    var baseY = padT + plotH;
    var dotRing = tokens.card || (tokens.light ? '#ffffff' : '#12141d');

    for (var si = 0; si < series.length; si++) {
      var sr = series[si];
      var segments = [];
      var currentSeg = [];
      // One <g> per series (lines + isolated dots); legend hover changes opacity on the group only
      var seriesLayer = createSvgEl('g', { 'data-series': si });
      seriesLayer.style.transition = 'opacity 0.15s ease';
      lineLayer.appendChild(seriesLayer);
      if (seriesGroups) seriesGroups[si].els.push(seriesLayer);

      for (var pi = 0; pi < n; pi++) {
        var pv = sr.values[pi];
        if (pv === null) {
          sr.points[pi] = null;
          if (currentSeg.length && !connectNulls) {
            segments.push(currentSeg);
            currentSeg = [];
          }
        } else {
          var px = padL + (pi + 0.5) * step;
          var py = padT + plotH - ((pv - yMin) / (yMax - yMin)) * plotH;
          var ptObj = { x: px, y: py, val: pv };
          sr.points[pi] = ptObj;
          currentSeg.push(ptObj);
        }
      }
      if (currentSeg.length) {
        segments.push(currentSeg);
      }

      var areaGroup = null;
      for (var sgIdx = 0; sgIdx < segments.length; sgIdx++) {
        var seg = segments[sgIdx];
        if (seg.length === 1) {
          seriesLayer.appendChild(createSvgEl('circle', {
            cx: seg[0].x.toFixed(1),
            cy: seg[0].y.toFixed(1),
            r: '3.6',
            fill: sr.color,
            stroke: dotRing,
            'stroke-width': '1.5'
          }));
        } else {
          var lineD = buildMonotonePath(seg);
          if (si === 0) {
            if (!areaGroup) {
              areaGroup = createSvgEl('g', { 'data-series-area': si });
              areaGroup.style.transition = 'opacity 0.15s ease';
              areaLayer.appendChild(areaGroup);
              if (seriesGroups) seriesGroups[si].els.push(areaGroup);
            }
            var areaD = lineD +
              ' L ' + seg[seg.length - 1].x.toFixed(2) + ' ' + baseY.toFixed(2) +
              ' L ' + seg[0].x.toFixed(2) + ' ' + baseY.toFixed(2) + ' Z';
            areaGroup.appendChild(createSvgEl('path', {
              d: areaD,
              fill: 'url(#' + gradId + ')'
            }));
          }

          seriesLayer.appendChild(createSvgEl('path', {
            d: lineD,
            fill: 'none',
            stroke: sr.color,
            'stroke-width': '2.2',
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round'
          }));
        }
      }
    }

    // Reusable hover guide line and highlighted dots
    var guideLine = createSvgEl('line', {
      x1: 0,
      y1: padT,
      x2: 0,
      y2: padT + plotH,
      stroke: tokens.muted,
      'stroke-width': '1',
      'stroke-dasharray': '3 3',
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(guideLine);

    var hoverDots = [];
    for (var di = 0; di < series.length; di++) {
      var hDot = createSvgEl('circle', {
        cx: 0,
        cy: 0,
        r: '4.5',
        fill: series[di].color,
        stroke: dotRing,
        'stroke-width': '2',
        opacity: '0',
        'pointer-events': 'none'
      });
      svg.appendChild(hDot);
      hoverDots.push(hDot);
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
          guideLine.setAttribute('opacity', '0');
          for (var sIdx = 0; sIdx < hoverDots.length; sIdx++) {
            hoverDots[sIdx].setAttribute('opacity', '0');
          }
        } else {
          var guideX = (padL + (idx + 0.5) * step).toFixed(1);
          guideLine.setAttribute('x1', guideX);
          guideLine.setAttribute('x2', guideX);
          guideLine.setAttribute('opacity', '0.75');
          for (var j = 0; j < series.length; j++) {
            var p = series[j].points[idx];
            if (p) {
              hoverDots[j].setAttribute('cx', p.x.toFixed(1));
              hoverDots[j].setAttribute('cy', p.y.toFixed(1));
              hoverDots[j].setAttribute('opacity', '1');
            } else {
              hoverDots[j].setAttribute('opacity', '0');
            }
          }
        }
      },
      function (tip, colIdx) {
        addTipTitle(tip, tooltipLabels[colIdx]);
        for (var sIdx = 0; sIdx < series.length; sIdx++) {
          var p = series[sIdx].points[colIdx];
          var txt = p ? formatTooltipValue(p.val, rawFormatOpt, unit, tooltipFormatOpt) : '—';
          addTipRow(tip, series[sIdx].name, txt, series[sIdx].color);
        }
      },
      tokens
    );

    if (seriesGroups) bindSeriesLegendHover(seriesGroups);
    drawXAxisLabels(svg, tokens, labels, padL, padT + plotH + 9, step, plotW, false, ensureLastTick);
    el.appendChild(svg);
  }

  Charts.line = line;
})(typeof window !== 'undefined' ? window : globalThis);

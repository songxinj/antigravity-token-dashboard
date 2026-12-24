/* Antigravity Token Dashboard - Stacked Bar Chart Orchestrator */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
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
  var niceScale = H.niceScale;
  var computeLeftPad = H.computeLeftPad;
  var attachPlotHover = H.attachPlotHover;
  var drawGridAndYAxis = H.drawGridAndYAxis;
  var drawXAxisLabels = H.drawXAxisLabels;
  var drawTopLegend = H.drawTopLegend;
  var bindSeriesLegendHover = H.bindSeriesLegendHover;

  function buildStackedTooltipRenderer(cfg) {
    return function (tip, colIdx) {
      addTipTitle(tip, cfg.tooltipLabels[colIdx]);
      for (var sIdx = 0; sIdx < cfg.series.length; sIdx++) {
        addTipRow(
          tip,
          cfg.series[sIdx].name,
          formatTooltipValue(cfg.series[sIdx].values[colIdx], cfg.rawFormatOpt, cfg.unit, cfg.tooltipFormatOpt),
          cfg.series[sIdx].color
        );
      }
      var sep = document.createElement('div');
      sep.style.height = '1px';
      sep.style.margin = '5px 0';
      sep.style.background = cfg.tokens.grid;
      tip.appendChild(sep);
      addTipRow(tip, '合计', formatTooltipValue(cfg.colTotals[colIdx], cfg.rawFormatOpt, cfg.unit, cfg.tooltipFormatOpt), null, true);
    };
  }

  function createSeriesGroupLayers(svg, count, seriesGroups) {
    var layers = new Array(count);
    for (var sl = 0; sl < count; sl++) {
      var layer = createSvgEl('g', { 'data-series': sl });
      layer.style.transition = 'opacity 0.15s ease';
      svg.appendChild(layer);
      layers[sl] = layer;
      if (seriesGroups) seriesGroups[sl].els.push(layer);
    }
    return layers;
  }

  function bindStackedHover(svg, highlightBand, geom, tooltipFn, tokens) {
    attachPlotHover(
      svg,
      geom.vbW,
      geom.vbH,
      function (svgX, svgY) {
        if (svgX < geom.padL || svgX > geom.padL + geom.plotW || svgY < geom.padT || svgY > geom.padT + geom.plotH) return -1;
        return Math.min(geom.n - 1, Math.max(0, Math.floor((svgX - geom.padL) / geom.step)));
      },
      function (idx) {
        if (idx < 0) {
          highlightBand.setAttribute('opacity', '0');
          return;
        }
        var bandX = geom.step >= 3
          ? (geom.padL + idx * geom.step)
          : (geom.padL + (idx + 0.5) * geom.step - geom.bandW / 2);
        highlightBand.setAttribute('x', bandX.toFixed(1));
        highlightBand.setAttribute('opacity', '1');
      },
      tooltipFn,
      tokens
    );
  }

  function paintAllStackedColumns(svg, tokens, opts, norm, geom, scaleMax, formatFn, seriesGroups, drawValueTags) {
    var highlightBand = createSvgEl('rect', {
      x: 0, y: geom.padT, width: geom.bandW.toFixed(1), height: geom.plotH,
      fill: tokens.light ? 'rgba(24, 24, 27, 0.05)' : 'rgba(255, 255, 255, 0.065)',
      rx: geom.step >= 6 ? 4 : 1, opacity: '0', 'pointer-events': 'none'
    });
    svg.appendChild(highlightBand);

    var barW = geom.step < 2.2
      ? Math.min(geom.step, Math.max(0.75, geom.step * 0.78))
      : Math.max(2, Math.min(34, geom.step * 0.64));
    var seriesLayers = createSeriesGroupLayers(svg, norm.series.length, seriesGroups);
    var zeroLayer = Boolean(opts && opts.showZeroTicks) && geom.step >= 8 ? createSvgEl('g', { 'pointer-events': 'none' }) : null;
    if (zeroLayer) svg.appendChild(zeroLayer);
    var tagLayer = drawValueTags ? createSvgEl('g', { 'pointer-events': 'none' }) : null;
    if (tagLayer) svg.appendChild(tagLayer);

    var paintCtx = {
      padL: geom.padL, padTRounded: Number(geom.padT.toFixed(2)),
      yBaseRounded: Number((geom.padT + geom.plotH).toFixed(2)),
      plotH: geom.plotH, step: geom.step, barW: barW, zeroTickW: Math.max(6, Math.min(barW, 18)),
      scaleMax: scaleMax, series: norm.series, colTotals: norm.colTotals,
      seriesLayers: seriesLayers, zeroLayer: zeroLayer, tokens: tokens
    };
    var tagCandidates = [];
    for (var col = 0; col < geom.n; col++) {
      var painted = H.paintStackedColumn(paintCtx, col);
      if (painted && tagLayer && norm.colTotals[col] > 0) {
        tagCandidates.push(H.buildTagCandidate(norm.colTotals[col], col, painted.cx, painted.topY, geom.padL, geom.plotW, formatFn));
      }
    }
    H.renderSparseValueTags(tagLayer, tagCandidates, tokens);
    return highlightBand;
  }

  function prepareStackedFrame(svg, tokens, opts, norm, scale, formatFn, vbW, vbH, drawValueTags) {
    var padR = 14;
    var padL = computeLeftPad(scale, formatFn, vbW, padR);
    var seriesGroups = null;
    var padT = drawValueTags ? 24 : 14;
    if (!(opts && opts.hideLegend)) {
      var legendInfo = drawTopLegend(svg, tokens, norm.series, padL, vbW, padR);
      seriesGroups = legendInfo.groups;
      padT = legendInfo.legendY > 14 ? legendInfo.legendY + 22 : 38;
      if (drawValueTags) padT = Math.max(padT, 44);
    }
    var plotW = Math.max(40, vbW - padL - padR);
    var plotH = Math.max(40, vbH - padT - 30);
    drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn);
    return { padL: padL, padT: padT, plotW: plotW, plotH: plotH, seriesGroups: seriesGroups };
  }

  function stackedBar(el, opts) {
    var vbW = resolveWidth(el, opts, 660, 320);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var labels = opts && Array.isArray(opts.labels) ? opts.labels : [];
    var tooltipLabels = opts && Array.isArray(opts.tooltipLabels) && opts.tooltipLabels.length === labels.length ? opts.tooltipLabels : labels;
    var rawSeries = opts && Array.isArray(opts.series) ? opts.series : [];
    var vbH = opts && Number(opts.height) > 100 ? Math.round(Number(opts.height)) : 280;
    if (!labels.length || !rawSeries.length) { renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts)); return; }

    var n = labels.length;
    var norm = H.normalizeStackedSeries(rawSeries, n, getActivePalette(tokens));
    if (norm.grandTotal <= 0) { renderEmpty(el, tokens, vbW, vbH, emptyMessage(opts)); return; }

    var maxCol = 0;
    var nonZeroCount = 0;
    for (var m = 0; m < n; m++) {
      if (norm.colTotals[m] > 0) nonZeroCount += 1;
      if (norm.colTotals[m] > maxCol) maxCol = norm.colTotals[m];
    }

    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var formatFn = rawFormatOpt || fmt;
    var drawValueTags = Boolean(opts && opts.showSparseLabels) && nonZeroCount >= 1 && nonZeroCount <= 6;
    var scale = niceScale(maxCol, 4, Boolean(opts && opts.integerTicks));

    var svg = createResponsiveSvg(vbW, vbH);
    var frame = prepareStackedFrame(svg, tokens, opts, norm, scale, formatFn, vbW, vbH, drawValueTags);
    var step = frame.plotW / n;
    var geom = { vbW: vbW, vbH: vbH, padL: frame.padL, padT: frame.padT, plotW: frame.plotW, plotH: frame.plotH, step: step, bandW: Math.max(step, 3), n: n };
    var highlightBand = paintAllStackedColumns(svg, tokens, opts, norm, geom, scale.max, formatFn, frame.seriesGroups, drawValueTags);

    bindStackedHover(svg, highlightBand, geom, buildStackedTooltipRenderer({
      tooltipLabels: tooltipLabels, series: norm.series, colTotals: norm.colTotals,
      rawFormatOpt: rawFormatOpt, tooltipFormatOpt: tooltipFormatOpt,
      unit: opts && opts.unit ? String(opts.unit) : '', tokens: tokens
    }), tokens);

    if (frame.seriesGroups) bindSeriesLegendHover(frame.seriesGroups);
    drawXAxisLabels(svg, tokens, labels, frame.padL, frame.padT + frame.plotH + 9, step, frame.plotW, false, Boolean(opts && opts.ensureLastTick));
    el.appendChild(svg);
  }

  Charts.stackedBar = stackedBar;
})(typeof window !== 'undefined' ? window : globalThis);

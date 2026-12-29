/* Antigravity Token Dashboard - Single-Day Adaptive 24-Hour Heatmap Bar Chart */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var formatTooltipValue = H.formatTooltipValue;
  var compactFormatter = H.compactFormatter;
  var emptyMessage = H.emptyMessage;
  var addTipRow = H.addTipRow;
  var addTipTitle = H.addTipTitle;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var attachPlotHover = H.attachPlotHover;
  var niceScale = H.niceScale;
  var computeLeftPad = H.computeLeftPad;
  var drawGridAndYAxis = H.drawGridAndYAxis;

  function parseSingleDayValues(rawVals, nC) {
    var vals = new Array(nC);
    var maxVal = 0;
    var maxIdx = -1;
    var total = 0;
    for (var i = 0; i < nC; i++) {
      var v = Math.max(0, safeNumber(rawVals[i]));
      vals[i] = v;
      total += v;
      if (v > maxVal) {
        maxVal = v;
        maxIdx = i;
      }
    }
    return { vals: vals, maxVal: maxVal, maxIdx: maxIdx, total: total };
  }

  function renderSingleDayBarsAndAxis(svg, tokens, cols, parsed, pal, geom, formatFn) {
    var barW = Math.max(6, Math.min(26, geom.step * 0.64));
    var barRx = Math.min(4.5, barW * 0.25);
    var colStepLabel = geom.step >= 22 ? 1 : geom.step >= 14 ? 2 : 3;
    var fills = new Array(geom.nC);

    for (var c = 0; c < geom.nC; c++) {
      var val = parsed.vals[c];
      var cx = geom.padL + (c + 0.5) * geom.step;
      var band = typeof H.resolveBandIndex === 'function'
        ? H.resolveBandIndex(c, geom.bandSize, geom.bandCount)
        : (geom.bandSize > 0 ? String(Math.min(geom.bandCount - 1, Math.floor(c / geom.bandSize))) : null);
      var fill = (val > 0 && parsed.maxVal > 0)
        ? H.lerpColor(0.04 + 0.96 * Math.pow(val / parsed.maxVal, 0.62), pal.stops)
        : pal.zeroFill;
      fills[c] = fill;

      if (val > 0) {
        var bh = Math.max(3, Math.min(geom.plotH, (val / geom.scaleMax) * geom.plotH));
        var by = geom.yBase - bh;
        svg.appendChild(createSvgEl('rect', {
          x: (cx - barW / 2).toFixed(1), y: by.toFixed(1), width: barW.toFixed(1), height: bh.toFixed(1),
          rx: Math.min(barRx, bh / 2).toFixed(1), fill: fill, 'data-band': band
        }));
        if (c === parsed.maxIdx) {
          svg.appendChild(createSvgEl('text', {
            x: cx.toFixed(1), y: Math.max(11, by - 6).toFixed(1), 'text-anchor': 'middle',
            fill: tokens.text, 'font-size': '10.5', 'font-weight': '650', 'font-family': 'inherit',
            'data-band': band, style: 'font-variant-numeric: tabular-nums'
          }, formatFn(val)));
        }
      }

      if (c % colStepLabel === 0 || c === geom.nC - 1) {
        svg.appendChild(createSvgEl('text', {
          x: cx.toFixed(1), y: (geom.yBase + 16).toFixed(1), 'text-anchor': 'middle',
          fill: val > 0 ? tokens.text : tokens.muted, 'font-size': '10.5',
          'font-weight': c === parsed.maxIdx ? '650' : null, 'font-family': 'inherit',
          'data-band': band, style: 'font-variant-numeric: tabular-nums'
        }, String(cols[c])));
      }
    }
    return fills;
  }

  function bindSingleDayHover(svg, hoverBand, geom, tipCfg, tokens) {
    attachPlotHover(
      svg, geom.vbW, geom.vbH,
      function (svgX, svgY) {
        if (svgX < geom.padL || svgX > geom.padL + geom.plotW || svgY < geom.padT || svgY > geom.yBase) return -1;
        return Math.min(geom.nC - 1, Math.max(0, Math.floor((svgX - geom.padL) / geom.step)));
      },
      function (idx) {
        if (idx < 0) { hoverBand.setAttribute('opacity', '0'); return; }
        hoverBand.setAttribute('x', (geom.padL + idx * geom.step).toFixed(1));
        hoverBand.setAttribute('opacity', '1');
      },
      function (tip, idx) {
        var cName = String(tipCfg.cols[idx]).trim();
        var colLabel = typeof tipCfg.formatColLabel === 'function'
          ? tipCfg.formatColLabel(tipCfg.cols[idx], idx)
          : (/^\d{1,2}$/.test(cName) ? (cName.padStart(2, '0') + ':00') : String(tipCfg.cols[idx]));
        addTipTitle(tip, (tipCfg.dayLabel ? (tipCfg.dayLabel + ' ') : '') + colLabel);
        var v = tipCfg.vals[idx];
        var pct = tipCfg.total > 0 ? (v / tipCfg.total) * 100 : 0;
        var shareTxt = (tipCfg.total > 0 && v > 0) ? (' (' + (pct < 0.1 ? '<0.1%' : pct.toFixed(1) + '%') + ')') : '';
        addTipRow(
          tip,
          tipCfg.metricLabel,
          formatTooltipValue(v, tipCfg.rawFormatOpt, tipCfg.unit, tipCfg.tooltipFormatOpt) + shareTxt,
          v > 0 ? tipCfg.fills[idx] : tokens.muted
        );
        if (tipCfg.secVals && tipCfg.secLabel) {
          var sv = Math.max(0, safeNumber(tipCfg.secVals[idx]));
          addTipRow(tip, tipCfg.secLabel, formatTooltipValue(sv, tipCfg.secFormatOpt, tipCfg.secUnit), tokens.muted);
        }
      },
      tokens
    );
  }

  function heatmapSingleDay(el, opts) {
    var vbW = resolveWidth(el, opts, 660, 320);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var cols = opts && Array.isArray(opts.cols) && opts.cols.length ? opts.cols : H.DEFAULT_HEAT_COLS;
    var rawVals = opts && Array.isArray(opts.values) ? opts.values : [];
    var parsed = parseSingleDayValues(rawVals, cols.length);
    if (!cols.length || parsed.total <= 0) { renderEmpty(el, tokens, vbW, 184, emptyMessage(opts)); return; }

    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var formatFn = compactFormatter(rawFormatOpt);
    var vbH = 192;
    var padT = 22;
    var scale = niceScale(parsed.maxVal, 3, Boolean(opts && opts.integerTicks));
    var padL = computeLeftPad(scale, formatFn, vbW, 10);
    var plotW = Math.max(60, vbW - padL - 10);
    var plotH = Math.max(60, vbH - padT - 26);
    var bandSize = opts && Number(opts.bandSize) > 0 ? Math.floor(Number(opts.bandSize)) : (opts && opts.bandSize === 0 ? 0 : 6);
    var bandCount = opts && Number(opts.bandCount) > 0 ? Math.floor(Number(opts.bandCount)) : (bandSize > 0 ? Math.max(1, Math.ceil(cols.length / bandSize)) : 0);
    var geom = {
      vbW: vbW, vbH: vbH, padL: padL, padT: padT, plotW: plotW, plotH: plotH,
      yBase: padT + plotH, nC: cols.length, step: plotW / cols.length, scaleMax: scale.max,
      bandSize: bandSize, bandCount: bandCount
    };

    var svg = createResponsiveSvg(vbW, vbH);
    drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn);
    var hoverBand = createSvgEl('rect', {
      x: 0, y: padT, width: geom.step.toFixed(1), height: plotH, rx: 4,
      fill: tokens.light ? 'rgba(24, 24, 27, 0.05)' : 'rgba(255, 255, 255, 0.075)', opacity: '0', 'pointer-events': 'none'
    });
    svg.appendChild(hoverBand);

    var fills = renderSingleDayBarsAndAxis(svg, tokens, cols, parsed, Charts.getHeatmapPalette(tokens.light), geom, formatFn);
    bindSingleDayHover(svg, hoverBand, geom, {
      cols: cols, vals: parsed.vals, total: parsed.total, fills: fills,
      dayLabel: opts && opts.dayLabel ? String(opts.dayLabel) : '',
      rawFormatOpt: rawFormatOpt, tooltipFormatOpt: opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null,
      formatColLabel: opts && typeof opts.formatColLabel === 'function' ? opts.formatColLabel : null,
      unit: opts && opts.unit ? String(opts.unit) : '',
      metricLabel: opts && opts.metricLabel ? String(opts.metricLabel) : '数值',
      secVals: opts && Array.isArray(opts.secondaryValues) ? opts.secondaryValues : null,
      secLabel: opts && opts.secondaryLabel ? String(opts.secondaryLabel) : '',
      secUnit: opts && opts.secondaryUnit ? String(opts.secondaryUnit) : '',
      secFormatOpt: opts && typeof opts.secondaryFormat === 'function' ? opts.secondaryFormat : null
    }, tokens);
    el.appendChild(svg);
  }

  Charts.heatmapSingleDay = heatmapSingleDay;
})(typeof window !== 'undefined' ? window : globalThis);

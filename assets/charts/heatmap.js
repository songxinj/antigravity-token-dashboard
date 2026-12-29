/* Antigravity Token Dashboard - Activity Matrix Heatmap Chart & Lavender Palette */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var getThemeTokens = H.getThemeTokens;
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
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;
  var attachPlotHover = H.attachPlotHover;

  var DEFAULT_ROWS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  var DEFAULT_COLS = [
    '00', '01', '02', '03', '04', '05', '06', '07',
    '08', '09', '10', '11', '12', '13', '14', '15',
    '16', '17', '18', '19', '20', '21', '22', '23'
  ];

  function lerpColor(t, stops) {
    var clamped = Math.max(0, Math.min(1, t));
    var seg = clamped * (stops.length - 1);
    var idx = Math.min(stops.length - 2, Math.floor(seg));
    var f = seg - idx;
    var a = stops[idx];
    var b = stops[idx + 1];
    var r = Math.round(a[0] + (b[0] - a[0]) * f);
    var g = Math.round(a[1] + (b[1] - a[1]) * f);
    var bl = Math.round(a[2] + (b[2] - a[2]) * f);
    return 'rgb(' + r + ',' + g + ',' + bl + ')';
  }

  function getHeatmapPalette(isLight) {
    var light = isLight === undefined ? getThemeTokens().light : Boolean(isLight);
    var stops = light
      ? [[239, 234, 253], [207, 194, 251], [165, 139, 249], [108, 92, 231], [75, 59, 181]]
      : [[28, 26, 48], [51, 43, 94], [89, 72, 168], [165, 139, 249], [224, 215, 255]];
    var zeroFill = light ? 'rgba(24, 24, 27, 0.045)' : 'rgba(255, 255, 255, 0.05)';
    var zeroStroke = light ? 'rgba(24, 24, 27, 0.07)' : 'rgba(255, 255, 255, 0.08)';
    var swatches = [zeroFill];
    for (var s = 1; s <= 5; s++) {
      swatches.push(lerpColor(0.04 + 0.96 * Math.pow(s / 5, 0.62), stops));
    }
    return { stops: stops, zeroFill: zeroFill, zeroStroke: zeroStroke, swatches: swatches };
  }

  function normalizeHeatmapMatrix(values, nR, nC) {
    var maxVal = 0;
    var total = 0;
    var matrix = new Array(nR);
    for (var r = 0; r < nR; r++) {
      var rowArr = new Array(nC);
      var srcRow = Array.isArray(values[r]) ? values[r] : [];
      for (var c = 0; c < nC; c++) {
        var v = Math.max(0, safeNumber(srcRow[c]));
        rowArr[c] = v;
        total += v;
        if (v > maxVal) maxVal = v;
      }
      matrix[r] = rowArr;
    }
    return { matrix: matrix, maxVal: maxVal, total: total };
  }

  function resolveBandIndex(colIdx, bandSize, bandCount) {
    if (!(bandSize > 0) || !(bandCount > 0)) return null;
    return String(Math.min(bandCount - 1, Math.floor(colIdx / bandSize)));
  }

  function renderHeatmapCells(svg, tokens, rows, cols, matrix, maxVal, pal, geom) {
    var colStepLabel = geom.cellW >= 20 ? 1 : geom.cellW >= 13 ? 2 : 3;
    for (var col = 0; col < geom.nC; col++) {
      if (col % colStepLabel !== 0 && col !== geom.nC - 1) continue;
      svg.appendChild(createSvgEl('text', {
        x: (geom.padL + col * geom.pitchX + geom.cellW / 2).toFixed(1),
        y: geom.padT - 8,
        'text-anchor': 'middle',
        fill: tokens.muted,
        'font-size': '10.5',
        'font-family': 'inherit',
        'data-band': resolveBandIndex(col, geom.bandSize, geom.bandCount),
        style: 'font-variant-numeric: tabular-nums'
      }, String(cols[col])));
    }

    var cellFills = new Array(geom.nR * geom.nC);
    for (var row = 0; row < geom.nR; row++) {
      var y = geom.padT + row * geom.pitchY;
      svg.appendChild(createSvgEl('text', {
        x: geom.padL - 9, y: (y + geom.cellH / 2).toFixed(1), 'text-anchor': 'end', 'dominant-baseline': 'central',
        fill: tokens.muted, 'font-size': '11', 'font-family': 'inherit'
      }, truncateText(rows[row], geom.padL - 12, 11)));

      for (var cIdx = 0; cIdx < geom.nC; cIdx++) {
        var val = matrix[row][cIdx];
        var fill = (val > 0 && maxVal > 0)
          ? lerpColor(0.04 + 0.96 * Math.pow(val / maxVal, 0.62), pal.stops)
          : pal.zeroFill;
        cellFills[row * geom.nC + cIdx] = fill;
        svg.appendChild(createSvgEl('rect', {
          x: (geom.padL + cIdx * geom.pitchX).toFixed(1), y: y.toFixed(1),
          width: geom.cellW.toFixed(1), height: geom.cellH, rx: geom.cellRx, fill: fill,
          stroke: val > 0 ? null : pal.zeroStroke, 'stroke-width': val > 0 ? null : '0.75',
          'data-band': resolveBandIndex(cIdx, geom.bandSize, geom.bandCount)
        }));
      }
    }
    return cellFills;
  }

  function renderHeatmapInlineLegend(svg, tokens, pal, maxVal, formatFn, geom) {
    var legY = geom.vbH - 18;
    var swW = 12;
    var swH = 10;
    var swGap = 3;
    var maxTxt = '多 (' + formatFn(maxVal) + ')';
    var maxTxtW = Math.ceil(estimateTextWidth(maxTxt, 10.5) * 1.12);
    var legRight = geom.vbW - geom.padR;
    var swStartX = Math.max(geom.padL + 16, legRight - maxTxtW - 8 - 6 * (swW + swGap));

    svg.appendChild(createSvgEl('text', {
      x: swStartX - 6, y: legY + swH / 2, 'text-anchor': 'end', 'dominant-baseline': 'central',
      fill: tokens.muted, 'font-size': '10.5', 'font-family': 'inherit'
    }, '少'));

    for (var sw = 0; sw <= 5; sw++) {
      svg.appendChild(createSvgEl('rect', {
        x: (swStartX + sw * (swW + swGap)).toFixed(1), y: legY, width: swW, height: swH, rx: 2.5,
        fill: pal.swatches[sw], stroke: sw === 0 ? pal.zeroStroke : null, 'stroke-width': sw === 0 ? '0.75' : null
      }));
    }

    svg.appendChild(createSvgEl('text', {
      x: legRight, y: legY + swH / 2, 'text-anchor': 'end', 'dominant-baseline': 'central',
      fill: tokens.muted, 'font-size': '10.5', 'font-family': 'inherit'
    }, maxTxt));
  }

  function bindMatrixHover(svg, geom, tipCfg, tokens) {
    var hoverBox = createSvgEl('rect', {
      x: 0, y: 0, width: geom.cellW.toFixed(1), height: geom.cellH, rx: geom.cellRx,
      fill: 'none', stroke: tokens.text, 'stroke-width': '1.6', opacity: '0', 'pointer-events': 'none'
    });
    svg.appendChild(hoverBox);

    attachPlotHover(
      svg, geom.vbW, geom.vbH,
      function (svgX, svgY) {
        if (svgX < geom.padL || svgX > geom.padL + geom.actualGridW || svgY < geom.padT || svgY > geom.padT + geom.actualGridH) return -1;
        var colIdx = Math.min(geom.nC - 1, Math.max(0, Math.floor((svgX - geom.padL) / geom.pitchX)));
        var rowIdx = Math.min(geom.nR - 1, Math.max(0, Math.floor((svgY - geom.padT) / geom.pitchY)));
        return rowIdx * geom.nC + colIdx;
      },
      function (idx) {
        if (idx < 0) { hoverBox.setAttribute('opacity', '0'); return; }
        var rIdx = Math.floor(idx / geom.nC);
        var cIdx = idx % geom.nC;
        hoverBox.setAttribute('x', (geom.padL + cIdx * geom.pitchX).toFixed(1));
        hoverBox.setAttribute('y', (geom.padT + rIdx * geom.pitchY).toFixed(1));
        hoverBox.setAttribute('opacity', '1');
      },
      function (tip, idx) {
        var rIdx = Math.floor(idx / geom.nC);
        var cIdx = idx % geom.nC;
        var cName = String(tipCfg.cols[cIdx]).trim();
        var colLabel = typeof tipCfg.formatColLabel === 'function'
          ? tipCfg.formatColLabel(tipCfg.cols[cIdx], cIdx)
          : (/^\d{1,2}$/.test(cName) ? (cName.padStart(2, '0') + ':00') : String(tipCfg.cols[cIdx]));
        addTipTitle(tip, String(tipCfg.rows[rIdx]) + ' ' + colLabel);
        var v = tipCfg.matrix[rIdx][cIdx];
        var pct = tipCfg.total > 0 ? (v / tipCfg.total) * 100 : 0;
        var shareTxt = (tipCfg.total > 0 && v > 0) ? (' (' + (pct < 0.1 ? '<0.1%' : pct.toFixed(1) + '%') + ')') : '';
        addTipRow(
          tip,
          tipCfg.metricLabel,
          formatTooltipValue(v, tipCfg.rawFormatOpt, tipCfg.unit, tipCfg.tooltipFormatOpt) + shareTxt,
          v > 0 ? tipCfg.cellFills[idx] : tokens.muted
        );
        if (tipCfg.secValues && Array.isArray(tipCfg.secValues[rIdx]) && tipCfg.secLabel) {
          var sv = Math.max(0, safeNumber(tipCfg.secValues[rIdx][cIdx]));
          addTipRow(tip, tipCfg.secLabel, formatTooltipValue(sv, tipCfg.secFormatOpt, tipCfg.secUnit), tokens.muted);
        }
      },
      tokens
    );
  }

  function computeHeatmapGeometry(vbW, nR, nC, hideLegend, opts) {
    var padL = 40;
    var padR = 6;
    var padT = 22;
    var padB = hideLegend ? 6 : 34;
    var gridW = Math.max(40, vbW - padL - padR);
    var gap = gridW >= 760 ? 5 : gridW >= 520 ? 4 : 3;
    var cellW = Math.max(8, (gridW - (nC - 1) * gap) / nC);
    var cellH = Math.max(15, Math.min(30, Math.round(cellW * 0.88)));
    var actualGridW = nC * cellW + (nC - 1) * gap;
    var actualGridH = nR * cellH + (nR - 1) * gap;
    var bandSize = opts && Number(opts.bandSize) > 0 ? Math.floor(Number(opts.bandSize)) : (opts && opts.bandSize === 0 ? 0 : 6);
    var bandCount = opts && Number(opts.bandCount) > 0 ? Math.floor(Number(opts.bandCount)) : (bandSize > 0 ? Math.max(1, Math.ceil(nC / bandSize)) : 0);
    return {
      vbW: vbW, vbH: padT + actualGridH + padB, padL: padL, padR: padR, padT: padT,
      nR: nR, nC: nC, cellW: cellW, cellH: cellH, bandSize: bandSize, bandCount: bandCount,
      pitchX: cellW + gap, pitchY: cellH + gap, actualGridW: actualGridW, actualGridH: actualGridH,
      cellRx: Math.min(5, cellW * 0.22).toFixed(1)
    };
  }

  function heatmap(el, opts) {
    var vbW = resolveWidth(el, opts, 660, 320);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rows = opts && Array.isArray(opts.rows) && opts.rows.length ? opts.rows : DEFAULT_ROWS;
    var cols = opts && Array.isArray(opts.cols) && opts.cols.length ? opts.cols : DEFAULT_COLS;
    var values = opts && Array.isArray(opts.values) ? opts.values : [];
    var norm = normalizeHeatmapMatrix(values, rows.length, cols.length);
    if (!rows.length || !cols.length || norm.total <= 0) {
      renderEmpty(el, tokens, vbW, 200, emptyMessage(opts));
      return;
    }

    var hideLegend = Boolean(opts && opts.hideLegend);
    var geom = computeHeatmapGeometry(vbW, rows.length, cols.length, hideLegend, opts);
    var svg = createResponsiveSvg(geom.vbW, geom.vbH);
    var pal = getHeatmapPalette(tokens.light);
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var cellFills = renderHeatmapCells(svg, tokens, rows, cols, norm.matrix, norm.maxVal, pal, geom);

    bindMatrixHover(svg, geom, {
      rows: rows, cols: cols, matrix: norm.matrix, total: norm.total, cellFills: cellFills,
      rawFormatOpt: rawFormatOpt,
      tooltipFormatOpt: opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null,
      formatColLabel: opts && typeof opts.formatColLabel === 'function' ? opts.formatColLabel : null,
      unit: opts && opts.unit ? String(opts.unit) : '',
      metricLabel: opts && typeof opts.metricLabel === 'string' && opts.metricLabel ? opts.metricLabel : '数值',
      secValues: opts && Array.isArray(opts.secondaryValues) ? opts.secondaryValues : null,
      secLabel: opts && typeof opts.secondaryLabel === 'string' && opts.secondaryLabel ? opts.secondaryLabel : '',
      secUnit: opts && opts.secondaryUnit ? String(opts.secondaryUnit) : '',
      secFormatOpt: opts && typeof opts.secondaryFormat === 'function' ? opts.secondaryFormat : null
    }, tokens);

    if (!hideLegend) renderHeatmapInlineLegend(svg, tokens, pal, norm.maxVal, compactFormatter(rawFormatOpt), geom);
    el.appendChild(svg);
  }

  H.DEFAULT_HEAT_COLS = DEFAULT_COLS;
  H.resolveBandIndex = resolveBandIndex;
  H.lerpColor = lerpColor;
  Charts.heatmap = heatmap;
  Charts.getHeatmapPalette = getHeatmapPalette;
})(typeof window !== 'undefined' ? window : globalThis);

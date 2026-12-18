/* Antigravity Token Dashboard - Activity Matrix Heatmap Chart */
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
  var niceScale = H.niceScale;
  var computeLeftPad = H.computeLeftPad;
  var drawGridAndYAxis = H.drawGridAndYAxis;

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

  // 统一柔薰衣草单色热力阶梯（深/亮双主题，与看板主色协调，类 GitHub 贡献图质感）
  function getHeatmapPalette(isLight) {
    var light = isLight === undefined ? getThemeTokens().light : Boolean(isLight);
    var stops = light
      ? [
          [239, 234, 253], // #efeafd
          [207, 194, 251], // #cfc2fb
          [165, 139, 249], // #a58bf9
          [108, 92, 231],  // #6c5ce7
          [75, 59, 181]    // #4b3bb5
        ]
      : [
          [28, 26, 48],    // #1c1a30
          [51, 43, 94],    // #332b5e
          [89, 72, 168],   // #5948a8
          [165, 139, 249], // #a58bf9
          [224, 215, 255]  // #e0d7ff
        ];
    var zeroFill = light ? 'rgba(24, 24, 27, 0.045)' : 'rgba(255, 255, 255, 0.05)';
    var zeroStroke = light ? 'rgba(24, 24, 27, 0.07)' : 'rgba(255, 255, 255, 0.08)';
    var swatches = [zeroFill];
    for (var s = 1; s <= 5; s++) {
      swatches.push(lerpColor(0.04 + 0.96 * Math.pow(s / 5, 0.62), stops));
    }
    return {
      stops: stops,
      zeroFill: zeroFill,
      zeroStroke: zeroStroke,
      swatches: swatches
    };
  }

  function heatmap(el, opts) {
    var vbW = resolveWidth(el, opts, 660, 320);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rows = opts && Array.isArray(opts.rows) && opts.rows.length
      ? opts.rows
      : ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
    var cols = opts && Array.isArray(opts.cols) && opts.cols.length
      ? opts.cols
      : [
          '00', '01', '02', '03', '04', '05', '06', '07',
          '08', '09', '10', '11', '12', '13', '14', '15',
          '16', '17', '18', '19', '20', '21', '22', '23'
        ];
    var values = opts && Array.isArray(opts.values) ? opts.values : [];
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var formatFn = compactFormatter(rawFormatOpt);
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var heatMetricLabel = opts && typeof opts.metricLabel === 'string' && opts.metricLabel ? opts.metricLabel : 'Token 用量';
    var secValues = opts && Array.isArray(opts.secondaryValues) ? opts.secondaryValues : null;
    var secLabel = opts && typeof opts.secondaryLabel === 'string' && opts.secondaryLabel ? opts.secondaryLabel : '';
    var secUnit = opts && opts.secondaryUnit ? String(opts.secondaryUnit) : '';
    var secFormatOpt = opts && typeof opts.secondaryFormat === 'function' ? opts.secondaryFormat : null;
    var hideLegend = Boolean(opts && opts.hideLegend);

    var nR = rows.length;
    var nC = cols.length;

    var maxVal = 0;
    var total = 0;
    var matrix = [];
    for (var r = 0; r < nR; r++) {
      var rowArr = [];
      var srcRow = Array.isArray(values[r]) ? values[r] : [];
      for (var c = 0; c < nC; c++) {
        var v = Math.max(0, safeNumber(srcRow[c]));
        rowArr.push(v);
        total += v;
        if (v > maxVal) maxVal = v;
      }
      matrix.push(rowArr);
    }

    if (!nR || !nC || total <= 0) {
      renderEmpty(el, tokens, vbW, 200, emptyMessage(opts));
      return;
    }

    var padL = 40;
    var padR = 6;
    var padT = 22;
    var padB = hideLegend ? 6 : 34;
    var gridW = Math.max(40, vbW - padL - padR);
    var gap = gridW >= 760 ? 5 : gridW >= 520 ? 4 : 3;
    var cellW = Math.max(8, (gridW - (nC - 1) * gap) / nC);
    var actualGridW = nC * cellW + (nC - 1) * gap;
    // 保持单元格接近正方形（宽屏下不超过 30px 高，避免拉成扁条）
    var cellH = Math.max(15, Math.min(30, Math.round(cellW * 0.88)));
    var actualGridH = nR * cellH + (nR - 1) * gap;
    var vbH = padT + actualGridH + padB;
    var pitchX = cellW + gap;
    var pitchY = cellH + gap;
    var cellRx = Math.min(5, cellW * 0.22).toFixed(1);

    var svg = createResponsiveSvg(vbW, vbH);

    var pal = getHeatmapPalette(tokens.light);
    var stops = pal.stops;
    var zeroFill = pal.zeroFill;
    var zeroStroke = pal.zeroStroke;
    var colStepLabel = cellW >= 20 ? 1 : cellW >= 13 ? 2 : 3;

    // Column labels
    for (var col = 0; col < nC; col++) {
      if (col % colStepLabel !== 0 && col !== nC - 1) continue;
      var cx = padL + col * pitchX + cellW / 2;
      svg.appendChild(createSvgEl('text', {
        x: cx.toFixed(1),
        y: padT - 8,
        'text-anchor': 'middle',
        fill: tokens.muted,
        'font-size': '10.5',
        'font-family': 'inherit',
        'data-band': String(Math.min(3, Math.floor(col / 6))),
        style: 'font-variant-numeric: tabular-nums'
      }, String(cols[col])));
    }

    // Rows & cells (zero per-cell listeners)
    var cellFills = new Array(nR * nC);
    for (var row = 0; row < nR; row++) {
      var y = padT + row * pitchY;
      svg.appendChild(createSvgEl('text', {
        x: padL - 9,
        y: (y + cellH / 2).toFixed(1),
        'text-anchor': 'end',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '11',
        'font-family': 'inherit'
      }, truncateText(rows[row], padL - 12, 11)));

      for (var cIdx = 0; cIdx < nC; cIdx++) {
        var val = matrix[row][cIdx];
        var x = padL + cIdx * pitchX;
        var fill = zeroFill;
        if (val > 0 && maxVal > 0) {
          var t = 0.04 + 0.96 * Math.pow(val / maxVal, 0.62);
          fill = lerpColor(t, stops);
        }
        cellFills[row * nC + cIdx] = fill;

        svg.appendChild(createSvgEl('rect', {
          x: x.toFixed(1),
          y: y.toFixed(1),
          width: cellW.toFixed(1),
          height: cellH,
          rx: cellRx,
          fill: fill,
          stroke: val > 0 ? null : zeroStroke,
          'stroke-width': val > 0 ? null : '0.75',
          'data-band': String(Math.min(3, Math.floor(cIdx / 6)))
        }));
      }
    }

    // Single reusable cell stroke highlight
    var hoverBox = createSvgEl('rect', {
      x: 0,
      y: 0,
      width: cellW.toFixed(1),
      height: cellH,
      rx: cellRx,
      fill: 'none',
      stroke: tokens.text,
      'stroke-width': '1.6',
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(hoverBox);

    attachPlotHover(
      svg,
      vbW,
      vbH,
      function (svgX, svgY) {
        if (svgX < padL || svgX > padL + actualGridW || svgY < padT || svgY > padT + actualGridH) return -1;
        var colIdx = Math.min(nC - 1, Math.max(0, Math.floor((svgX - padL) / pitchX)));
        var rowIdx = Math.min(nR - 1, Math.max(0, Math.floor((svgY - padT) / pitchY)));
        return rowIdx * nC + colIdx;
      },
      function (idx) {
        if (idx < 0) {
          hoverBox.setAttribute('opacity', '0');
        } else {
          var rIdx = Math.floor(idx / nC);
          var cIdx = idx % nC;
          hoverBox.setAttribute('x', (padL + cIdx * pitchX).toFixed(1));
          hoverBox.setAttribute('y', (padT + rIdx * pitchY).toFixed(1));
          hoverBox.setAttribute('opacity', '1');
        }
      },
      function (tip, idx) {
        var rIdx = Math.floor(idx / nC);
        var cIdx = idx % nC;
        var rName = rows[rIdx];
        var cName = cols[cIdx];
        var v = matrix[rIdx][cIdx];
        var cColor = cellFills[idx];
        var hourTxt = /^\d{1,2}$/.test(String(cName).trim())
          ? String(cName).trim().padStart(2, '0') + ':00'
          : String(cName);
        addTipTitle(tip, String(rName) + ' ' + hourTxt);
        var shareTxt = total > 0 && v > 0
          ? ' (' + ((v / total) * 100 < 0.1 ? '<0.1%' : ((v / total) * 100).toFixed(1) + '%') + ')'
          : '';
        addTipRow(
          tip,
          heatMetricLabel,
          formatTooltipValue(v, rawFormatOpt, unit, tooltipFormatOpt) + shareTxt,
          v > 0 ? cColor : tokens.muted
        );
        if (secValues && Array.isArray(secValues[rIdx]) && secLabel) {
          var sv = Math.max(0, safeNumber(secValues[rIdx][cIdx]));
          addTipRow(
            tip,
            secLabel,
            formatTooltipValue(sv, secFormatOpt, secUnit),
            tokens.muted
          );
        }
      },
      tokens
    );

    if (!hideLegend) {
      // Color scale legend at bottom-right
      var legY = vbH - 18;
      var swatches = 5;
      var swW = 12;
      var swH = 10;
      var swGap = 3;
      var maxTxt = '多 (' + formatFn(maxVal) + ')';
      var maxTxtW = Math.ceil(estimateTextWidth(maxTxt, 10.5) * 1.12);
      var legRight = vbW - padR;
      var swStartX = Math.max(padL + 16, legRight - maxTxtW - 8 - (swatches + 1) * (swW + swGap));

      svg.appendChild(createSvgEl('text', {
        x: swStartX - 6,
        y: legY + swH / 2,
        'text-anchor': 'end',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '10.5',
        'font-family': 'inherit'
      }, '少'));

      for (var sw = 0; sw <= swatches; sw++) {
        svg.appendChild(createSvgEl('rect', {
          x: (swStartX + sw * (swW + swGap)).toFixed(1),
          y: legY,
          width: swW,
          height: swH,
          rx: 2.5,
          fill: pal.swatches[sw],
          stroke: sw === 0 ? zeroStroke : null,
          'stroke-width': sw === 0 ? '0.75' : null
        }));
      }

      svg.appendChild(createSvgEl('text', {
        x: legRight,
        y: legY + swH / 2,
        'text-anchor': 'end',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '10.5',
        'font-family': 'inherit'
      }, maxTxt));
    }

    el.appendChild(svg);
  }


  // 单日自适应 24 小时视图（与看板原生柱图同风格：网格线 + Y 轴刻度 + 靛蓝热力柱 + 峰值标注）
  function heatmapSingleDay(el, opts) {
    var vbW = resolveWidth(el, opts, 660, 320);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var cols = opts && Array.isArray(opts.cols) && opts.cols.length
      ? opts.cols
      : [
          '00', '01', '02', '03', '04', '05', '06', '07',
          '08', '09', '10', '11', '12', '13', '14', '15',
          '16', '17', '18', '19', '20', '21', '22', '23'
        ];
    var rawVals = opts && Array.isArray(opts.values) ? opts.values : [];
    var secVals = opts && Array.isArray(opts.secondaryValues) ? opts.secondaryValues : null;
    var dayLabel = opts && opts.dayLabel ? String(opts.dayLabel) : '';
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var formatFn = compactFormatter(rawFormatOpt);
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var metricLabel = opts && opts.metricLabel ? String(opts.metricLabel) : 'Token 用量';
    var secLabel = opts && opts.secondaryLabel ? String(opts.secondaryLabel) : '';
    var secUnit = opts && opts.secondaryUnit ? String(opts.secondaryUnit) : '';
    var secFormatOpt = opts && typeof opts.secondaryFormat === 'function' ? opts.secondaryFormat : null;
    var integerTicks = Boolean(opts && opts.integerTicks);

    var nC = cols.length;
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

    if (!nC || total <= 0) {
      renderEmpty(el, tokens, vbW, 184, emptyMessage(opts));
      return;
    }

    var vbH = 192;
    var padT = 22;
    var padB = 26;
    var padR = 10;
    var scale = niceScale(maxVal, 3, integerTicks);
    var padL = computeLeftPad(scale, formatFn, vbW, padR);
    var plotW = Math.max(60, vbW - padL - padR);
    var plotH = Math.max(60, vbH - padT - padB);
    var yBase = padT + plotH;

    var svg = createResponsiveSvg(vbW, vbH);
    drawGridAndYAxis(svg, tokens, padL, padT, plotW, plotH, scale, formatFn);

    var step = plotW / nC;
    var barW = Math.max(6, Math.min(26, step * 0.64));
    var barRx = Math.min(4.5, barW * 0.25);
    var pal = getHeatmapPalette(tokens.light);
    var colStepLabel = step >= 22 ? 1 : step >= 14 ? 2 : 3;

    // 悬停柔和高亮列带（置底，与看板柱图统一）
    var hoverBand = createSvgEl('rect', {
      x: 0,
      y: padT,
      width: step.toFixed(1),
      height: plotH,
      rx: 4,
      fill: tokens.light ? 'rgba(24, 24, 27, 0.05)' : 'rgba(255, 255, 255, 0.075)',
      opacity: '0',
      'pointer-events': 'none'
    });
    svg.appendChild(hoverBand);

    var fills = new Array(nC);
    for (var c = 0; c < nC; c++) {
      var val = vals[c];
      var cx = padL + (c + 0.5) * step;
      var bx = cx - barW / 2;
      var band = String(Math.min(3, Math.floor(c / 6)));
      var fill = pal.zeroFill;
      if (val > 0 && maxVal > 0) {
        fill = lerpColor(0.04 + 0.96 * Math.pow(val / maxVal, 0.62), pal.stops);
      }
      fills[c] = fill;

      if (val > 0) {
        var bh = Math.max(3, Math.min(plotH, (val / scale.max) * plotH));
        var by = yBase - bh;
        svg.appendChild(createSvgEl('rect', {
          x: bx.toFixed(1),
          y: by.toFixed(1),
          width: barW.toFixed(1),
          height: bh.toFixed(1),
          rx: Math.min(barRx, bh / 2).toFixed(1),
          fill: fill,
          'data-band': band
        }));

        if (c === maxIdx) {
          svg.appendChild(createSvgEl('text', {
            x: cx.toFixed(1),
            y: Math.max(11, by - 6).toFixed(1),
            'text-anchor': 'middle',
            fill: tokens.text,
            'font-size': '10.5',
            'font-weight': '650',
            'font-family': 'inherit',
            'data-band': band,
            style: 'font-variant-numeric: tabular-nums'
          }, formatFn(val)));
        }
      }

      if (c % colStepLabel === 0 || c === nC - 1) {
        svg.appendChild(createSvgEl('text', {
          x: cx.toFixed(1),
          y: (yBase + 16).toFixed(1),
          'text-anchor': 'middle',
          fill: val > 0 ? tokens.text : tokens.muted,
          'font-size': '10.5',
          'font-weight': c === maxIdx ? '650' : null,
          'font-family': 'inherit',
          'data-band': band,
          style: 'font-variant-numeric: tabular-nums'
        }, String(cols[c])));
      }
    }

    attachPlotHover(
      svg,
      vbW,
      vbH,
      function (svgX, svgY) {
        if (svgX < padL || svgX > padL + plotW || svgY < padT || svgY > yBase) return -1;
        return Math.min(nC - 1, Math.max(0, Math.floor((svgX - padL) / step)));
      },
      function (idx) {
        if (idx < 0) {
          hoverBand.setAttribute('opacity', '0');
        } else {
          hoverBand.setAttribute('x', (padL + idx * step).toFixed(1));
          hoverBand.setAttribute('opacity', '1');
        }
      },
      function (tip, idx) {
        var cName = cols[idx];
        var v = vals[idx];
        var hourTxt = /^\d{1,2}$/.test(String(cName).trim())
          ? String(cName).trim().padStart(2, '0') + ':00'
          : String(cName);
        addTipTitle(tip, (dayLabel ? (dayLabel + ' ') : '') + hourTxt);
        var shareTxt = total > 0 && v > 0
          ? ' (' + ((v / total) * 100 < 0.1 ? '<0.1%' : ((v / total) * 100).toFixed(1) + '%') + ')'
          : '';
        addTipRow(
          tip,
          metricLabel,
          formatTooltipValue(v, rawFormatOpt, unit, tooltipFormatOpt) + shareTxt,
          v > 0 ? fills[idx] : tokens.muted
        );
        if (secVals && secLabel) {
          var sv = Math.max(0, safeNumber(secVals[idx]));
          addTipRow(
            tip,
            secLabel,
            formatTooltipValue(sv, secFormatOpt, secUnit),
            tokens.muted
          );
        }
      },
      tokens
    );

    el.appendChild(svg);
  }

  Charts.heatmap = heatmap;
  Charts.heatmapSingleDay = heatmapSingleDay;
  Charts.getHeatmapPalette = getHeatmapPalette;
})(typeof window !== 'undefined' ? window : globalThis);

/* Antigravity Token Dashboard - Donut Chart Ring Geometry & Orchestrator */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var safeNumber = H.safeNumber;
  var safeColor = H.safeColor;
  var getActivePalette = H.getActivePalette;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var resolveWidth = H.resolveWidth;
  var compactFormatter = H.compactFormatter;
  var emptyMessage = H.emptyMessage;
  var clearAndPrepare = H.clearAndPrepare;
  var renderEmpty = H.renderEmpty;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;
  var hasActiveKey = H.hasActiveKey;
  var renderDonutLegend = H.renderDonutLegend;

  function describeAnnularSector(cx, cy, rOut, rIn, startA, endA) {
    var largeArc = endA - startA > Math.PI ? 1 : 0;
    var x1 = cx + rOut * Math.cos(startA);
    var y1 = cy + rOut * Math.sin(startA);
    var x2 = cx + rOut * Math.cos(endA);
    var y2 = cy + rOut * Math.sin(endA);
    var x3 = cx + rIn * Math.cos(endA);
    var y3 = cy + rIn * Math.sin(endA);
    var x4 = cx + rIn * Math.cos(startA);
    var y4 = cy + rIn * Math.sin(startA);

    return [
      'M', x1.toFixed(2), y1.toFixed(2),
      'A', rOut, rOut, 0, largeArc, 1, x2.toFixed(2), y2.toFixed(2),
      'L', x3.toFixed(2), y3.toFixed(2),
      'A', rIn, rIn, 0, largeArc, 0, x4.toFixed(2), y4.toFixed(2),
      'Z'
    ].join(' ');
  }

  function formatDonutPct(value, total) {
    var pctVal = total > 0 ? (value / total) * 100 : 0;
    if (pctVal > 0 && pctVal < 0.1) {
      return '<0.1%';
    }
    return pctVal.toFixed(1) + '%';
  }

  function renderDonutCenterSummary(svg, tokens, cx, cy, rIn, centerLabel, centerValue, centerSubValue) {
    function computeCenterFontSize(valStr, baseLarge) {
      var len = valStr.length;
      var fs = len > 11 ? 13 : len > 8 ? 15 : (baseLarge || 18);
      var maxCenterW = rIn * 1.82;
      var estW = estimateTextWidth(valStr, fs);
      if (estW > maxCenterW && estW > 0) {
        fs = Math.max(9.5, Math.floor(fs * (maxCenterW / estW) * 10) / 10);
      }
      return fs;
    }

    function fitFontSize(str, baseSize, maxW, minSize) {
      var fs = baseSize;
      var estW = estimateTextWidth(str, fs);
      if (estW > maxW && estW > 0) {
        fs = Math.max(minSize, Math.floor(fs * (maxW / estW) * 10) / 10);
      }
      return fs;
    }

    if (centerSubValue && (centerLabel || centerValue)) {
      var lines = [];
      if (centerLabel) {
        lines.push({ text: truncateText(centerLabel, rIn * 1.75, 11), fs: 11, fill: tokens.muted, weight: null });
      }
      if (centerValue) {
        var vFs = Math.min(17, computeCenterFontSize(centerValue, 17));
        lines.push({ text: centerValue, fs: vFs, fill: tokens.text, weight: '700' });
      }
      var subFs = fitFontSize(centerSubValue, 10.5, rIn * 1.8, 7.5);
      lines.push({ text: centerSubValue, fs: subFs, fill: tokens.muted, weight: null });
      var gapY = 3;
      var totalH = 0;
      for (var ln = 0; ln < lines.length; ln++) {
        totalH += lines[ln].fs * 1.12 + (ln > 0 ? gapY : 0);
      }
      var curY = cy - totalH / 2;
      for (var lm = 0; lm < lines.length; lm++) {
        var lh = lines[lm].fs * 1.12;
        if (lm > 0) curY += gapY;
        svg.appendChild(createSvgEl('text', {
          x: cx,
          y: (curY + lh / 2).toFixed(1),
          'text-anchor': 'middle',
          'dominant-baseline': 'central',
          fill: lines[lm].fill,
          'font-size': String(lines[lm].fs),
          'font-weight': lines[lm].weight,
          'font-family': 'inherit',
          style: 'font-variant-numeric: tabular-nums'
        }, lines[lm].text));
        curY += lh;
      }
    } else if (centerLabel && centerValue) {
      svg.appendChild(createSvgEl('text', {
        x: cx,
        y: cy - 11,
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '11.5',
        'font-family': 'inherit'
      }, truncateText(centerLabel, rIn * 1.75, 11.5)));

      svg.appendChild(createSvgEl('text', {
        x: cx,
        y: cy + 10,
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
        fill: tokens.text,
        'font-size': computeCenterFontSize(centerValue, 18),
        'font-weight': '700',
        'font-family': 'inherit'
      }, centerValue));
    } else if (centerValue || centerLabel || centerSubValue) {
      var singleCenterText = centerValue || centerLabel || centerSubValue;
      svg.appendChild(createSvgEl('text', {
        x: cx,
        y: cy,
        'text-anchor': 'middle',
        'dominant-baseline': 'central',
        fill: tokens.text,
        'font-size': computeCenterFontSize(singleCenterText, 16),
        'font-weight': '700',
        'font-family': 'inherit'
      }, singleCenterText));
    }
  }

  function donut(el, opts) {
    var vbW = resolveWidth(el, opts, 500, 280);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rawItems = opts && Array.isArray(opts.items) ? opts.items : [];
    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var tooltipFormatOpt = opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null;
    var legendFmt = compactFormatter(rawFormatOpt);
    var unit = opts && opts.unit ? String(opts.unit) : '';
    var centerLabel = opts && opts.centerLabel !== undefined && opts.centerLabel !== null ? String(opts.centerLabel) : '';
    var centerValue = opts && opts.centerValue !== undefined && opts.centerValue !== null ? String(opts.centerValue) : '';
    var centerSubValue = opts && opts.centerSubValue !== undefined && opts.centerSubValue !== null ? String(opts.centerSubValue) : '';
    var metricLabel = opts && typeof opts.metricLabel === 'string' && opts.metricLabel ? opts.metricLabel : '用量';
    var onItemClick = opts && typeof opts.onItemClick === 'function' ? opts.onItemClick : null;
    var useActiveKey = hasActiveKey(opts);
    var activeKey = useActiveKey ? opts.activeKey : null;
    var palette = getActivePalette(tokens);

    var items = [];
    var total = 0;
    for (var i = 0; i < rawItems.length; i++) {
      var it = rawItems[i] || {};
      var val = Math.max(0, safeNumber(it.value));
      if (val > 0) {
        total += val;
        items.push({
          name: String(it.name || 'unknown'),
          sub: it.sub ? String(it.sub) : '',
          extraRows: Array.isArray(it.extraRows) ? it.extraRows : null,
          value: val,
          color: safeColor(it.color, palette[items.length % palette.length]),
          raw: rawItems[i],
          rawIndex: i,
          key: it.key
        });
      }
    }

    if (!items.length || total <= 0) {
      renderEmpty(el, tokens, vbW, 240, emptyMessage(opts));
      return;
    }

    var activeIdx = -1;
    if (useActiveKey) {
      for (var ak = 0; ak < items.length; ak++) {
        if (items[ak].key !== undefined && items[ak].key === activeKey) {
          activeIdx = ak;
          break;
        }
      }
    }

    var pctStrings = new Array(items.length);
    var valStrings = new Array(items.length);
    var maxPctW = 0;
    var maxValW11 = 0;
    for (var pi = 0; pi < items.length; pi++) {
      var pStr = formatDonutPct(items[pi].value, total);
      var vStr = String(legendFmt(items[pi].value));
      pctStrings[pi] = pStr;
      valStrings[pi] = vStr;
      var pw = estimateTextWidth(pStr, 11);
      if (pw > maxPctW) maxPctW = pw;
      var vw = estimateTextWidth(vStr, 11);
      if (vw > maxValW11) maxValW11 = vw;
    }
    var pctColW = Math.ceil(maxPctW * 1.12) + 10;
    var sideROut = Math.min(82, Math.max(66, Math.round(vbW * 0.145)));
    var sideLegW = vbW - (sideROut * 2 + 38) - 4;
    var stackedLayout = vbW < 420 || sideLegW < (Math.ceil(maxValW11 * 1.14) + pctColW + 76);

    // <= 4 个模型时渲染铺满右栏的结构化模型条（含副行、精确值与进度条）；>= 5 保持紧凑单行
    var richLayout = items.length <= 4;
    var rowGap = richLayout ? (items.length <= 2 ? 10 : items.length === 3 ? 8 : 6) : 2;
    var bgRowH = richLayout ? (items.length <= 2 ? 62 : items.length === 3 ? 58 : 54) : 22;
    var legRowH = bgRowH + rowGap;
    var totalLegH = items.length * bgRowH + Math.max(0, items.length - 1) * rowGap;
    var minH = opts && Number(opts.height) > 100 ? Math.round(Number(opts.height)) : 224;
    var vbH = stackedLayout
      ? 192 + totalLegH + 12
      : Math.max(minH, totalLegH + 12);

    var svg = createResponsiveSvg(vbW, vbH);
    var rOut = stackedLayout ? 72 : sideROut;
    var rIn = Math.round(rOut * 0.70);
    var cx = stackedLayout ? vbW / 2 : rOut + 12;
    var cy = stackedLayout ? 90 : Math.round(vbH / 2);
    var legX = stackedLayout ? 4 : cx + rOut + 24;
    var legW = Math.max(140, vbW - legX - 4);

    // Subtle backing ring
    svg.appendChild(createSvgEl('circle', {
      cx: cx,
      cy: cy,
      r: (rOut + rIn) / 2,
      fill: 'none',
      stroke: tokens.grid,
      'stroke-width': rOut - rIn,
      opacity: '0.32'
    }));

    var sliceEls = [];
    var sliceArcs = [];

    if (items.length === 1) {
      var fullRing = createSvgEl('circle', {
        cx: cx,
        cy: cy,
        r: (rOut + rIn) / 2,
        fill: 'none',
        stroke: items[0].color,
        'stroke-width': rOut - rIn
      });
      fullRing.style.transition = 'opacity 0.15s ease';
      svg.appendChild(fullRing);
      sliceEls.push(fullRing);
      sliceArcs.push(null);
    } else {
      var TWO_PI = Math.PI * 2;
      var mSlices = items.length;
      var minAngle = Math.min(0.018, (TWO_PI * 0.25) / mSlices);
      var allocSweeps = new Array(mSlices);
      var sumAlloc = 0;

      for (var as = 0; as < mSlices; as++) {
        var rawSweep = (items[as].value / total) * TWO_PI;
        var aSweep = rawSweep < minAngle ? minAngle : rawSweep;
        allocSweeps[as] = aSweep;
        sumAlloc += aSweep;
      }

      if (sumAlloc > TWO_PI) {
        var excessA = sumAlloc - TWO_PI;
        var slackA = sumAlloc - mSlices * minAngle;
        if (slackA > 1e-9) {
          var keepFactor = Math.max(0, 1 - excessA / slackA);
          for (var ks = 0; ks < mSlices; ks++) {
            allocSweeps[ks] = minAngle + (allocSweeps[ks] - minAngle) * keepFactor;
          }
        } else {
          var scaleA = TWO_PI / sumAlloc;
          for (var sc = 0; sc < mSlices; sc++) {
            allocSweeps[sc] *= scaleA;
          }
        }
      }

      var originAngle = -Math.PI / 2;
      var startAngle = originAngle;
      for (var s = 0; s < mSlices; s++) {
        var slotStart = startAngle;
        var slotEnd = (s === mSlices - 1)
          ? (originAngle + TWO_PI)
          : (startAngle + allocSweeps[s]);
        startAngle = slotEnd;

        var slotSpan = Math.max(0.001, slotEnd - slotStart);
        var a0 = slotStart;
        var a1 = slotEnd;
        if (a1 - a0 > TWO_PI - 0.002) {
          a1 = a0 + TWO_PI - 0.002;
        }

        var path = createSvgEl('path', {
          d: describeAnnularSector(cx, cy, rOut, rIn, a0, a1),
          fill: items[s].color,
          stroke: tokens.card,
          'stroke-width': slotSpan > 0.045 ? '2' : '1',
          'stroke-linejoin': 'round',
          'stroke-opacity': '1'
        });
        path.style.transition = 'opacity 0.15s ease, transform 0.15s ease';
        path.style.transformOrigin = cx + 'px ' + cy + 'px';
        svg.appendChild(path);
        sliceEls.push(path);
        sliceArcs.push({ a0: a0, a1: a1 });
      }
    }

    // Subtle outer ring marking the active (filtered) slice
    if (activeIdx >= 0) {
      var ringArc = sliceArcs[activeIdx];
      var ringEl;
      if (ringArc) {
        ringEl = createSvgEl('path', {
          d: describeAnnularSector(cx, cy, rOut + 5.5, rOut + 3, ringArc.a0, ringArc.a1),
          fill: items[activeIdx].color,
          opacity: '0.7',
          'pointer-events': 'none'
        });
      } else {
        ringEl = createSvgEl('circle', {
          cx: cx,
          cy: cy,
          r: rOut + 4.25,
          fill: 'none',
          stroke: items[activeIdx].color,
          'stroke-width': '2.5',
          opacity: '0.7',
          'pointer-events': 'none'
        });
      }
      svg.appendChild(ringEl);
    }

    renderDonutCenterSummary(svg, tokens, cx, cy, rIn, centerLabel, centerValue, centerSubValue);

    var legStartY = stackedLayout
      ? cy + rOut + 20
      : Math.max(6, Math.round((vbH - totalLegH) / 2));
    var maxValCol11 = Math.ceil(maxValW11 * 1.14) + 10;
    var valFontSize = richLayout
      ? (legW < 230 ? 11.5 : 12.5)
      : ((legW - 18 - pctColW - maxValCol11 < 64) ? 10 : 11);

    renderDonutLegend({
      svg: svg,
      tokens: tokens,
      items: items,
      total: total,
      sliceEls: sliceEls,
      pctStrings: pctStrings,
      valStrings: valStrings,
      activeIdx: activeIdx,
      richLayout: richLayout,
      legX: legX,
      legW: legW,
      legStartY: legStartY,
      bgRowH: bgRowH,
      legRowH: legRowH,
      pctColW: pctColW,
      valFontSize: valFontSize,
      metricLabel: metricLabel,
      rawFormatOpt: rawFormatOpt,
      tooltipFormatOpt: tooltipFormatOpt,
      unit: unit,
      onItemClick: onItemClick
    });

    el.appendChild(svg);
  }

  Charts.donut = donut;
})(typeof window !== 'undefined' ? window : globalThis);

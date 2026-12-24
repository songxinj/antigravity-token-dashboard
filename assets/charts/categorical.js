/* Antigravity Token Dashboard - Donut Chart Orchestrator */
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
  var hasActiveKey = H.hasActiveKey;
  var renderDonutLegend = H.renderDonutLegend;

  function collectDonutItems(rawItems, palette) {
    var items = [];
    var total = 0;
    for (var i = 0; i < rawItems.length; i++) {
      var it = rawItems[i] || {};
      var val = Math.max(0, safeNumber(it.value));
      if (!(val > 0)) continue;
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
    return { items: items, total: total };
  }

  function computeDonutLayout(items, total, vbW, opts, legendFmt) {
    var pctStrings = new Array(items.length);
    var valStrings = new Array(items.length);
    var maxPctW = 0;
    var maxValW11 = 0;
    for (var pi = 0; pi < items.length; pi++) {
      var pStr = H.formatDonutPct(items[pi].value, total);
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
    var stackedLayout = vbW < 420 || (vbW - (sideROut * 2 + 38) - 4) < (Math.ceil(maxValW11 * 1.14) + pctColW + 76);

    var richLayout = items.length <= 4;
    var rowGap = richLayout ? (items.length <= 2 ? 10 : items.length === 3 ? 8 : 6) : 2;
    var bgRowH = richLayout ? (items.length <= 2 ? 62 : items.length === 3 ? 58 : 54) : 22;
    var totalLegH = items.length * bgRowH + Math.max(0, items.length - 1) * rowGap;
    var minH = opts && Number(opts.height) > 100 ? Math.round(Number(opts.height)) : 224;
    var vbH = stackedLayout ? (192 + totalLegH + 12) : Math.max(minH, totalLegH + 12);
    var rOut = stackedLayout ? 72 : sideROut;
    var rIn = Math.round(rOut * 0.70);
    var cx = stackedLayout ? vbW / 2 : rOut + 12;
    var cy = stackedLayout ? 90 : Math.round(vbH / 2);
    var legX = stackedLayout ? 4 : cx + rOut + 24;
    var legW = Math.max(140, vbW - legX - 4);
    var maxValCol11 = Math.ceil(maxValW11 * 1.14) + 10;

    return {
      vbH: vbH, rOut: rOut, rIn: rIn, cx: cx, cy: cy, legX: legX, legW: legW,
      legStartY: stackedLayout ? (cy + rOut + 20) : Math.max(6, Math.round((vbH - totalLegH) / 2)),
      richLayout: richLayout, bgRowH: bgRowH, legRowH: bgRowH + rowGap, pctColW: pctColW,
      valFontSize: richLayout ? (legW < 230 ? 11.5 : 12.5) : ((legW - 18 - pctColW - maxValCol11 < 64) ? 10 : 11),
      pctStrings: pctStrings, valStrings: valStrings
    };
  }

  function renderDonutSlices(svg, tokens, items, total, layout) {
    svg.appendChild(createSvgEl('circle', {
      cx: layout.cx, cy: layout.cy, r: (layout.rOut + layout.rIn) / 2,
      fill: 'none', stroke: tokens.grid, 'stroke-width': layout.rOut - layout.rIn, opacity: '0.32'
    }));

    if (items.length === 1) {
      var fullRing = createSvgEl('circle', {
        cx: layout.cx, cy: layout.cy, r: (layout.rOut + layout.rIn) / 2,
        fill: 'none', stroke: items[0].color, 'stroke-width': layout.rOut - layout.rIn
      });
      fullRing.style.transition = 'opacity 0.15s ease';
      svg.appendChild(fullRing);
      return { sliceEls: [fullRing], sliceArcs: [null] };
    }

    var TWO_PI = Math.PI * 2;
    var allocSweeps = H.computeDonutSweeps(items, total);
    var originAngle = -Math.PI / 2;
    var startAngle = originAngle;
    var sliceEls = [];
    var sliceArcs = [];

    for (var s = 0; s < items.length; s++) {
      var a0 = startAngle;
      var slotEnd = (s === items.length - 1) ? (originAngle + TWO_PI) : (startAngle + allocSweeps[s]);
      startAngle = slotEnd;
      var a1 = (slotEnd - a0 > TWO_PI - 0.002) ? (a0 + TWO_PI - 0.002) : slotEnd;

      var path = createSvgEl('path', {
        d: H.describeAnnularSector(layout.cx, layout.cy, layout.rOut, layout.rIn, a0, a1),
        fill: items[s].color,
        stroke: tokens.card,
        'stroke-width': Math.max(0.001, slotEnd - a0) > 0.045 ? '2' : '1',
        'stroke-linejoin': 'round',
        'stroke-opacity': '1'
      });
      path.style.transition = 'opacity 0.15s ease, transform 0.15s ease';
      path.style.transformOrigin = layout.cx + 'px ' + layout.cy + 'px';
      svg.appendChild(path);
      sliceEls.push(path);
      sliceArcs.push({ a0: a0, a1: a1 });
    }
    return { sliceEls: sliceEls, sliceArcs: sliceArcs };
  }

  function renderDonutActiveRing(svg, activeColor, ringArc, layout) {
    var ringEl = ringArc
      ? createSvgEl('path', {
          d: H.describeAnnularSector(layout.cx, layout.cy, layout.rOut + 5.5, layout.rOut + 3, ringArc.a0, ringArc.a1),
          fill: activeColor, opacity: '0.7', 'pointer-events': 'none'
        })
      : createSvgEl('circle', {
          cx: layout.cx, cy: layout.cy, r: layout.rOut + 4.25,
          fill: 'none', stroke: activeColor, 'stroke-width': '2.5', opacity: '0.7', 'pointer-events': 'none'
        });
    svg.appendChild(ringEl);
  }

  function donut(el, opts) {
    var vbW = resolveWidth(el, opts, 500, 280);
    var tokens = clearAndPrepare(el);
    if (!tokens) return;

    var rawItems = opts && Array.isArray(opts.items) ? opts.items : [];
    var collected = collectDonutItems(rawItems, getActivePalette(tokens));
    if (!collected.items.length || collected.total <= 0) {
      renderEmpty(el, tokens, vbW, 240, emptyMessage(opts));
      return;
    }

    var rawFormatOpt = opts && typeof opts.format === 'function' ? opts.format : null;
    var layout = computeDonutLayout(collected.items, collected.total, vbW, opts, compactFormatter(rawFormatOpt));
    var activeIdx = -1;
    if (hasActiveKey(opts)) {
      for (var ak = 0; ak < collected.items.length; ak++) {
        if (collected.items[ak].key !== undefined && collected.items[ak].key === opts.activeKey) { activeIdx = ak; break; }
      }
    }

    var svg = createResponsiveSvg(vbW, layout.vbH);
    var painted = renderDonutSlices(svg, tokens, collected.items, collected.total, layout);
    if (activeIdx >= 0) renderDonutActiveRing(svg, collected.items[activeIdx].color, painted.sliceArcs[activeIdx], layout);

    var cLabel = opts && opts.centerLabel !== undefined && opts.centerLabel !== null ? String(opts.centerLabel) : '';
    var cValue = opts && opts.centerValue !== undefined && opts.centerValue !== null ? String(opts.centerValue) : '';
    var cSub = opts && opts.centerSubValue !== undefined && opts.centerSubValue !== null ? String(opts.centerSubValue) : '';
    H.renderDonutCenterSummary(svg, tokens, layout.cx, layout.cy, layout.rIn, cLabel, cValue, cSub);

    renderDonutLegend({
      svg: svg, tokens: tokens, items: collected.items, total: collected.total, sliceEls: painted.sliceEls,
      pctStrings: layout.pctStrings, valStrings: layout.valStrings, activeIdx: activeIdx, richLayout: layout.richLayout,
      legX: layout.legX, legW: layout.legW, legStartY: layout.legStartY, bgRowH: layout.bgRowH,
      legRowH: layout.legRowH, pctColW: layout.pctColW, valFontSize: layout.valFontSize,
      metricLabel: opts && typeof opts.metricLabel === 'string' && opts.metricLabel ? opts.metricLabel : '用量',
      rawFormatOpt: rawFormatOpt,
      tooltipFormatOpt: opts && typeof opts.tooltipFormat === 'function' ? opts.tooltipFormat : null,
      unit: opts && opts.unit ? String(opts.unit) : '',
      onItemClick: opts && typeof opts.onItemClick === 'function' ? opts.onItemClick : null
    });
    el.appendChild(svg);
  }

  Charts.donut = donut;
})(typeof window !== 'undefined' ? window : globalThis);

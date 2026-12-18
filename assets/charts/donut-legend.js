/* Antigravity Token Dashboard - Donut Legend & Interactive Slice Binding */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var fmtFull = H.fmtFull;
  var createSvgEl = H.createSvgEl;
  var hideTooltip = H.hideTooltip;
  var formatTooltipValue = H.formatTooltipValue;
  var addTipRow = H.addTipRow;
  var addTipTitle = H.addTipTitle;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;
  var bindHover = H.bindHover;
  var makeClickable = H.makeClickable;

  function renderRichLegendRow(ctx, item, pct, valStr, rowY) {
    var tokens = ctx.tokens;
    var rowG = createSvgEl('g');
    rowG.style.transition = 'opacity 0.15s ease';
    var bg = createSvgEl('rect', {
      x: ctx.legX,
      y: rowY,
      width: ctx.legW,
      height: ctx.bgRowH,
      rx: 10,
      fill: ctx.richBaseFill,
      stroke: ctx.richBaseStroke,
      'stroke-width': '1',
      opacity: '1'
    });
    rowG.appendChild(bg);

    var padInX = 12;
    var textLeftX = ctx.legX + padInX + 11;
    var rightEdgeX = ctx.legX + ctx.legW - padInX;
    var line1Y = rowY + Math.round(ctx.bgRowH * 0.30);
    var line2Y = rowY + Math.round(ctx.bgRowH * 0.59);
    var barY = rowY + ctx.bgRowH - 10;

    rowG.appendChild(createSvgEl('circle', {
      cx: ctx.legX + padInX + 3.5,
      cy: line1Y,
      r: 4,
      fill: item.color
    }));

    var richPctColW = Math.ceil(estimateTextWidth(pct, 11.5) * 1.12) + 8;
    var richValColW = Math.ceil(estimateTextWidth(valStr, ctx.valFontSize) * 1.14) + 10;
    var maxRichNamePx = Math.max(40, rightEdgeX - textLeftX - richPctColW - richValColW);

    rowG.appendChild(createSvgEl('text', {
      x: textLeftX,
      y: line1Y,
      'dominant-baseline': 'central',
      fill: tokens.text,
      'font-size': '12.5',
      'font-weight': '600',
      'font-family': 'inherit'
    }, truncateText(item.name, maxRichNamePx / 1.05, 12.5)));

    rowG.appendChild(createSvgEl('text', {
      x: rightEdgeX - richPctColW,
      y: line1Y,
      'text-anchor': 'end',
      'dominant-baseline': 'central',
      fill: tokens.text,
      'font-size': String(ctx.valFontSize),
      'font-weight': '700',
      'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, valStr));

    rowG.appendChild(createSvgEl('text', {
      x: rightEdgeX,
      y: line1Y,
      'text-anchor': 'end',
      'dominant-baseline': 'central',
      fill: tokens.numSub || tokens.muted,
      'font-size': '11.5',
      'font-weight': '600',
      'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, pct));

    var fullStr = fmtFull(item.value);
    var showExact = fullStr !== valStr;
    var exactReserve = showExact ? (Math.ceil(estimateTextWidth(fullStr, 10.5) * 1.1) + 10) : 0;

    if (item.sub) {
      var maxSubPx = Math.max(40, rightEdgeX - textLeftX - exactReserve);
      rowG.appendChild(createSvgEl('text', {
        x: textLeftX,
        y: line2Y,
        'dominant-baseline': 'central',
        fill: tokens.muted,
        'font-size': '11',
        'font-family': 'inherit',
        style: 'font-variant-numeric: tabular-nums'
      }, truncateText(item.sub, maxSubPx / 1.04, 11)));
    }

    if (showExact) {
      rowG.appendChild(createSvgEl('text', {
        x: rightEdgeX,
        y: line2Y,
        'text-anchor': 'end',
        'dominant-baseline': 'central',
        fill: tokens.numSub || tokens.muted,
        'font-size': '10.5',
        'font-family': 'inherit',
        style: 'font-variant-numeric: tabular-nums'
      }, fullStr));
    }

    var trackW = Math.max(20, rightEdgeX - textLeftX);
    var shareFrac = ctx.total > 0 ? Math.max(0, Math.min(1, item.value / ctx.total)) : 0;
    var fillW = shareFrac > 0 ? Math.max(3, shareFrac * trackW) : 0;
    rowG.appendChild(createSvgEl('rect', {
      x: textLeftX,
      y: barY,
      width: trackW.toFixed(1),
      height: '3',
      rx: '1.5',
      fill: tokens.grid
    }));
    if (fillW > 0) {
      rowG.appendChild(createSvgEl('rect', {
        x: textLeftX,
        y: barY,
        width: fillW.toFixed(1),
        height: '3',
        rx: '1.5',
        fill: item.color,
        opacity: '0.92'
      }));
    }

    return { g: rowG, bg: bg };
  }

  function renderCompactLegendRow(ctx, item, pct, valStr, rowY, li) {
    var tokens = ctx.tokens;
    var rowG = createSvgEl('g');
    rowG.style.transition = 'opacity 0.15s ease';
    var rowMidY = rowY + ctx.bgRowH / 2;
    var bg = createSvgEl('rect', {
      x: ctx.legX - 6,
      y: rowY,
      width: ctx.legW + 8,
      height: ctx.bgRowH,
      rx: 6,
      fill: ctx.compactHoverFill,
      stroke: li === ctx.activeIdx ? item.color : null,
      'stroke-opacity': li === ctx.activeIdx ? '0.55' : null,
      opacity: '0'
    });
    rowG.appendChild(bg);

    rowG.appendChild(createSvgEl('circle', {
      cx: ctx.legX + 4,
      cy: rowMidY,
      r: 4,
      fill: item.color
    }));

    var valColW = Math.ceil(estimateTextWidth(valStr, ctx.valFontSize) * 1.14) + 10;
    var maxNamePx = Math.max(20, ctx.legW - 18 - ctx.pctColW - valColW);
    rowG.appendChild(createSvgEl('text', {
      x: ctx.legX + 15,
      y: rowMidY,
      'dominant-baseline': 'central',
      fill: tokens.text,
      'font-size': '11.5',
      'font-weight': li === ctx.activeIdx ? '600' : null,
      'font-family': 'inherit'
    }, truncateText(item.name, maxNamePx / 1.06, 11.5)));

    rowG.appendChild(createSvgEl('text', {
      x: ctx.legX + ctx.legW - ctx.pctColW,
      y: rowMidY,
      'text-anchor': 'end',
      'dominant-baseline': 'central',
      fill: tokens.text,
      'font-size': String(ctx.valFontSize),
      'font-weight': '600',
      'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, valStr));

    rowG.appendChild(createSvgEl('text', {
      x: ctx.legX + ctx.legW - 2,
      y: rowMidY,
      'text-anchor': 'end',
      'dominant-baseline': 'central',
      fill: tokens.muted,
      'font-size': '11',
      'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, pct));

    return { g: rowG, bg: bg };
  }

  function renderDonutLegend(ctx) {
    var tokens = ctx.tokens;
    var items = ctx.items;
    var sliceEls = ctx.sliceEls;
    var legEls = [];

    ctx.richBaseFill = tokens.light ? 'rgba(24, 24, 27, 0.022)' : 'rgba(255, 255, 255, 0.028)';
    ctx.richHoverFill = tokens.light ? 'rgba(108, 92, 231, 0.06)' : 'rgba(165, 139, 249, 0.11)';
    ctx.richBaseStroke = tokens.light ? 'rgba(24, 24, 27, 0.08)' : 'rgba(255, 255, 255, 0.12)';
    ctx.compactHoverFill = tokens.light ? 'rgba(24, 24, 27, 0.045)' : 'rgba(255, 255, 255, 0.055)';

    function applyBaseState() {
      for (var k = 0; k < sliceEls.length; k++) {
        var isAct = ctx.activeIdx >= 0 && k === ctx.activeIdx;
        sliceEls[k].style.opacity = ctx.activeIdx < 0 || isAct ? '1' : '0.35';
        if (sliceEls[k].tagName.toLowerCase() === 'path') {
          sliceEls[k].style.transform = 'scale(1)';
        }
        if (ctx.richLayout) {
          legEls[k].bg.setAttribute('opacity', '1');
          legEls[k].bg.setAttribute('fill', isAct ? ctx.richHoverFill : ctx.richBaseFill);
          legEls[k].bg.setAttribute('stroke', isAct ? items[k].color : ctx.richBaseStroke);
          legEls[k].bg.setAttribute('stroke-opacity', isAct ? '0.72' : '1');
        } else {
          legEls[k].bg.setAttribute('opacity', isAct ? '1' : '0');
        }
        legEls[k].g.style.opacity = ctx.activeIdx < 0 || isAct ? '1' : '0.52';
      }
    }

    function setActiveSlice(idx) {
      if (idx === -1) {
        applyBaseState();
        return;
      }
      for (var k = 0; k < sliceEls.length; k++) {
        var on = k === idx;
        sliceEls[k].style.opacity = on ? '1' : '0.32';
        if (sliceEls[k].tagName.toLowerCase() === 'path') {
          sliceEls[k].style.transform = on ? 'scale(1.03)' : 'scale(1)';
        }
        if (ctx.richLayout) {
          legEls[k].bg.setAttribute('opacity', '1');
          legEls[k].bg.setAttribute('fill', on ? ctx.richHoverFill : ctx.richBaseFill);
          legEls[k].bg.setAttribute('stroke', on ? items[k].color : ctx.richBaseStroke);
          legEls[k].bg.setAttribute('stroke-opacity', on ? '0.62' : '1');
        } else {
          legEls[k].bg.setAttribute('opacity', on ? '1' : '0');
        }
        legEls[k].g.style.opacity = on ? '1' : '0.46';
      }
    }

    for (var li = 0; li < items.length; li++) {
      var item = items[li];
      var pct = ctx.pctStrings[li];
      var valStr = ctx.valStrings[li];
      var rowY = ctx.legStartY + li * ctx.legRowH;
      var rowPair = ctx.richLayout
        ? renderRichLegendRow(ctx, item, pct, valStr, rowY)
        : renderCompactLegendRow(ctx, item, pct, valStr, rowY, li);
      ctx.svg.appendChild(rowPair.g);
      legEls.push(rowPair);

      (function (idx, dItem, pctText, rowEl) {
        var buildTip = function (tip) {
          addTipTitle(tip, dItem.name, dItem.sub || null, tokens.muted);
          addTipRow(tip, ctx.metricLabel, formatTooltipValue(dItem.value, ctx.rawFormatOpt, ctx.unit, ctx.tooltipFormatOpt), dItem.color);
          addTipRow(tip, '占比', pctText);
          if (dItem.extraRows && dItem.extraRows.length) {
            for (var er = 0; er < dItem.extraRows.length; er++) {
              var ex = dItem.extraRows[er];
              if (ex && ex.label) addTipRow(tip, ex.label, ex.value, ex.color || null);
            }
          }
        };
        var cursor = ctx.onItemClick ? 'pointer' : 'default';
        bindHover(
          sliceEls[idx],
          ctx.svg,
          tokens,
          function () { setActiveSlice(idx); },
          buildTip,
          function () { setActiveSlice(-1); },
          cursor
        );
        bindHover(
          rowEl,
          ctx.svg,
          tokens,
          function () { setActiveSlice(idx); },
          buildTip,
          function () { setActiveSlice(-1); },
          cursor
        );
        if (ctx.onItemClick) {
          var activate = function () {
            hideTooltip();
            ctx.onItemClick(dItem.raw, dItem.rawIndex);
          };
          var aria = dItem.name + ' ' + fmtFull(dItem.value) + (ctx.unit ? ' ' + ctx.unit : '') + '，' + pctText;
          // Legend row is the keyboard target; slice gets the same click semantics but stays out of Tab order
          makeClickable(rowEl, activate, aria, idx === ctx.activeIdx, true);
          makeClickable(sliceEls[idx], activate, aria, idx === ctx.activeIdx, false);
          rowEl.addEventListener('focus', function () { setActiveSlice(idx); });
          rowEl.addEventListener('blur', function () { setActiveSlice(-1); });
        }
      })(li, item, pct, rowPair.g);
    }

    applyBaseState();
  }

  H.renderDonutLegend = renderDonutLegend;
})(typeof window !== 'undefined' ? window : globalThis);

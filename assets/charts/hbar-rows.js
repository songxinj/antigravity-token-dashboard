/* Antigravity Token Dashboard - Horizontal Bar Compact Row Builder */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var createSvgEl = H.createSvgEl;
  var estimateTextWidth = H.estimateTextWidth;
  var truncateText = H.truncateText;

  function renderCompactHBarRow(rowG, ctx, item, valText, y, rankNum, isActive) {
    var tokens = ctx.tokens;
    var rankPrefix = rankNum + '. ';
    var prefixW = Math.ceil(estimateTextWidth(rankPrefix, 11.5) * 1.1) + 2;
    var textY = y + 13;
    var remAfterPrefix = ctx.availLeftW - prefixW;

    rowG.appendChild(createSvgEl('text', {
      x: ctx.padX, y: textY, 'dominant-baseline': 'central',
      fill: tokens.muted, 'font-size': '11.5', 'font-weight': '600', 'font-family': 'inherit'
    }, rankPrefix));

    if (remAfterPrefix >= 12) {
      var dispName = truncateText(item.name, Math.max(12, remAfterPrefix) / 1.08, 12);
      var nameActualW = Math.ceil(estimateTextWidth(dispName, 12) * 1.08);
      rowG.appendChild(createSvgEl('text', {
        x: (ctx.padX + prefixW).toFixed(1), y: textY, 'dominant-baseline': 'central',
        fill: tokens.text, 'font-size': '12', 'font-weight': isActive ? '600' : '500', 'font-family': 'inherit'
      }, dispName));

      var remSubW = remAfterPrefix - nameActualW - 10;
      if (item.sub && remSubW >= 56) {
        rowG.appendChild(createSvgEl('text', {
          x: (ctx.padX + prefixW + nameActualW + 8).toFixed(1), y: textY, 'dominant-baseline': 'central',
          fill: tokens.muted, 'font-size': '11', 'font-family': 'inherit'
        }, truncateText(item.sub, remSubW / 1.06, 11)));
      }
    }

    rowG.appendChild(createSvgEl('text', {
      x: ctx.vbW - ctx.padX, y: textY, 'text-anchor': 'end', 'dominant-baseline': 'central',
      fill: tokens.text, 'font-size': '12', 'font-weight': '600', 'font-family': 'inherit',
      style: 'font-variant-numeric: tabular-nums'
    }, valText));

    var singleBarY = y + 24;
    var singleBarH = 6;
    rowG.appendChild(createSvgEl('rect', {
      x: ctx.padX, y: singleBarY, width: ctx.trackW, height: singleBarH, rx: singleBarH / 2, fill: ctx.trackBg
    }));
    var singleFillW = item.value > 0 ? Math.max(4, (item.value / ctx.maxVal) * ctx.trackW) : 0;
    rowG.appendChild(createSvgEl('rect', {
      x: ctx.padX, y: singleBarY, width: singleFillW.toFixed(1), height: singleBarH, rx: singleBarH / 2,
      fill: ctx.accentColor, 'fill-opacity': '0.88'
    }));
  }

  H.renderCompactHBarRow = renderCompactHBarRow;
})(typeof window !== 'undefined' ? window : globalThis);

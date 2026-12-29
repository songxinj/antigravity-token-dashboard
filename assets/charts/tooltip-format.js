/* Antigravity Token Dashboard - Charts Tooltip Value Formatters & Empty SVG Renderer */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var fmt = H.fmt;
  var fmtFull = H.fmtFull;
  var fmtDual = H.fmtDual;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var truncateText = H.truncateText;

  function isCountLikeFormatter(fn) {
    if (!fn || fn === fmt || fn === fmtFull) return true;
    try {
      var probe = String(fn(12345));
      return /^-?[\d,]+(?:\.\d+)?[KMBT]?$/i.test(probe.trim());
    } catch (_) {
      return false;
    }
  }

  // Stricter check for tooltipFormat: only identity count formatters or canonical count strings
  function isCountTooltipFormatter(fn) {
    if (!fn || fn === fmt || fn === fmtFull) return true;
    try {
      var probe = String(fn(12345)).trim();
      return probe === fmtFull(12345) || probe === fmt(12345) || probe === '12345';
    } catch (_) {
      return false;
    }
  }

  function isTokenUnit(unit) {
    return Boolean(unit && /^tokens?$/i.test(String(unit).trim()));
  }

  function formatCountDual(val, unitSuffix) {
    var d = fmtDual(val);
    return d.compact + unitSuffix + (d.same ? '' : ' (' + d.full + ')');
  }

  function formatTooltipValue(val, rawFormatOpt, unit, tooltipFormatOpt, dualCount) {
    var unitSuffix = unit ? (' ' + String(unit)) : '';
    if (dualCount === true) return formatCountDual(val, unitSuffix);
    if (dualCount === false) {
      var explicitFn = typeof tooltipFormatOpt === 'function' ? tooltipFormatOpt : (typeof rawFormatOpt === 'function' ? rawFormatOpt : fmt);
      return String(explicitFn(val)) + unitSuffix;
    }
    if (typeof tooltipFormatOpt === 'function') {
      return isCountTooltipFormatter(tooltipFormatOpt)
        ? formatCountDual(val, unitSuffix)
        : (String(tooltipFormatOpt(val)) + unitSuffix);
    }
    if (typeof rawFormatOpt === 'function' && !isTokenUnit(unit) && !isCountLikeFormatter(rawFormatOpt)) {
      return String(rawFormatOpt(val)) + unitSuffix;
    }
    return formatCountDual(val, unitSuffix);
  }

  function compactFormatter(rawFormatOpt) {
    return (typeof rawFormatOpt === 'function' && !isCountLikeFormatter(rawFormatOpt)) ? rawFormatOpt : fmt;
  }

  function emptyMessage(opts, fallback) {
    return opts && typeof opts.emptyText === 'string' && opts.emptyText ? opts.emptyText : (fallback || '暂无数据');
  }

  function addTipRow(parent, label, value, color, bold) {
    var row = document.createElement('div');
    row.style.display = 'flex';
    row.style.alignItems = 'center';
    row.style.justifyContent = 'space-between';
    row.style.gap = '14px';
    if (bold) row.style.fontWeight = '600';

    var left = document.createElement('span');
    left.style.display = 'inline-flex';
    left.style.alignItems = 'center';
    left.style.gap = '6px';
    left.style.minWidth = '0';

    if (color) {
      var dot = document.createElement('span');
      dot.style.width = '8px';
      dot.style.height = '8px';
      dot.style.borderRadius = '50%';
      dot.style.flexShrink = '0';
      dot.style.background = color;
      left.appendChild(dot);
    }

    var labelEl = document.createElement('span');
    labelEl.textContent = String(label);
    left.appendChild(labelEl);

    var valEl = document.createElement('span');
    valEl.textContent = String(value);
    valEl.style.fontWeight = '600';
    valEl.style.flexShrink = '0';

    row.appendChild(left);
    row.appendChild(valEl);
    parent.appendChild(row);
    return row;
  }

  function addTipTitle(parent, text, subText, mutedColor) {
    var title = document.createElement('div');
    title.textContent = String(text);
    title.style.fontWeight = '600';
    title.style.marginBottom = subText ? '2px' : '4px';
    parent.appendChild(title);
    if (subText) {
      var sub = document.createElement('div');
      sub.textContent = String(subText);
      sub.style.fontSize = '11px';
      sub.style.color = mutedColor || '#8f96a6';
      sub.style.marginBottom = '4px';
      parent.appendChild(sub);
    }
  }

  function renderEmpty(el, tokens, vbW, vbH, message) {
    var w = vbW || 400;
    var h = vbH || 180;
    var svg = createResponsiveSvg(w, h);
    svg.appendChild(createSvgEl('text', {
      x: w / 2,
      y: h / 2,
      'text-anchor': 'middle',
      'dominant-baseline': 'central',
      fill: tokens.muted,
      'font-size': '13',
      'font-family': 'inherit'
    }, truncateText(message || '暂无数据', Math.max(40, w - 16), 13)));
    el.appendChild(svg);
  }

  H.isTokenUnit = isTokenUnit;
  H.formatTooltipValue = formatTooltipValue;
  H.compactFormatter = compactFormatter;
  H.emptyMessage = emptyMessage;
  H.addTipRow = addTipRow;
  H.addTipTitle = addTipTitle;
  H.renderEmpty = renderEmpty;
  Charts._internal.formatTooltipValue = formatTooltipValue;
})(typeof window !== 'undefined' ? window : globalThis);

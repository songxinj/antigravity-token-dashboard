/* Antigravity Token Dashboard - Charts Tooltip Engine, Formatting & Empty Renderer */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var fmt = H.fmt;
  var fmtFull = H.fmtFull;
  var fmtDual = H.fmtDual;
  var getThemeTokens = H.getThemeTokens;
  var createSvgEl = H.createSvgEl;
  var createResponsiveSvg = H.createResponsiveSvg;
  var truncateText = H.truncateText;

  var tooltipEl = null;
  var globalListenersBound = false;

  // Tooltip layout-free positioning state
  var tipW = 0;
  var tipH = 0;
  var tipVisible = false;
  var tipSizeDirty = true;
  var tipRafId = 0;
  var pendingTipX = 0;
  var pendingTipY = 0;
  var lastTipX = NaN;
  var lastTipY = NaN;

  // Shared rect cache epoch & active hover reset callback
  var rectEpoch = 0;
  var activeHoverOwner = null;
  var activeHoverReset = null;

  var LAYOUT_PROP_RE = /^(transform|translate|width|height|left|right|top|bottom|margin|padding|flex|grid)$/i;

  function nowMs() {
    if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
      return performance.now();
    }
    return Date.now();
  }

  function rectsEqual(a, b) {
    if (!a || !b) return false;
    return Math.abs(a.left - b.left) < 0.5 &&
      Math.abs(a.top - b.top) < 0.5 &&
      Math.abs(a.width - b.width) < 0.5 &&
      Math.abs(a.height - b.height) < 0.5;
  }

  function invokeActiveHoverReset() {
    var resetFn = activeHoverReset;
    activeHoverReset = null;
    activeHoverOwner = null;
    if (resetFn) {
      resetFn();
      return true;
    }
    return false;
  }

  function onViewportChange() {
    rectEpoch += 1;
    if (!invokeActiveHoverReset()) {
      hideTooltip();
    }
  }

  function onLayoutTransitionEnd(e) {
    var prop = e && e.propertyName ? String(e.propertyName) : '';
    if (!prop || LAYOUT_PROP_RE.test(prop)) {
      rectEpoch += 1;
    }
  }

  function ensureGlobalListeners() {
    if (globalListenersBound || typeof window === 'undefined') return;
    globalListenersBound = true;
    window.addEventListener('scroll', onViewportChange, { capture: true, passive: true });
    window.addEventListener('wheel', onViewportChange, { capture: true, passive: true });
    window.addEventListener('resize', onViewportChange, { passive: true });
    window.addEventListener('transitionend', onLayoutTransitionEnd, { capture: true, passive: true });
    window.addEventListener('animationend', onLayoutTransitionEnd, { capture: true, passive: true });
  }

  function ensureTooltip() {
    if (typeof document === 'undefined' || !document.body) return null;
    if (!tooltipEl || !tooltipEl.isConnected) {
      tooltipEl = document.createElement('div');
      tooltipEl.setAttribute('data-charts-tooltip', '1');
      var st = tooltipEl.style;
      st.position = 'fixed';
      st.left = '0px';
      st.top = '0px';
      st.transform = 'translate3d(-9999px, -9999px, 0)';
      st.willChange = 'transform, opacity';
      st.zIndex = '99999';
      st.pointerEvents = 'none';
      st.opacity = '0';
      st.visibility = 'hidden';
      st.transition = 'opacity 0.1s ease';
      st.padding = '9px 12px';
      st.borderRadius = '12px';
      st.fontSize = '12px';
      st.lineHeight = '1.45';
      st.fontFamily = 'inherit';
      st.fontVariantNumeric = 'tabular-nums';
      st.maxWidth = '300px';
      st.whiteSpace = 'normal';
      st.wordBreak = 'break-word';
      document.body.appendChild(tooltipEl);
      tipVisible = false;
      lastTipX = NaN;
      lastTipY = NaN;
    }
    ensureGlobalListeners();
    return tooltipEl;
  }

  function cancelTooltipRaf() {
    if (tipRafId && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(tipRafId);
    }
    tipRafId = 0;
  }

  function hideTooltip() {
    var wasVisible = tipVisible;
    tipVisible = false;
    lastTipX = NaN;
    lastTipY = NaN;
    cancelTooltipRaf();
    if (!tooltipEl || !wasVisible) return;
    tooltipEl.style.opacity = '0';
    tooltipEl.style.visibility = 'hidden';
  }

  function applyTooltipTheme(tip, tokens) {
    if (tip._agyThemeVer === tokens.version) return;
    tip._agyThemeVer = tokens.version;
    tip.style.color = tokens.text;
    tip.style.backdropFilter = 'blur(14px) saturate(150%)';
    tip.style.webkitBackdropFilter = 'blur(14px) saturate(150%)';
    if (tokens.light) {
      tip.style.background = 'rgba(255, 255, 255, 0.90)';
      tip.style.border = '1px solid rgba(30, 27, 75, 0.10)';
      tip.style.boxShadow = '0 12px 30px rgba(30, 27, 75, 0.14)';
    } else {
      tip.style.background = 'rgba(18, 20, 32, 0.86)';
      tip.style.border = '1px solid rgba(255, 255, 255, 0.12)';
      tip.style.boxShadow = '0 14px 36px rgba(0, 0, 0, 0.56)';
    }
  }

  function computeTooltipCoords(clientX, clientY) {
    var vw = (typeof window !== 'undefined' && window.innerWidth) || 1024;
    var vh = (typeof window !== 'undefined' && window.innerHeight) || 768;
    var w = tipW || 0;
    var h = tipH || 0;
    var dx = 14;
    var dy = 14;
    var left = clientX + dx;
    var top = clientY + dy;

    if (left + w > vw - 10) {
      left = clientX - w - dx;
    }
    if (top + h > vh - 10) {
      top = clientY - h - dy;
    }
    left = Math.max(8, Math.min(left, vw - w - 8));
    top = Math.max(8, Math.min(top, vh - h - 8));
    return { x: Math.round(left), y: Math.round(top) };
  }

  function flushTooltipPosition() {
    tipRafId = 0;
    if (!tooltipEl || !tipVisible) return;
    if (tipSizeDirty) {
      // Measure once per content change, inside the rAF pass (coalesced per frame, not in the pointer handler)
      tipW = tooltipEl.offsetWidth || 0;
      tipH = tooltipEl.offsetHeight || 0;
      tipSizeDirty = false;
    }
    var pos = computeTooltipCoords(pendingTipX, pendingTipY);
    if (pos.x !== lastTipX || pos.y !== lastTipY) {
      lastTipX = pos.x;
      lastTipY = pos.y;
      tooltipEl.style.transform = 'translate3d(' + pos.x + 'px,' + pos.y + 'px,0)';
    }
  }

  function positionTooltip(clientX, clientY) {
    if (!tooltipEl || !tipVisible) return;
    if (!tipSizeDirty && !isNaN(lastTipX) && clientX === pendingTipX && clientY === pendingTipY) {
      return;
    }
    pendingTipX = clientX;
    pendingTipY = clientY;
    if (tipRafId) return;
    if (typeof requestAnimationFrame === 'function') {
      tipRafId = requestAnimationFrame(flushTooltipPosition);
    } else {
      flushTooltipPosition();
    }
  }

  function showTooltip(evt, tokens, buildFn) {
    var tip = ensureTooltip();
    if (!tip) return;
    var wasVisible = tipVisible;
    applyTooltipTheme(tip, tokens);
    tip.textContent = '';
    buildFn(tip);
    tipSizeDirty = true;
    tipVisible = true;
    var cx = evt && typeof evt.clientX === 'number' ? evt.clientX : pendingTipX;
    var cy = evt && typeof evt.clientY === 'number' ? evt.clientY : pendingTipY;
    // No synchronous layout read here: size is measured and position applied in the next rAF (before paint)
    positionTooltip(cx, cy);
    if (!wasVisible) {
      tip.style.visibility = 'visible';
      tip.style.opacity = '1';
    }
  }

  function isCountLikeFormatter(fn) {
    if (!fn || fn === fmt || fn === fmtFull) return true;
    try {
      var probe = String(fn(12345));
      return /^-?[\d,]+(?:\.\d+)?[KMBT]?$/i.test(probe.trim());
    } catch (_) {
      return false;
    }
  }

  // Stricter check for tooltipFormat: only identity count formatters or ones producing the canonical count strings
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

  // Count values => "compact unit (full)" (full only when it differs); custom non-count formatters used as-is
  function formatCountDual(val, unitSuffix) {
    var d = fmtDual(val);
    return d.compact + unitSuffix + (d.same ? '' : ' (' + d.full + ')');
  }

  function formatTooltipValue(val, rawFormatOpt, unit, tooltipFormatOpt) {
    var unitSuffix = unit ? (' ' + String(unit)) : '';
    if (typeof tooltipFormatOpt === 'function') {
      if (!isCountTooltipFormatter(tooltipFormatOpt)) {
        return String(tooltipFormatOpt(val)) + unitSuffix;
      }
      return formatCountDual(val, unitSuffix);
    }
    if (typeof rawFormatOpt === 'function' && !isTokenUnit(unit) && !isCountLikeFormatter(rawFormatOpt)) {
      return String(rawFormatOpt(val)) + unitSuffix;
    }
    return formatCountDual(val, unitSuffix);
  }

  // Compact formatter for legends / axis-like labels: honours custom non-count formatters, else Charts.fmt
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
    if (bold) {
      row.style.fontWeight = '600';
    }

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

  function clearAndPrepare(el) {
    if (!el) return null;
    if (activeHoverOwner && (activeHoverOwner === el || (typeof el.contains === 'function' && el.contains(activeHoverOwner)))) {
      invokeActiveHoverReset();
    }
    hideTooltip();
    el.textContent = '';
    return getThemeTokens(el);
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

  H.nowMs = nowMs;
  H.rectsEqual = rectsEqual;
  H.ensureGlobalListeners = ensureGlobalListeners;
  H.getRectEpoch = function () { return rectEpoch; };
  H.getActiveHoverOwner = function () { return activeHoverOwner; };
  H.setActiveHover = function (owner, resetFn) {
    activeHoverOwner = owner;
    activeHoverReset = resetFn;
  };
  H.clearActiveHoverIfOwner = function (owner) {
    if (activeHoverOwner === owner) {
      activeHoverOwner = null;
      activeHoverReset = null;
    }
  };
  H.invokeActiveHoverReset = invokeActiveHoverReset;
  H.showTooltip = showTooltip;
  H.positionTooltip = positionTooltip;
  H.hideTooltip = hideTooltip;
  H.isTokenUnit = isTokenUnit;
  H.formatTooltipValue = formatTooltipValue;
  H.compactFormatter = compactFormatter;
  H.emptyMessage = emptyMessage;
  H.addTipRow = addTipRow;
  H.addTipTitle = addTipTitle;
  H.clearAndPrepare = clearAndPrepare;
  H.renderEmpty = renderEmpty;

  Charts._internal.formatTooltipValue = formatTooltipValue;
  Charts.invalidateRects = function () {
    rectEpoch += 1;
  };
  Charts.tooltip = {
    show: function (evt, el, buildFn, onReset) {
      ensureGlobalListeners();
      invokeActiveHoverReset();
      var tokens = getThemeTokens(el);
      activeHoverOwner = el || null;
      if (typeof onReset === 'function') {
        activeHoverReset = function () {
          activeHoverReset = null;
          activeHoverOwner = null;
          onReset();
          hideTooltip();
        };
      }
      showTooltip(evt, tokens, function (tip) {
        buildFn(tip, tokens, {
          title: addTipTitle,
          row: addTipRow,
          formatCount: function (v, unit) {
            return formatTooltipValue(v, fmt, unit || '', null);
          }
        });
      });
    },
    move: positionTooltip,
    hide: function () {
      if (!invokeActiveHoverReset()) {
        hideTooltip();
      }
    }
  };
})(typeof window !== 'undefined' ? window : globalThis);

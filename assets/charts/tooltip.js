/* Antigravity Token Dashboard - Charts Tooltip DOM Lifecycle & Layout-Free Positioning */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;
  var fmt = H.fmt;
  var getThemeTokens = H.getThemeTokens;

  var tooltipEl = null;
  var globalListenersBound = false;

  var tipW = 0;
  var tipH = 0;
  var tipVisible = false;
  var tipPaintedVisible = false;
  var tipSizeDirty = true;
  var tipRafId = 0;
  var pendingTipX = 0;
  var pendingTipY = 0;
  var lastTipX = NaN;
  var lastTipY = NaN;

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
    if (!invokeActiveHoverReset()) hideTooltip();
  }

  function onLayoutTransitionEnd(e) {
    var prop = e && e.propertyName ? String(e.propertyName) : '';
    if (!prop || LAYOUT_PROP_RE.test(prop)) rectEpoch += 1;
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

  function styleTooltipBase(st) {
    st.position = 'fixed';
    st.left = '0px';
    st.top = '0px';
    st.transform = 'translate3d(-9999px, -9999px, 0)';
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
  }

  function ensureTooltip() {
    if (typeof document === 'undefined' || !document.body) return null;
    if (!tooltipEl || !tooltipEl.isConnected) {
      tooltipEl = document.createElement('div');
      tooltipEl.setAttribute('data-charts-tooltip', '1');
      styleTooltipBase(tooltipEl.style);
      document.body.appendChild(tooltipEl);
      tipVisible = false;
      tipPaintedVisible = false;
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
    var wasVisible = tipVisible || tipPaintedVisible;
    tipVisible = false;
    tipPaintedVisible = false;
    lastTipX = NaN;
    lastTipY = NaN;
    cancelTooltipRaf();
    if (!tooltipEl || !wasVisible) return;
    tooltipEl.style.opacity = '0';
    tooltipEl.style.visibility = 'hidden';
    tooltipEl.style.willChange = 'auto';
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
    var left = clientX + 14;
    var top = clientY + 14;
    if (left + w > vw - 10) left = clientX - w - 14;
    if (top + h > vh - 10) top = clientY - h - 14;
    left = Math.max(8, Math.min(left, vw - w - 8));
    top = Math.max(8, Math.min(top, vh - h - 8));
    return { x: Math.round(left), y: Math.round(top) };
  }

  function flushTooltipPosition() {
    tipRafId = 0;
    if (!tooltipEl || !tipVisible) return;
    if (tipSizeDirty) {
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
    if (!tipPaintedVisible) {
      tipPaintedVisible = true;
      tooltipEl.style.willChange = 'transform, opacity';
      tooltipEl.style.visibility = 'visible';
      tooltipEl.style.opacity = '1';
    }
  }

  function positionTooltip(clientX, clientY) {
    if (!tooltipEl || !tipVisible) return;
    if (!tipSizeDirty && tipPaintedVisible && !isNaN(lastTipX) && clientX === pendingTipX && clientY === pendingTipY) return;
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
    applyTooltipTheme(tip, tokens);
    tip.textContent = '';
    buildFn(tip);
    tipSizeDirty = true;
    tipVisible = true;
    var cx = evt && typeof evt.clientX === 'number' ? evt.clientX : pendingTipX;
    var cy = evt && typeof evt.clientY === 'number' ? evt.clientY : pendingTipY;
    positionTooltip(cx, cy);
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
  H.clearAndPrepare = clearAndPrepare;

  Charts.invalidateRects = function () { rectEpoch += 1; };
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
          title: H.addTipTitle,
          row: H.addTipRow,
          formatCount: function (v, unit) {
            return H.formatTooltipValue(v, fmt, unit || '', null);
          }
        });
      });
    },
    move: positionTooltip,
    hide: function () {
      if (!invokeActiveHoverReset()) hideTooltip();
    }
  };
})(typeof window !== 'undefined' ? window : globalThis);

/* Antigravity Token Dashboard - Charts Theme Tokens, Scales, Text Metrics & Bucketing */
(function (root) {
  'use strict';
  var Charts = root.Charts;
  if (!Charts || !Charts._) return;
  var H = Charts._;

  var cachedThemeKey = null;
  var cachedThemeTokens = null;
  var themeVersion = 0;

  function parseRgb(colorStr) {
    if (!colorStr || typeof colorStr !== 'string') return null;
    var s = colorStr.trim();
    var hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(s);
    if (hex) {
      var h = hex[1];
      if (h.length === 3) {
        return [parseInt(h[0] + h[0], 16), parseInt(h[1] + h[1], 16), parseInt(h[2] + h[2], 16)];
      }
      return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    }
    var rgb = /^rgba?\(\s*([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*([\d.]+)/i.exec(s);
    return rgb ? [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])] : null;
  }

  function isLightTheme(textColor) {
    var rgb = parseRgb(textColor);
    if (!rgb) return false;
    var luminance = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
    return luminance < 0.5;
  }

  function getCurrentThemeKey() {
    if (typeof document !== 'undefined' && document.documentElement) {
      return document.documentElement.getAttribute('data-theme') || 'dark';
    }
    return 'dark';
  }

  function invalidateThemeCache() {
    cachedThemeKey = null;
    cachedThemeTokens = null;
  }

  function readStyleProps(targetEl) {
    if (!targetEl || typeof getComputedStyle !== 'function') return null;
    var cs = getComputedStyle(targetEl);
    return {
      text: cs.getPropertyValue('--text').trim(),
      muted: cs.getPropertyValue('--muted').trim(),
      numSub: cs.getPropertyValue('--num-sub').trim(),
      grid: cs.getPropertyValue('--grid').trim(),
      card: cs.getPropertyValue('--card').trim()
    };
  }

  function readCssThemeVars(el) {
    var rootEl = typeof document !== 'undefined' ? document.documentElement : null;
    var targetEl = (el && el.isConnected) ? el : rootEl;
    var primary = readStyleProps(targetEl) || { text: '', muted: '', numSub: '', grid: '', card: '' };
    if ((!primary.text || !primary.muted || !primary.numSub || !primary.grid || !primary.card) && rootEl && targetEl !== rootEl) {
      var fallback = readStyleProps(rootEl);
      if (fallback) {
        primary.text = primary.text || fallback.text;
        primary.muted = primary.muted || fallback.muted;
        primary.numSub = primary.numSub || fallback.numSub;
        primary.grid = primary.grid || fallback.grid;
        primary.card = primary.card || fallback.card;
      }
    }
    var textExplicit = Boolean(primary.text);
    var resolvedMuted = primary.muted || '#8f96a6';
    return {
      text: primary.text || '#f3f4f6',
      textExplicit: textExplicit,
      muted: resolvedMuted,
      numSub: primary.numSub || resolvedMuted,
      grid: primary.grid || 'rgba(255, 255, 255, 0.09)',
      card: primary.card || 'rgba(21, 23, 30, 0.86)'
    };
  }

  function getThemeTokens(el) {
    var key = getCurrentThemeKey();
    if (cachedThemeTokens && cachedThemeKey === key) return cachedThemeTokens;
    var vars = readCssThemeVars(el);
    themeVersion += 1;
    cachedThemeKey = key;
    cachedThemeTokens = {
      key: key,
      version: themeVersion,
      text: vars.text,
      muted: vars.muted,
      numSub: vars.numSub,
      grid: vars.grid,
      card: vars.card,
      light: vars.textExplicit ? isLightTheme(vars.text) : (key === 'light')
    };
    return cachedThemeTokens;
  }

  function getPalette(isLight) {
    var light = isLight === undefined ? getThemeTokens().light : Boolean(isLight);
    return (light ? H.LIGHT_PALETTE : H.DARK_PALETTE).slice();
  }

  function getActivePalette(tokens) {
    return tokens && tokens.light ? H.LIGHT_PALETTE : H.DARK_PALETTE;
  }

  function estimateTextWidth(str, fontSize) {
    var s = String(str || '');
    var w = 0;
    for (var i = 0; i < s.length; i++) {
      w += s.charCodeAt(i) > 255 ? fontSize : fontSize * 0.58;
    }
    return w;
  }

  function truncateText(str, maxPx, fontSize) {
    var s = String(str || '');
    if (estimateTextWidth(s, fontSize) <= maxPx) return s;
    var ell = '…';
    var ellW = estimateTextWidth(ell, fontSize);
    var cur = 0;
    var out = '';
    for (var i = 0; i < s.length; i++) {
      var cw = s.charCodeAt(i) > 255 ? fontSize : fontSize * 0.58;
      if (cur + cw + ellW > maxPx) break;
      out += s[i];
      cur += cw;
    }
    return out + ell;
  }

  function computeNiceStep(rough, integerTicks) {
    if (integerTicks && rough <= 1) return 1;
    var pow10 = Math.pow(10, Math.floor(Math.log10(rough)));
    var norm = rough / pow10;
    var stepNorm = (integerTicks && pow10 < 10)
      ? (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10)
      : (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10);
    var step = stepNorm * pow10;
    return integerTicks ? Math.max(1, Math.round(step)) : step;
  }

  function niceScale(maxVal, targetTicks, integerTicks) {
    var ticksCount = targetTicks || 4;
    if (!Number.isFinite(maxVal) || !(maxVal > 0)) return { max: 1, ticks: [0, 1] };
    var step = computeNiceStep(maxVal / ticksCount, integerTicks);
    if (!Number.isFinite(step) || !(step > 0)) return { max: maxVal, ticks: [0, maxVal] };
    var niceMax = Math.ceil(maxVal / step - 1e-9) * step;
    if (!Number.isFinite(niceMax) || !(niceMax > 0)) niceMax = maxVal;
    var useFixed = step >= 1e-18 && step < 1e20;
    var decimals = useFixed ? Math.min(20, Math.max(0, 1 - Math.floor(Math.log10(step)))) : 0;
    if (useFixed) {
      var roundedMax = Number(niceMax.toFixed(decimals));
      if (Number.isFinite(roundedMax) && roundedMax > 0) niceMax = roundedMax;
    }
    var count = Math.min(20, Math.max(1, Math.round(niceMax / step)));
    var tickStep = niceMax / count;
    var ticks = [];
    for (var i = 0; i <= count; i++) {
      var tv = i === count ? niceMax : i * tickStep;
      ticks.push(useFixed ? Number(tv.toFixed(decimals)) : tv);
    }
    return { max: niceMax, ticks: ticks };
  }

  function computeLeftPad(scale, formatFn, vbW, padR) {
    var maxTickW = 0;
    for (var i = 0; i < scale.ticks.length; i++) {
      var tw = estimateTextWidth(String(formatFn(scale.ticks[i])), 11);
      if (tw > maxTickW) maxTickW = tw;
    }
    var padL = Math.max(54, Math.ceil(maxTickW * 1.06) + 14);
    if (vbW && padR !== undefined) {
      var maxAllowed = Math.max(54, vbW - padR - 60);
      if (padL > maxAllowed) padL = maxAllowed;
    }
    return padL;
  }

  function summarizeBucketSlice(values, start, end, mode, useWeights, weights) {
    var sum = 0;
    var wValSum = 0;
    var wSum = 0;
    var mx = -Infinity;
    var valid = 0;
    for (var i = start; i <= end; i++) {
      var v = values[i];
      if (v === null || v === undefined) continue;
      valid += 1;
      sum += v;
      if (v > mx) mx = v;
      if (!useWeights) continue;
      var w = Number(weights[i]);
      if (isFinite(w) && w > 0) {
        wValSum += v * w;
        wSum += w;
      }
    }
    var value = null;
    if (valid > 0) {
      if (mode === 'avg') value = (useWeights && wSum > 0) ? (wValSum / wSum) : (sum / valid);
      else if (mode === 'max') value = mx;
      else value = sum;
    }
    return { start: start, end: end, count: end - start + 1, valid: valid, value: value, sum: valid > 0 ? sum : null };
  }

  // Groups consecutive points into buckets of `size`. null/undefined entries are missing samples.
  function bucketValues(values, size, mode, weights) {
    var n = values.length;
    var bs = Math.max(1, Math.floor(size) || 1);
    var useWeights = mode === 'avg' && Array.isArray(weights) && weights.length === n;
    var out = [];
    for (var start = 0; start < n; start += bs) {
      var end = Math.min(n, start + bs) - 1;
      out.push(summarizeBucketSlice(values, start, end, mode, useWeights, weights));
    }
    return out;
  }

  H.getThemeTokens = getThemeTokens;
  H.getPalette = getPalette;
  H.getActivePalette = getActivePalette;
  H.estimateTextWidth = estimateTextWidth;
  H.truncateText = truncateText;
  H.niceScale = niceScale;
  H.computeLeftPad = computeLeftPad;
  H.bucketValues = bucketValues;

  Charts.niceScale = niceScale;
  Charts.bucketValues = bucketValues;
  Charts.getPalette = getPalette;
  Charts.invalidateThemeCache = invalidateThemeCache;
  Charts._internal.niceScale = niceScale;
  Charts._internal.bucketValues = bucketValues;
})(typeof window !== 'undefined' ? window : globalThis);

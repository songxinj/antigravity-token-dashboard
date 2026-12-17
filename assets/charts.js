/* Antigravity Token Dashboard - Charts Core (Palettes, Formatting, Scales, SVG & Bucketing) */
(function (root) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var DARK_PALETTE = [
    '#51b7fe',
    '#35d298',
    '#2dd3c0',
    '#a58bf9',
    '#f4727e',
    '#f2ba50',
    '#ea8ad2',
    '#f5925b',
    '#6e9bf8',
    '#96d462',
    '#c48bf9',
    '#f685a2',
    '#56cde8',
    '#6be0b2',
    '#f5ca6e',
    '#939ef9',
    '#f48a8a',
    '#7fc8f8',
    '#b5cf74',
    '#8f96a6'
  ];
  var LIGHT_PALETTE = [
    '#51b7fe',
    '#35d298',
    '#2dd3c0',
    '#a58bf9',
    '#f4727e',
    '#f2ba50',
    '#dd74c2',
    '#ee864b',
    '#5c8ef2',
    '#80c44b',
    '#b376ef',
    '#ec6f90',
    '#3dbbd9',
    '#4dd09d',
    '#e5b142',
    '#7d89f2',
    '#e87474',
    '#62b4eb',
    '#9db95a',
    '#71717a'
  ];

  var BAR_MIN_STEP = 3;
  var BUCKET_MODE_LABELS = { sum: '合计', avg: '均值', max: '最大' };

  var uidSeq = 0;

  // Theme token cache state
  var cachedThemeKey = null;
  var cachedThemeTokens = null;
  var themeVersion = 0;

  function nextId(prefix) {
    uidSeq += 1;
    return 'agy-c-' + prefix + '-' + uidSeq;
  }

  function safeNumber(v) {
    var n = Number(v);
    return Number.isFinite(n) ? n : 0;
  }

  function isValidNumber(v) {
    return v !== null && v !== undefined && v !== '' && typeof v !== 'boolean' && Number.isFinite(Number(v));
  }

  function safeColor(color, fallback) {
    if (typeof color !== 'string') return fallback;
    var c = color.trim();
    if (!c || /[<>"';]|url\(|expression\(/i.test(c)) return fallback;
    return c;
  }

  function fmt(n) {
    var num = Number(n);
    if (!Number.isFinite(num)) return '0';
    var sign = num < 0 ? '-' : '';
    var abs = Math.abs(num);

    if (abs < 1000) {
      if (abs >= 999.5) {
        return sign + '1K';
      }
      if (Math.abs(abs - Math.round(abs)) < 1e-6) {
        var roundedInt = Math.round(abs);
        return (roundedInt === 0 ? '' : sign) + String(roundedInt);
      }
      var fixedSub = abs.toFixed(1).replace(/\.0$/, '');
      if (Number(fixedSub) >= 1000) {
        return sign + '1K';
      }
      return (Number(fixedSub) === 0 ? '' : sign) + fixedSub;
    }

    var units = [
      { v: 1e12, s: 'T' },
      { v: 1e9, s: 'B' },
      { v: 1e6, s: 'M' },
      { v: 1e3, s: 'K' }
    ];

    for (var i = 0; i < units.length; i++) {
      if (abs >= units[i].v) {
        var scaled = abs / units[i].v;
        var digits = scaled >= 10 ? 1 : 2;
        var rounded = Number(scaled.toFixed(digits));
        if (rounded >= 1000 && i > 0) {
          return sign + '1' + units[i - 1].s;
        }
        var str = scaled.toFixed(digits).replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1');
        return sign + str + units[i].s;
      }
    }
    return sign + String(Math.round(abs));
  }

  function fmtFull(n) {
    var num = Number(n);
    if (!Number.isFinite(num)) return '0';
    var sign = num < 0 ? '-' : '';
    var abs = Math.abs(num);
    if (abs < 1e-6) return '0';
    var isInt = Math.abs(abs - Math.round(abs)) < 1e-6;
    if (isInt) {
      var roundedInt = Math.round(abs);
      return (roundedInt === 0 ? '' : sign) + String(roundedInt).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }
    var trimmed = abs.toFixed(2).replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1');
    if (Number(trimmed) === 0) return '0';
    var parts = trimmed.split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return sign + (parts.length > 1 ? parts[0] + '.' + parts[1] : parts[0]);
  }

  // Single source of truth for dual number display: compact (K/M/B/T) + exact (comma-separated)
  function fmtDual(n) {
    var compact = fmt(n);
    var full = fmtFull(n);
    return { compact: compact, full: full, same: compact === full };
  }

  function parseRgb(colorStr) {
    if (!colorStr || typeof colorStr !== 'string') return null;
    var s = colorStr.trim();
    var hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(s);
    if (hex) {
      var h = hex[1];
      if (h.length === 3) {
        return [
          parseInt(h[0] + h[0], 16),
          parseInt(h[1] + h[1], 16),
          parseInt(h[2] + h[2], 16)
        ];
      }
      return [
        parseInt(h.slice(0, 2), 16),
        parseInt(h.slice(2, 4), 16),
        parseInt(h.slice(4, 6), 16)
      ];
    }
    var rgb = /^rgba?\(\s*([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*([\d.]+)/i.exec(s);
    if (rgb) {
      return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])];
    }
    return null;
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

  function readCssThemeVars(el) {
    var text = '';
    var muted = '';
    var numSub = '';
    var grid = '';
    var card = '';
    if (typeof getComputedStyle === 'function') {
      var rootEl = typeof document !== 'undefined' ? document.documentElement : null;
      var targetEl = (el && el.isConnected) ? el : rootEl;
      if (targetEl) {
        var cs = getComputedStyle(targetEl);
        text = cs.getPropertyValue('--text').trim();
        muted = cs.getPropertyValue('--muted').trim();
        numSub = cs.getPropertyValue('--num-sub').trim();
        grid = cs.getPropertyValue('--grid').trim();
        card = cs.getPropertyValue('--card').trim();
      }
      if ((!text || !muted || !numSub || !grid || !card) && rootEl && targetEl !== rootEl) {
        var rootCs = getComputedStyle(rootEl);
        if (!text) text = rootCs.getPropertyValue('--text').trim();
        if (!muted) muted = rootCs.getPropertyValue('--muted').trim();
        if (!numSub) numSub = rootCs.getPropertyValue('--num-sub').trim();
        if (!grid) grid = rootCs.getPropertyValue('--grid').trim();
        if (!card) card = rootCs.getPropertyValue('--card').trim();
      }
    }
    var textExplicit = Boolean(text);
    var resolvedMuted = muted || '#8f96a6';
    return {
      text: text || '#f3f4f6',
      textExplicit: textExplicit,
      muted: resolvedMuted,
      numSub: numSub || resolvedMuted,
      grid: grid || 'rgba(255, 255, 255, 0.09)',
      card: card || 'rgba(21, 23, 30, 0.86)'
    };
  }

  function getThemeTokens(el) {
    var key = getCurrentThemeKey();
    if (cachedThemeTokens && cachedThemeKey === key) {
      return cachedThemeTokens;
    }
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
    return (light ? LIGHT_PALETTE : DARK_PALETTE).slice();
  }

  function getActivePalette(tokens) {
    return tokens && tokens.light ? LIGHT_PALETTE : DARK_PALETTE;
  }

  function createSvgEl(tag, attrs, text) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      var keys = Object.keys(attrs);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        if (attrs[k] !== undefined && attrs[k] !== null) {
          node.setAttribute(k, String(attrs[k]));
        }
      }
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function createResponsiveSvg(vbW, vbH) {
    var svg = createSvgEl('svg', {
      viewBox: '0 0 ' + vbW + ' ' + vbH,
      width: '100%',
      preserveAspectRatio: 'xMidYMid meet'
    });
    svg.style.width = '100%';
    svg.style.height = 'auto';
    svg.style.display = 'block';
    svg.style.overflow = 'visible';
    return svg;
  }

  function measureWidth(el, fallback, minW) {
    var w = el && el.clientWidth ? el.clientWidth : 0;
    if (!w && el && typeof el.getBoundingClientRect === 'function') {
      w = el.getBoundingClientRect().width || 0;
    }
    if (!w || w < 120) return fallback;
    return Math.max(minW || 240, Math.min(Math.round(w), 1400));
  }

  function resolveWidth(el, opts, fallback, minW) {
    var optW = opts && opts.width !== undefined && opts.width !== null ? Number(opts.width) : 0;
    if (Number.isFinite(optW) && optW > 0) {
      return Math.max(minW || 0, Math.min(Math.round(optW), 1400));
    }
    return measureWidth(el, fallback, minW);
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

  function niceScale(maxVal, targetTicks, integerTicks) {
    var ticksCount = targetTicks || 4;
    if (!(maxVal > 0)) {
      return { max: 1, ticks: [0, 1] };
    }
    var rough = maxVal / ticksCount;
    var step;
    if (integerTicks && rough <= 1) {
      step = 1;
    } else {
      var pow10 = Math.pow(10, Math.floor(Math.log10(rough)));
      var norm = rough / pow10;
      var stepNorm;
      if (integerTicks && pow10 < 10) {
        stepNorm = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10;
      } else {
        stepNorm = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
      }
      step = stepNorm * pow10;
      if (integerTicks) {
        step = Math.max(1, Math.round(step));
      }
    }
    var niceMax = Math.ceil(maxVal / step - 1e-9) * step;
    if (niceMax <= 0) niceMax = step;
    // Round to step precision to avoid IEEE-754 artifacts (e.g. 0.30000000000000004)
    var decimals = Math.min(20, Math.max(0, 1 - Math.floor(Math.log10(step))));
    niceMax = Number(niceMax.toFixed(decimals));
    var ticks = [];
    var count = Math.round(niceMax / step);
    for (var i = 0; i <= count; i++) {
      ticks.push(Number((i * step).toFixed(decimals)));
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

  // Groups consecutive points into buckets of `size`. null/undefined entries are missing samples:
  // they never contribute to sum/avg/max; a bucket with no valid sample has value null.
  // When `weights` is supplied in 'avg' mode, computes weighted average Σ(v*w)/Σw (e.g. Σout/Σdur).
  function bucketValues(values, size, mode, weights) {
    var n = values.length;
    var bs = Math.max(1, Math.floor(size) || 1);
    var useWeights = mode === 'avg' && Array.isArray(weights) && weights.length === n;
    var out = [];
    for (var start = 0; start < n; start += bs) {
      var end = Math.min(n, start + bs) - 1;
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
        if (useWeights) {
          var w = Number(weights[i]);
          if (isFinite(w) && w > 0) {
            wValSum += v * w;
            wSum += w;
          }
        }
        if (v > mx) mx = v;
      }
      var value = null;
      if (valid > 0) {
        if (mode === 'avg') {
          value = (useWeights && wSum > 0) ? (wValSum / wSum) : (sum / valid);
        } else if (mode === 'max') {
          value = mx;
        } else {
          value = sum;
        }
      }
      out.push({ start: start, end: end, count: end - start + 1, valid: valid, value: value, sum: valid > 0 ? sum : null });
    }
    return out;
  }

  var coreHelpers = {
    SVG_NS: SVG_NS,
    DARK_PALETTE: DARK_PALETTE,
    LIGHT_PALETTE: LIGHT_PALETTE,
    BAR_MIN_STEP: BAR_MIN_STEP,
    BUCKET_MODE_LABELS: BUCKET_MODE_LABELS,
    nextId: nextId,
    safeNumber: safeNumber,
    isValidNumber: isValidNumber,
    safeColor: safeColor,
    fmt: fmt,
    fmtFull: fmtFull,
    fmtDual: fmtDual,
    getThemeTokens: getThemeTokens,
    getPalette: getPalette,
    getActivePalette: getActivePalette,
    createSvgEl: createSvgEl,
    createResponsiveSvg: createResponsiveSvg,
    resolveWidth: resolveWidth,
    estimateTextWidth: estimateTextWidth,
    truncateText: truncateText,
    niceScale: niceScale,
    computeLeftPad: computeLeftPad,
    bucketValues: bucketValues
  };

  root.Charts = {
    fmt: fmt,
    fmtFull: fmtFull,
    fmtDual: fmtDual,
    niceScale: niceScale,
    bucketValues: bucketValues,
    DARK_PALETTE: DARK_PALETTE,
    LIGHT_PALETTE: LIGHT_PALETTE,
    getPalette: getPalette,
    invalidateThemeCache: invalidateThemeCache,
    _: coreHelpers,
    _internal: {
      niceScale: niceScale,
      bucketValues: bucketValues,
      resolveWidth: resolveWidth
    }
  };
})(typeof window !== 'undefined' ? window : globalThis);

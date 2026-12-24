/* Antigravity Token Dashboard - Charts Core (Palettes, Number Formatters & SVG DOM Primitives) */
(function (root) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var DARK_PALETTE = [
    '#51b7fe', '#35d298', '#2dd3c0', '#a58bf9', '#f4727e',
    '#f2ba50', '#ea8ad2', '#f5925b', '#6e9bf8', '#96d462',
    '#c48bf9', '#f685a2', '#56cde8', '#6be0b2', '#f5ca6e',
    '#939ef9', '#f48a8a', '#7fc8f8', '#b5cf74', '#8f96a6'
  ];
  var LIGHT_PALETTE = [
    '#51b7fe', '#35d298', '#2dd3c0', '#a58bf9', '#f4727e',
    '#f2ba50', '#dd74c2', '#ee864b', '#5c8ef2', '#80c44b',
    '#b376ef', '#ec6f90', '#3dbbd9', '#4dd09d', '#e5b142',
    '#7d89f2', '#e87474', '#62b4eb', '#9db95a', '#71717a'
  ];

  var BAR_MIN_STEP = 3;
  var BUCKET_MODE_LABELS = { sum: '合计', avg: '均值', max: '最大' };
  var COMPACT_UNITS = [
    { v: 1e12, s: 'T' },
    { v: 1e9, s: 'B' },
    { v: 1e6, s: 'M' },
    { v: 1e3, s: 'K' }
  ];

  var uidSeq = 0;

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

  function fmtSubThousand(abs, sign) {
    if (abs >= 999.5) return sign + '1K';
    if (Math.abs(abs - Math.round(abs)) < 1e-6) {
      var roundedInt = Math.round(abs);
      return (roundedInt === 0 ? '' : sign) + String(roundedInt);
    }
    var fixedSub = abs.toFixed(1).replace(/\.0$/, '');
    if (Number(fixedSub) >= 1000) return sign + '1K';
    return (Number(fixedSub) === 0 ? '' : sign) + fixedSub;
  }

  function fmt(n) {
    var num = Number(n);
    if (!Number.isFinite(num)) return '0';
    var sign = num < 0 ? '-' : '';
    var abs = Math.abs(num);
    if (abs < 1000) return fmtSubThousand(abs, sign);

    for (var i = 0; i < COMPACT_UNITS.length; i++) {
      if (abs >= COMPACT_UNITS[i].v) {
        var scaled = abs / COMPACT_UNITS[i].v;
        var digits = scaled >= 10 ? 1 : 2;
        var rounded = Number(scaled.toFixed(digits));
        if (rounded >= 1000 && i > 0) return sign + '1' + COMPACT_UNITS[i - 1].s;
        var str = scaled.toFixed(digits).replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1');
        return sign + str + COMPACT_UNITS[i].s;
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
    if (Math.abs(abs - Math.round(abs)) < 1e-6) {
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
    createSvgEl: createSvgEl,
    createResponsiveSvg: createResponsiveSvg,
    resolveWidth: resolveWidth
  };

  root.Charts = {
    fmt: fmt,
    fmtFull: fmtFull,
    fmtDual: fmtDual,
    DARK_PALETTE: DARK_PALETTE,
    LIGHT_PALETTE: LIGHT_PALETTE,
    _: coreHelpers,
    _internal: {
      resolveWidth: resolveWidth
    }
  };
})(typeof window !== 'undefined' ? window : globalThis);

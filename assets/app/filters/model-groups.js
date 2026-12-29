/* Antigravity Token Dashboard - Model Filter Family Merging & Category Grouping */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var TIER_PAREN_RE = /\s*\((XHigh|Extra|High|Medium|Low|Minimal|None|Max|Thinking|Tiered)\)\s*$/i;
  var TIER_WORD_RE = /\s+(Tiered)\s*$/i;
  var TIER_SLUG_RE = /-(xhigh|extra|high|medium|low|minimal|none|max|thinking|tiered)$/i;
  var TIER_CANONICAL = {
    xhigh: 'XHigh', extra: 'Extra', high: 'High', medium: 'Medium', low: 'Low',
    minimal: 'Minimal', none: 'None', max: 'Max', thinking: 'Thinking', tiered: 'Tiered'
  };
  var TIER_ORDER = {
    Max: 1, XHigh: 2, Extra: 3, High: 4, Medium: 5,
    Low: 6, Minimal: 7, None: 8, Thinking: 9, Tiered: 10
  };

  var MODEL_CATEGORY_GROUPS = [
    { key: 'gemini', label: 'Gemini', summaryLabel: 'Gemini', isPrimary: true },
    { key: 'claude', label: 'Claude', summaryLabel: 'Claude', isPrimary: true },
    { key: 'other', label: '其他', summaryLabel: '其他模型', isPrimary: false }
  ];
  var MODEL_CATEGORY_LABELS = { gemini: 'gemini', claude: 'claude', other: '其他' };

  var cachedSortedRef = null;
  var cachedSortedLen = -1;
  var cachedMergedItems = [];

  function getModelCategoryKey(name) {
    var s = String(name || '');
    if (/\bclaude\b/i.test(s)) return 'claude';
    if (/\bgemini\b|orchestrator\s*\(/i.test(s)) return 'gemini';
    return 'other';
  }

  function parseModelFilterFamily(modelName) {
    var raw = String(modelName || 'unknown').trim();
    var name = raw;
    var tiers = [];
    while (name) {
      var m = TIER_PAREN_RE.exec(name) || TIER_WORD_RE.exec(name) || TIER_SLUG_RE.exec(name);
      if (!m) break;
      var candidate = name.slice(0, m.index).trim();
      if (!candidate) break;
      var tier = TIER_CANONICAL[m[1].toLowerCase()] || m[1];
      if (tiers.indexOf(tier) === -1) tiers.push(tier);
      name = candidate;
    }
    return { family: name || raw, tiers: tiers };
  }

  function getModelFilterFamily(modelName) {
    return parseModelFilterFamily(modelName).family;
  }

  function sortTierLabels(tiers) {
    return tiers.slice().sort(function (a, b) {
      return (TIER_ORDER[a] || 99) - (TIER_ORDER[b] || 99) || String(a).localeCompare(String(b));
    });
  }

  function mergeSortedModelsToFamilies(sortedModels) {
    if (!Array.isArray(sortedModels) || !sortedModels.length) return [];
    if (sortedModels === cachedSortedRef && sortedModels.length === cachedSortedLen) {
      return cachedMergedItems;
    }
    var byFamily = Object.create(null);
    var out = [];
    for (var i = 0; i < sortedModels.length; i++) {
      var mod = sortedModels[i];
      var parsed = parseModelFilterFamily(mod.name);
      var fam = parsed.family;
      var entry = byFamily[fam];
      if (!entry) {
        entry = {
          key: fam, name: fam, keys: [], rawNames: [], tiers: [],
          primaryIdx: mod.idx, primaryTotal: Number(mod.total) || 0, total: 0
        };
        byFamily[fam] = entry;
        out.push(entry);
      }
      entry.keys.push(mod.idx);
      entry.rawNames.push(mod.name);
      var modTotal = Number(mod.total) || 0;
      entry.total += modTotal;
      if (modTotal > entry.primaryTotal) {
        entry.primaryTotal = modTotal;
        entry.primaryIdx = mod.idx;
      }
      for (var t = 0; t < parsed.tiers.length; t++) {
        if (entry.tiers.indexOf(parsed.tiers[t]) === -1) entry.tiers.push(parsed.tiers[t]);
      }
    }
    var cmp = App.compareText || function (a, b) { return String(a).localeCompare(String(b)); };
    for (var k = 0; k < out.length; k++) out[k].tiers = sortTierLabels(out[k].tiers);
    out.sort(function (a, b) { return b.total - a.total || cmp(a.name, b.name); });
    cachedSortedRef = sortedModels;
    cachedSortedLen = sortedModels.length;
    cachedMergedItems = out;
    return out;
  }

  function matchesModelFamily(item, q) {
    if (item.name.toLowerCase().indexOf(q) !== -1) return true;
    var catLbl = MODEL_CATEGORY_LABELS[getModelCategoryKey(item.name)] || '';
    if (catLbl.indexOf(q) !== -1) return true;
    for (var i = 0; i < item.rawNames.length; i++) {
      if (item.rawNames[i].toLowerCase().indexOf(q) !== -1) return true;
    }
    return false;
  }

  function formatModelFamilyTitle(item) {
    var tokStr = '全量 ' + App.fmtFull(item.total) + ' Token';
    if (item.rawNames.length > 1) {
      var tierStr = item.tiers.length ? ('：' + item.tiers.join(' / ')) : '';
      return item.name + '（含 ' + item.rawNames.length + ' 档' + tierStr + ' · ' + tokStr + '）';
    }
    var raw = item.rawNames[0] || item.name;
    var label = raw !== item.name ? (item.name + ' · ' + raw) : item.name;
    return label + '（' + tokStr + '）';
  }

  function findSingleFullySelectedItem(items, selected) {
    var matched = null;
    for (var i = 0; i < items.length; i++) {
      var keys = items[i].keys;
      var hit = 0;
      for (var j = 0; j < keys.length; j++) {
        if (selected.has(keys[j])) hit += 1;
      }
      if (hit === 0) continue;
      if (hit !== keys.length || matched) return null;
      matched = items[i];
    }
    return matched;
  }

  function countAnySelectedItems(items, selected) {
    var count = 0;
    for (var i = 0; i < items.length; i++) {
      var keys = items[i].keys;
      for (var j = 0; j < keys.length; j++) {
        if (selected.has(keys[j])) { count += 1; break; }
      }
    }
    return count;
  }

  function formatModelFilterSummary(items, selected, rawModels, exactGroup) {
    var totalFamilies = items.length;
    if (totalFamilies === 0) return '暂无模型';
    var totalRaw = 0;
    for (var i = 0; i < totalFamilies; i++) totalRaw += items[i].keys.length;
    if (selected.size === 0) return '未选择模型';
    if (selected.size >= totalRaw) return '全部模型 (' + totalFamilies + ')';
    if (selected.size === 1) {
      var onlyIdx = Array.from(selected)[0];
      return (rawModels && rawModels[onlyIdx]) || '已选 1 个模型';
    }
    var onlyFam = findSingleFullySelectedItem(items, selected);
    if (onlyFam) return onlyFam.name;
    if (exactGroup) return exactGroup.summaryLabel + ' (' + exactGroup.items.length + ')';
    return '已选 ' + countAnySelectedItems(items, selected) + ' / ' + totalFamilies + ' 个模型';
  }

  App.MODEL_CATEGORY_GROUPS = MODEL_CATEGORY_GROUPS;
  App.getModelCategoryKey = getModelCategoryKey;
  App.getModelFilterFamily = getModelFilterFamily;
  App.ModelFilterGroups = {
    getMergedItems: mergeSortedModelsToFamilies,
    matches: matchesModelFamily,
    formatTitle: formatModelFamilyTitle,
    formatSummary: formatModelFilterSummary,
    countAnySelected: countAnySelectedItems
  };
})(typeof window !== 'undefined' ? window : globalThis);

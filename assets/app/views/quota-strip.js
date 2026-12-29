/* Antigravity Token Dashboard - Account 5h / Weekly Quota: Topbar Trigger + Detail Popover View */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};

  var TIER_RANK = { ok: 0, warn: 1, danger: 2 };
  var WINDOW_ORDER = { '5h': 0, weekly: 1 };
  var STATE_TEXT = { ok: '充足', warn: '偏紧', danger: '告急' };
  var BRAND_ICONS = {
    gemini: '<path d="M12 3c.5 4.6 4.4 8.5 9 9-4.6.5-8.5 4.4-9 9-.5-4.6-4.4-8.5-9-9 4.6-.5 8.5-4.4 9-9z" fill="currentColor" stroke="none"/>',
    claude: '<path d="M12 4v16M4 12h16M6.4 6.4l11.2 11.2M17.6 6.4L6.4 17.6"/>',
    other: '<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/>'
  };
  var CLOCK_ICON = '<svg class="quota-reset-icon" viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="8" r="6.2"/><path d="M8 4.8V8l2.2 1.4"/></svg>';
  var lastRenderedGroups = [];
  var activeTipTarget = null;

  function clamp01(val) {
    var n = Number(val);
    return isFinite(n) ? Math.max(0, Math.min(1, n)) : 0;
  }

  function formatQuotaPct(fraction) { return (clamp01(fraction) * 100).toFixed(2) + '%'; }

  // 顶栏空间有限：取整并向下舍入，避免 99.6% 被显示成误导性的 100%
  function formatCompactPct(fraction) {
    var pct = clamp01(fraction) * 100;
    if (pct >= 99.995) return '100%';
    if (pct <= 0.001) return '0%';
    return pct < 1 ? '<1%' : Math.floor(pct) + '%';
  }

  function quotaTier(fraction) {
    var pct = clamp01(fraction) * 100;
    return pct > 50 ? 'ok' : pct >= 20 ? 'warn' : 'danger';
  }

  function isDepleted(fraction) { return clamp01(fraction) * 100 <= 0.001; }
  function worstTier(a, b) { return (TIER_RANK[b] || 0) > (TIER_RANK[a] || 0) ? b : a; }
  function pad2(n) { return App.pad2 ? App.pad2(n) : (n < 10 ? '0' + n : String(n)); }

  function formatLocalStamp(ms) {
    var d = new Date(ms);
    if (isNaN(d.getTime())) return '';
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function isSameDate(a, b) {
    return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  }

  function formatQuotaReset(resetTime, fraction, nowMs) {
    var frac = clamp01(fraction);
    if (!resetTime) {
      return frac >= 0.9999
        ? { shortText: '满额未使用', absText: '满额未使用（开始消耗后启动重置周期）', expired: false }
        : { shortText: '重置时间待定', absText: '暂无重置时间', expired: false };
    }
    var resetMs = Date.parse(String(resetTime));
    if (!isFinite(resetMs)) {
      var rawStr = String(resetTime);
      return { shortText: rawStr, absText: rawStr, expired: false };
    }
    var absText = formatLocalStamp(resetMs);
    var diffMs = resetMs - nowMs;
    if (diffMs <= 0) return { shortText: '已到重置时间', absText: absText + '（已到期）', expired: true };

    var totalMin = Math.ceil(diffMs / 60000);
    var nowD = new Date(nowMs);
    var resD = new Date(resetMs);
    var hhmm = pad2(resD.getHours()) + ':' + pad2(resD.getMinutes());
    var hm = Math.floor(totalMin / 60) + 'h ' + pad2(totalMin % 60) + 'm';

    if (totalMin < 60) return { shortText: totalMin + 'm 后 · ' + hhmm, absText: absText, expired: false };
    if (totalMin < 1440) {
      if (isSameDate(nowD, resD)) return { shortText: hm + ' 后 · ' + hhmm, absText: absText, expired: false };
      var tomD = new Date(nowD.getFullYear(), nowD.getMonth(), nowD.getDate() + 1);
      if (isSameDate(tomD, resD)) return { shortText: '明日 ' + hhmm + ' 重置', absText: absText, expired: false };
      return { shortText: hm + ' 后重置', absText: absText, expired: false };
    }
    var days = Math.floor(totalMin / 1440);
    var remHrs = Math.floor((totalMin % 1440) / 60);
    return { shortText: remHrs > 0 ? (days + '天' + remHrs + 'h 后重置') : (days + '天后重置'), absText: absText, expired: false };
  }

  function resolveWindowMeta(bucket) {
    var win = bucket && bucket.window ? String(bucket.window).toLowerCase() : '';
    if (win === '5h') return { pill: '5h', label: '5 小时额度' };
    if (win === 'weekly') return { pill: '周', label: '周额度' };
    return { pill: win || '周期', label: (bucket && bucket.name) ? String(bucket.name) : '周期额度' };
  }

  function shortGroupName(name) {
    var s = String(name || '').trim();
    if (/claude/i.test(s) && /gpt/i.test(s)) return 'Claude/GPT';
    if (/gemini/i.test(s)) return 'Gemini';
    return s.replace(/\s+models$/i, '').trim() || '模型组';
  }

  function groupBrand(name) {
    if (/gemini/i.test(name)) return 'gemini';
    if (/claude|gpt|anthropic|openai/i.test(name)) return 'claude';
    return 'other';
  }

  function brandIconHtml(brand, cls, size) {
    return '<span class="' + cls + '" aria-hidden="true"><svg viewBox="0 0 24 24" width="' + size + '" height="' + size + '" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">' + BRAND_ICONS[brand] + '</svg></span>';
  }

  function extractGroupModels(group) {
    if (group && Array.isArray(group.models) && group.models.length) {
      return group.models.map(function (m) { return String(m || '').trim(); }).filter(Boolean);
    }
    var desc = group && group.description ? String(group.description).trim() : '';
    if (!desc) return [];
    var idx = desc.indexOf(':');
    var body = idx !== -1 ? desc.slice(idx + 1) : desc;
    var parts = body.split(/[,，、;\n]+/).map(function (s) { return s.replace(/\.$/, '').trim(); }).filter(Boolean);
    return parts.length >= 2 ? parts : [];
  }

  function sortBuckets(buckets) {
    if (!Array.isArray(buckets)) return [];
    return buckets.slice().sort(function (a, b) {
      var wa = WINDOW_ORDER[String(a && a.window || '').toLowerCase()];
      var wb = WINDOW_ORDER[String(b && b.window || '').toLowerCase()];
      return (wa === undefined ? 9 : wa) - (wb === undefined ? 9 : wb);
    });
  }

  // 分组状态取最差分桶：任一分桶耗尽即视为不可用，优先于普通「告急」
  function summarizeGroupState(buckets) {
    var tier = 'ok';
    for (var i = 0; i < buckets.length; i++) {
      var frac = clamp01(buckets[i] && buckets[i].remaining_fraction);
      if (isDepleted(frac)) return { tier: 'danger', text: '已耗尽' };
      tier = worstTier(tier, quotaTier(frac));
    }
    return { tier: tier, text: STATE_TEXT[tier] };
  }

  /* ---------- 顶栏剩余额度 ---------- */

  function buildMiniHtml(bucket) {
    var esc = App.escapeHtml;
    var frac = clamp01(bucket && bucket.remaining_fraction);
    var depleted = isDepleted(frac);
    var arc = depleted ? '' : '<circle class="quota-mini-arc" cx="10" cy="10" r="7" pathLength="100" stroke-dasharray="' + (frac * 100).toFixed(2) + ' 100"></circle>';
    return (
      '<span class="quota-mini is-' + quotaTier(frac) + (depleted ? ' is-depleted' : '') + '">' +
        '<svg class="quota-mini-ring" viewBox="0 0 20 20" aria-hidden="true"><circle class="quota-mini-bg" cx="10" cy="10" r="7"></circle>' + arc + '</svg>' +
        '<span class="quota-mini-label">' + esc(resolveWindowMeta(bucket).pill) + '</span>' +
        '<strong>' + esc(formatCompactPct(frac)) + '</strong>' +
      '</span>'
    );
  }

  function buildSummaryStateHtml(text, tier) {
    return '<span class="quota-sum-state"><span class="quota-sum-dot' + (tier ? ' is-' + tier : '') + '"></span>' + App.escapeHtml(text) + '</span>';
  }

  function buildSummaryHtml(payload, groups) {
    if (!payload || (payload.status === 'loading' && !groups.length)) return buildSummaryStateHtml('额度获取中…', 'loading');
    if (!groups.length && (payload.available === false || payload.status === 'unavailable')) return buildSummaryStateHtml('额度不可用', '');
    if (payload.status === 'error' && !groups.length) return buildSummaryStateHtml('额度获取失败', 'danger');
    if (!groups.length) return buildSummaryStateHtml(payload.description || '无周期限额', 'ok');
    var esc = App.escapeHtml;
    var html = '';
    for (var i = 0; i < groups.length; i++) {
      var name = String(groups[i] && groups[i].name || '');
      var brand = groupBrand(name);
      var bks = sortBuckets(groups[i] && groups[i].buckets);
      var minis = '';
      for (var j = 0; j < bks.length; j++) minis += buildMiniHtml(bks[j]);
      html += '<span class="quota-sum-group" data-brand="' + brand + '">' +
        '<span class="quota-sum-head">' + brandIconHtml(brand, 'quota-sum-brand', 12) +
        '<span class="quota-sum-name">' + esc(shortGroupName(name)) + '</span></span>' +
        (minis || '<span class="quota-mini-label">无分桶</span>') + '</span>';
    }
    return html;
  }

  function buildSummaryTip(tip, tokens, h, label) {
    var groups = lastRenderedGroups;
    h.title(tip, '账户剩余额度', label, tokens.muted);
    for (var i = 0; i < groups.length; i++) {
      var parts = sortBuckets(groups[i].buckets).map(function (b) {
        return resolveWindowMeta(b).pill + ' ' + formatQuotaPct(b && b.remaining_fraction);
      });
      h.row(tip, shortGroupName(groups[i].name), parts.length ? parts.join(' · ') : '无分桶');
    }
    if (groups.length) h.row(tip, '点击查看重置时间与模型明细', '');
  }

  /* ---------- 详情弹层：分组 + 进度条行 ---------- */

  function buildQuotaRowHtml(bucket, gIdx, bIdx, nowMs) {
    var esc = App.escapeHtml;
    var frac = clamp01(bucket && bucket.remaining_fraction);
    var pctNum = frac * 100;
    var pctStr = formatQuotaPct(frac);
    var tier = quotaTier(frac);
    var win = resolveWindowMeta(bucket);
    var reset = formatQuotaReset(bucket && bucket.reset_time, frac, nowMs);
    var ariaLabel = win.label + '剩余 ' + pctStr + '，' + reset.shortText;

    return (
      '<div class="quota-row is-' + tier + '" tabindex="0" data-quota-bucket-key="' + gIdx + ':' + bIdx + '">' +
        '<div class="quota-row-top">' +
          '<span class="quota-row-label"><span class="quota-win-tag">' + esc(win.pill) + '</span><span class="quota-row-title">' + esc(win.label) + '</span></span>' +
          '<span class="quota-pct is-' + tier + '">' + esc(pctStr) + '</span>' +
        '</div>' +
        '<div class="quota-track' + (isDepleted(frac) ? ' is-depleted' : '') + '" role="progressbar" aria-label="' + esc(ariaLabel) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pctNum.toFixed(2) + '">' +
          '<span class="quota-fill" style="width:' + pctNum.toFixed(2) + '%"></span>' +
        '</div>' +
        '<div class="quota-reset' + (reset.expired ? ' is-expired' : '') + '">' + CLOCK_ICON + '<span>' + esc(reset.shortText) + '</span></div>' +
      '</div>'
    );
  }

  function buildQuotaGroupHtml(group, gIdx, nowMs) {
    var esc = App.escapeHtml;
    var name = String(group && group.name ? group.name : ('分组 ' + (gIdx + 1)));
    var brand = groupBrand(name);
    var models = extractGroupModels(group);
    var pillText = models.length > 0 ? (models.length + ' 个模型') : (group && group.description ? '模型说明' : '');
    var pillHtml = pillText ? '<span class="quota-model-pill" tabindex="0" data-quota-group-idx="' + gIdx + '">' + esc(pillText) + '</span>' : '';
    var buckets = sortBuckets(group && group.buckets);
    var state = buckets.length ? summarizeGroupState(buckets) : null;
    var stateHtml = state ? '<span class="quota-group-state is-' + state.tier + '">' + esc(state.text) + '</span>' : '';
    var bodyHtml = '';
    if (buckets.length) {
      for (var bi = 0; bi < buckets.length; bi++) bodyHtml += buildQuotaRowHtml(buckets[bi], gIdx, bi, nowMs);
      bodyHtml = '<div class="quota-rows">' + bodyHtml + '</div>';
    } else {
      bodyHtml = '<div class="quota-notice">' + esc((group && group.description) ? String(group.description) : '当前分组无周期分桶限制') + '</div>';
    }
    return (
      '<div class="quota-group" data-brand="' + brand + '">' +
        '<div class="quota-group-head">' +
          '<span class="quota-group-title">' + brandIconHtml(brand, 'quota-brand', 12) + '<span class="quota-group-name">' + esc(name) + '</span>' + stateHtml + '</span>' +
          pillHtml +
        '</div>' +
        bodyHtml +
      '</div>'
    );
  }

  function buildSkeletonHtml() {
    var card = '<div class="quota-group"><div class="quota-skel-line"></div><div class="quota-skel-bar"></div><div class="quota-skel-bar"></div></div>';
    return card + card;
  }

  /* ---------- 悬浮提示 ---------- */

  function showQuotaTooltip(evt, targetEl) {
    if (!window.Charts || !window.Charts.tooltip) return;
    var gAttr = targetEl.getAttribute('data-quota-group-idx');
    if (gAttr !== null) {
      var grp = lastRenderedGroups[Number(gAttr)];
      if (!grp) return;
      var models = extractGroupModels(grp);
      window.Charts.tooltip.show(evt, targetEl, function (tip, tokens, h) {
        h.title(tip, grp.name || '模型分组', models.length ? ('共 ' + models.length + ' 个模型') : null, tokens.muted);
        if (models.length) {
          for (var i = 0; i < models.length; i++) h.row(tip, models[i], '', null);
        } else if (grp.description) {
          h.row(tip, '说明', grp.description, null);
        }
      }, function () { activeTipTarget = null; });
      return;
    }
    var bKey = targetEl.getAttribute('data-quota-bucket-key');
    if (!bKey) return;
    var pair = bKey.split(':');
    var gObj = lastRenderedGroups[Number(pair[0])];
    var bk = gObj ? sortBuckets(gObj.buckets)[Number(pair[1])] : null;
    if (!bk) return;
    var frac = clamp01(bk.remaining_fraction);
    var win = resolveWindowMeta(bk);
    var reset = formatQuotaReset(bk.reset_time, frac, Date.now());
    window.Charts.tooltip.show(evt, targetEl, function (tip, tokens, h) {
      h.title(tip, (gObj.name || '账户额度') + ' · ' + win.label, bk.description || null, tokens.muted);
      h.row(tip, '剩余额度', formatQuotaPct(frac));
      h.row(tip, '重置时间', reset.absText);
    }, function () { activeTipTarget = null; });
  }

  function resolveQuotaTipTarget(target) {
    if (!target || typeof target.closest !== 'function') return null;
    return target.closest('.quota-model-pill[data-quota-group-idx]') || target.closest('.quota-row[data-quota-bucket-key]');
  }

  function bindQuotaTooltips(groupsEl) {
    if (!groupsEl || (groupsEl.dataset && groupsEl.dataset.quotaTipBound === '1')) return;
    if (groupsEl.dataset) groupsEl.dataset.quotaTipBound = '1';
    groupsEl.addEventListener('pointerover', function (e) {
      var hit = resolveQuotaTipTarget(e.target);
      if (!hit || hit === activeTipTarget) return;
      activeTipTarget = hit;
      showQuotaTooltip(e, hit);
    });
    groupsEl.addEventListener('pointermove', function (e) {
      if (activeTipTarget && window.Charts && window.Charts.tooltip) window.Charts.tooltip.move(e.clientX, e.clientY);
    });
    groupsEl.addEventListener('pointerout', function (e) {
      if (!activeTipTarget) return;
      var next = e.relatedTarget;
      if (next && activeTipTarget.contains && activeTipTarget.contains(next)) return;
      activeTipTarget = null;
      if (window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
    });
  }

  /* ---------- 渲染入口 ---------- */

  function syncQuotaChrome(dom, state, payload, groups, open) {
    var refreshing = Boolean((state && state.quotaLoading) || (payload && (payload.refreshing || payload.status === 'loading')));
    var unavailable = Boolean(payload && (payload.available === false || payload.status === 'unavailable'));
    var failed = Boolean(payload && (payload.error || payload.status === 'error'));
    var ts = Number(payload && payload.fetched_at) || 0;
    var tsMs = ts > 1e12 ? ts : ts * 1000;
    var stamp = tsMs > 0 ? formatLocalStamp(tsMs) : '';
    var stale = Boolean(stamp && (unavailable || failed || payload.stale || Date.now() - tsMs > 60000));
    var time = stamp && isSameDate(new Date(tsMs), new Date()) ? stamp.slice(11) : stamp;
    var label = stamp ? '更新于 ' + time : (refreshing ? '获取中…' : '未获取');
    if (stamp && refreshing) label += ' · 同步中…';
    else if (stamp && (failed || unavailable)) label += unavailable ? ' · CLI 不可用' : ' · 更新失败';
    if (dom.quotaStrip) dom.quotaStrip.classList.toggle('is-open', open);
    if (dom.quotaBody) dom.quotaBody.hidden = !open;
    if (dom.quotaCollapseBtn) {
      dom.quotaCollapseBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      dom.quotaCollapseBtn.dataset.uiTip = label;
    }
    if (dom.quotaSummaryPills) {
      dom.quotaSummaryPills.hidden = false;
      dom.quotaSummaryPills.innerHTML = buildSummaryHtml(payload, groups);
    }
    if (dom.quotaUpdatedAt) {
      dom.quotaUpdatedAt.textContent = label;
      dom.quotaUpdatedAt.dataset.uiTip = stamp ? '上次成功更新 ' + stamp : '等待首次获取账户额度';
      dom.quotaUpdatedAt.classList.toggle('is-stale', stale);
    }
    if (dom.quotaStatusNote) {
      dom.quotaStatusNote.textContent = unavailable && !stamp ? '未检测到 agy CLI' : '全局 · 不受筛选影响';
      dom.quotaStatusNote.classList.toggle('is-stale', stale || unavailable || failed);
    }
  }

  function renderQuotaNotice(dom, msg, isError) {
    dom.quotaGroups.innerHTML = '<div class="quota-notice' + (isError ? ' is-error' : '') + '">' + App.escapeHtml(msg) + '</div>';
  }

  function renderQuotaStrip(payload, opts) {
    var dom = App.dom;
    var state = App.state || {};
    if (!dom || !dom.quotaStrip || !dom.quotaGroups) return;
    var data = payload !== undefined ? payload : state.quota;
    var groups = data && Array.isArray(data.groups) ? data.groups : [];
    var open = Boolean(state.quotaPopoverOpen);
    lastRenderedGroups = groups;

    bindQuotaTooltips(dom.quotaGroups);
    syncQuotaChrome(dom, state, data, groups, open);
    if (opts && opts.skipGroupsWhenClosed && !open) return;

    if (activeTipTarget && window.Charts && window.Charts.tooltip) window.Charts.tooltip.hide();
    activeTipTarget = null;

    if (!data || (data.status === 'loading' && !groups.length)) {
      dom.quotaGroups.innerHTML = buildSkeletonHtml();
      return;
    }
    if (!groups.length && (data.available === false || data.status === 'unavailable')) {
      renderQuotaNotice(dom, data.error || data.description || '未检测到本地 agy CLI，暂无法获取账户实时额度', false);
      return;
    }
    if (data.status === 'error' && !groups.length) {
      renderQuotaNotice(dom, data.error || '暂时无法获取账户额度，请点击顶部「同步数据」重试', true);
      return;
    }
    if (!groups.length) {
      renderQuotaNotice(dom, data.description || '当前账户暂无周期额度分桶信息', false);
      return;
    }
    var nowMs = Date.now();
    var html = '';
    for (var gi = 0; gi < groups.length; gi++) html += buildQuotaGroupHtml(groups[gi], gi, nowMs);
    dom.quotaGroups.innerHTML = html;
  }

  App.buildQuotaSummaryTip = buildSummaryTip;
  App.formatQuotaPct = formatQuotaPct;
  App.formatCompactQuotaPct = formatCompactPct;
  App.quotaTier = quotaTier;
  App.formatQuotaReset = formatQuotaReset;
  App.renderQuotaStrip = renderQuotaStrip;
})(typeof window !== 'undefined' ? window : globalThis);

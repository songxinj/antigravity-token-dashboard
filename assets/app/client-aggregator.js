/* Antigravity Token Dashboard - Single-Pass Client-Side Record Aggregation & PoP Engine */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var state = App.state;

  function newStat(ts) {
    return {
      requests: 0,
      input: 0,
      cache_read: 0,
      output: 0,
      total: 0,
      first_ts: ts,
      last_ts: ts,
      validOutSum: 0,
      validDurSum: 0,
      speedSamples: 0
    };
  }

  function addToStat(st, ts, inp, cache, out, tot, dur) {
    st.requests += 1;
    st.input += inp;
    st.cache_read += cache;
    st.output += out;
    st.total += tot;
    if (ts < st.first_ts) st.first_ts = ts;
    if (ts > st.last_ts) st.last_ts = ts;
    if (dur > 0) {
      st.validOutSum += out;
      st.validDurSum += dur;
      st.speedSamples += 1;
    }
  }


  function aggregateRecords() {
    var calcPercentile = App.calcPercentile;
    var getSpeedBinIndex = App.getSpeedBinIndex;
    var HOUR_AXIS_LABELS = App.HOUR_AXIS_LABELS;
    var pad2 = App.pad2;
    var sortNumeric = App.sortNumeric;
    var toLocalDateStr = App.toLocalDateStr;

    var data = state.raw;
    var records = data.records;
    var conversations = data.conversations;
    var models = data.models;
    var bounds = App.getActiveTimeBounds();
    var startTs = bounds.startTs;
    var endTsExcl = bounds.endTsExcl;
    var prevBounds = App.getPreviousTimeBounds(bounds);
    var prevStartTs = prevBounds ? prevBounds.startTs : Infinity;
    var prevEndTsExcl = prevBounds ? prevBounds.endTsExcl : -Infinity;
    var selectedModels = state.selectedModels;
    var selectedWorkspaces = state.selectedWorkspaces;
    var convRoot = state.convRoot;
    var convWs = state.convWs;
    var recTs = state.recTs;

    var totalInput = 0;
    var totalCache = 0;
    var totalOutput = 0;
    var totalTokens = 0;
    var reqCount = 0;

    // P3：单次遍历同步累计上期 KPI 与分模型 Token，彻底消除双遍扫描
    var prevTotalInput = 0;
    var prevTotalCache = 0;
    var prevTotalOutput = 0;
    var prevTotalTokens = 0;
    var prevReqCount = 0;
    var prevValidOutSum = 0;
    var prevValidDurSum = 0;
    var prevRootSet = prevBounds ? new Set() : null;
    var prevModelInput = prevBounds ? new Float64Array(models.length) : null;
    var prevModelCache = prevBounds ? new Float64Array(models.length) : null;
    var prevModelOutput = prevBounds ? new Float64Array(models.length) : null;

    var validSpeeds = [];
    var validOutSum = 0;
    var validDurSum = 0;
    var speedBins = [0, 0, 0, 0, 0, 0, 0, 0, 0];
    var modelSpeeds = new Array(models.length);
    var dailySpeedMap = new Map();

    var convAgg = new Array(conversations.length);   // 每个会话自身（不含子代理）
    var rootAgg = new Array(conversations.length);   // 根会话合并（含全部后代子代理）
    var modelTotals = new Float64Array(models.length);
    var modelReqs = new Uint32Array(models.length);
    var modelInput = new Float64Array(models.length);
    var modelCache = new Float64Array(models.length);
    var modelOutput = new Float64Array(models.length);
    var wsMap = new Map();
    var heat = Array.from({ length: 7 }, function () {
      return new Array(24).fill(0);
    });
    var heatReqs = Array.from({ length: 7 }, function () {
      return new Array(24).fill(0);
    });
    var hourly = Array.from({ length: 24 }, function () {
      return { input: 0, cache_read: 0, output: 0, total: 0, requests: 0, rootSet: new Set() };
    });
    var hourlySpeeds = Array.from({ length: 24 }, function () { return []; });
    var dailyMap = new Map();
    var minHitDay = '';
    var maxHitDay = '';
    var nowClock = new Date();
    var todayStr = toLocalDateStr(nowClock);
    state.lastRenderHourKey = todayStr + ':' + pad2(nowClock.getHours());
    var isRolling24h = Boolean(bounds.isRolling24h);
    var rollingHits = isRolling24h ? [] : null;
    var todayHits = !isRolling24h ? [] : null;

    for (var i = 0; i < records.length; i++) {
      var ts = recTs[i];
      var inCurr = ts >= startTs && ts < endTsExcl;
      var inPrev = prevBounds !== null && ts >= prevStartTs && ts < prevEndTsExcl;
      if (!inCurr && !inPrev) continue;

      var rec = records[i];
      var modelIdx = rec[2];
      if (!selectedModels.has(modelIdx)) continue;

      var convIdx = rec[1];
      var ws = convWs[convIdx];
      if (!selectedWorkspaces.has(ws)) continue;

      var inp = Number(rec[3]) || 0;
      var cache = Number(rec[4]) || 0;
      var out = Number(rec[5]) || 0;
      var tot = inp + cache + out;
      var root = convRoot[convIdx];

      if (inPrev) {
        prevTotalInput += inp;
        prevTotalCache += cache;
        prevTotalOutput += out;
        prevTotalTokens += tot;
        prevReqCount += 1;
        prevRootSet.add(root);
        prevModelInput[modelIdx] += inp;
        prevModelCache[modelIdx] += cache;
        prevModelOutput[modelIdx] += out;
        var pRawDur = Number(rec[6]);
        if (pRawDur > 0 && isFinite(pRawDur)) {
          prevValidOutSum += out;
          prevValidDurSum += pRawDur;
        }
      }
      if (!inCurr) continue;

      var rawDur = Number(rec[6]);
      var dur = (rawDur > 0 && isFinite(rawDur)) ? rawDur : 0;

      totalInput += inp;
      totalCache += cache;
      totalOutput += out;
      totalTokens += tot;
      reqCount += 1;
      modelTotals[modelIdx] += tot;
      modelReqs[modelIdx] += 1;
      modelInput[modelIdx] += inp;
      modelCache[modelIdx] += cache;
      modelOutput[modelIdx] += out;

      // 会话自身
      var cStat = convAgg[convIdx];
      if (!cStat) {
        cStat = newStat(ts);
        convAgg[convIdx] = cStat;
      }
      addToStat(cStat, ts, inp, cache, out, tot, dur);

      // 根会话合并
      var rStat = rootAgg[root];
      if (!rStat) {
        rStat = newStat(ts);
        rStat.modelStats = new Map();
        rStat.activeSubs = 0;
        rStat.subTotal = 0;
        rStat.subRequests = 0;
        rootAgg[root] = rStat;
      }
      addToStat(rStat, ts, inp, cache, out, tot, dur);
      if (convIdx !== root) {
        rStat.subTotal += tot;
        rStat.subRequests += 1;
        if (cStat.requests === 1) rStat.activeSubs += 1;
      }
      var mStat = rStat.modelStats.get(modelIdx);
      if (!mStat) {
        mStat = { requests: 0, total: 0 };
        rStat.modelStats.set(modelIdx, mStat);
      }
      mStat.requests += 1;
      mStat.total += tot;

      // 工作区（以根会话工作区为准）
      var wStat = wsMap.get(ws);
      if (!wStat) {
        var rConv = conversations[root];
        wStat = { total: 0, requests: 0, rootSet: new Set(), path: (rConv && rConv.workspace_path) ? String(rConv.workspace_path) : '' };
        wsMap.set(ws, wStat);
      } else if (!wStat.path) {
        var rConv2 = conversations[root];
        if (rConv2 && rConv2.workspace_path) wStat.path = String(rConv2.workspace_path);
      }
      wStat.total += tot;
      wStat.requests += 1;
      wStat.rootSet.add(root);

      // 速度（仅 dur > 0）
      var spd = 0;
      if (dur > 0) {
        spd = out / dur;
        validSpeeds.push(spd);
        validOutSum += out;
        validDurSum += dur;
        speedBins[getSpeedBinIndex(spd)] += 1;
        var ms = modelSpeeds[modelIdx];
        if (!ms) {
          ms = { speeds: [], outSum: 0, durSum: 0 };
          modelSpeeds[modelIdx] = ms;
        }
        ms.speeds.push(spd);
        ms.outSum += out;
        ms.durSum += dur;
      }

      // 按日 / 按小时 / 热力图（loadData 已预先过滤非法时间戳）
      var recHr = state.recHours[i];
      var recWd = state.recWeekdays[i];
      heat[recWd][recHr] += tot;
      heatReqs[recWd][recHr] += 1;
      var hStat = hourly[recHr];
      hStat.input += inp;
      hStat.cache_read += cache;
      hStat.output += out;
      hStat.total += tot;
      hStat.requests += 1;
      hStat.rootSet.add(root);
      if (dur > 0) hourlySpeeds[recHr].push(spd);

      var dayKey = state.recDayKeys[i];
      if (rollingHits) {
        rollingHits.push({ ts: ts, inp: inp, cache: cache, out: out, tot: tot, root: root, dur: dur, spd: spd });
      } else if (todayHits && dayKey === todayStr) {
        todayHits.push({ ts: ts, inp: inp, cache: cache, out: out, tot: tot, root: root, dur: dur, spd: spd });
      }
      if (!minHitDay || dayKey < minHitDay) minHitDay = dayKey;
      if (!maxHitDay || dayKey > maxHitDay) maxHitDay = dayKey;
      var dStat = dailyMap.get(dayKey);
      if (!dStat) {
        dStat = { input: 0, cache_read: 0, output: 0, total: 0, requests: 0, rootSet: new Set() };
        dailyMap.set(dayKey, dStat);
      }
      dStat.input += inp;
      dStat.cache_read += cache;
      dStat.output += out;
      dStat.total += tot;
      dStat.requests += 1;
      dStat.rootSet.add(root);
      if (dur > 0) {
        var ds = dailySpeedMap.get(dayKey);
        if (!ds) {
          ds = [];
          dailySpeedMap.set(dayKey, ds);
        }
        ds.push(spd);
      }
    }

    var dailyKeys = App.buildDailyTimeline(dailyMap, minHitDay, maxHitDay);
    var sortedValidSpeeds = sortNumeric(validSpeeds);

    // 主表行：每个根会话一行（含子代理合并）；孤立子代理自成一行
    var rows = [];
    var includedSubs = 0;
    for (var c = 0; c < rootAgg.length; c++) {
      var rs = rootAgg[c];
      if (!rs) continue;
      var cv = conversations[c] || {};
      var bestModelIdx = -1;
      var bestModelTotal = -1;
      var bestModelReq = -1;
      rs.modelStats.forEach(function (st, mIdx) {
        if (st.total > bestModelTotal || (st.total === bestModelTotal && st.requests > bestModelReq)) {
          bestModelTotal = st.total;
          bestModelReq = st.requests;
          bestModelIdx = mIdx;
        }
      });
      var desc = state.rootDescendants[c];
      var userMsgs = Number(cv.user_msgs) || 0;
      if (desc) {
        for (var di = 0; di < desc.length; di++) {
          var sc = conversations[desc[di]];
          userMsgs += sc ? (Number(sc.user_msgs) || 0) : 0;
        }
      }
      includedSubs += rs.activeSubs;
      var mainModel = bestModelIdx >= 0 && models[bestModelIdx] ? String(models[bestModelIdx]) : 'unknown';

      rows.push({
        convIdx: c,
        id: cv.id ? String(cv.id) : '',
        title: cv.title ? String(cv.title) : '(未命名会话)',
        workspace: convWs[c],
        workspace_path: cv.workspace_path || '',
        parent: cv.parent ? String(cv.parent) : '',
        agent: cv.agent ? String(cv.agent) : '',
        isOrphanSub: state.convOrphanSub[c] === 1,
        subCount: rs.activeSubs,
        subTotalAll: desc ? desc.length : 0,
        subTokens: rs.subTotal,
        user_msgs: userMsgs,
        mainModel: mainModel,
        mainModelIdx: bestModelIdx,
        requests: rs.requests,
        input: rs.input,
        cache_read: rs.cache_read,
        output: rs.output,
        total: rs.total,
        avgSpeed: rs.validDurSum > 0 ? rs.validOutSum / rs.validDurSum : null,
        speedSamples: rs.speedSamples,
        first_ts: rs.first_ts,
        last_ts: rs.last_ts,
        searchText: (state.rootSearchText[c] || '') + '\n' + mainModel.toLowerCase()
      });
    }

    var activeDays = dailyMap.size;
    var activeHours = 0;
    for (var ah = 0; ah < 24; ah++) {
      if (hourly[ah].requests > 0) activeHours += 1;
    }
    var explicitSingleDay = !isRolling24h && state.preset !== 'all' && state.startDate && state.startDate === state.endDate;
    var isSingleDay = !isRolling24h && Boolean(explicitSingleDay || (dailyKeys.length === 1 && minHitDay === maxHitDay));
    var singleDayDate = explicitSingleDay ? state.startDate : (dailyKeys.length === 1 ? dailyKeys[0] : '');

    var intraday = null;
    if (isRolling24h) {
      intraday = App.buildRolling24hTimeline(rollingHits, bounds.rollingEndSec);
    } else if (isSingleDay && singleDayDate === todayStr) {
      intraday = App.buildTodayTimeline(todayHits, todayStr, reqCount);
    } else if (isSingleDay) {
      intraday = {
        mode: 'pastDay',
        bucketMin: 60,
        labels: HOUR_AXIS_LABELS,
        tooltipLabels: HOUR_AXIS_LABELS,
        slots: hourly,
        speeds: hourlySpeeds,
        activeSlots: activeHours,
        rangeStr: singleDayDate
      };
    }

    var prevSummary = null;
    if (prevBounds) {
      var prevNonOut = prevTotalInput + prevTotalCache;
      prevSummary = {
        label: prevBounds.label,
        rangeText: prevBounds.rangeText,
        totalInput: prevTotalInput,
        totalCache: prevTotalCache,
        totalOutput: prevTotalOutput,
        totalTokens: prevTotalTokens,
        reqCount: prevReqCount,
        mainConvs: prevRootSet.size,
        cacheRate: prevNonOut > 0 ? prevTotalCache / prevNonOut : 0,
        avgPerReq: prevReqCount > 0 ? prevTotalTokens / prevReqCount : 0,
        speedWeighted: prevValidDurSum > 0 ? prevValidOutSum / prevValidDurSum : null,
        modelInput: prevModelInput,
        modelCache: prevModelCache,
        modelOutput: prevModelOutput
      };
    }

    var hmScope = state.heatmapScope || 'all';
    var hmData = aggregateClientHeatmap(hmScope, {
      preset: state.preset,
      matrix: heat,
      reqMatrix: heatReqs,
      activeDays: activeDays,
      minDay: minHitDay,
      maxDay: maxHitDay,
      isSingleDay: isSingleDay,
      singleDayDate: singleDayDate
    });

    return {
      totalInput: totalInput,
      totalCache: totalCache,
      totalOutput: totalOutput,
      totalTokens: totalTokens,
      reqCount: reqCount,
      rootConvCount: rows.length,
      includedSubCount: includedSubs,
      activeDays: activeDays,
      activeHours: activeHours,
      isRolling24h: isRolling24h,
      isSingleDay: isSingleDay,
      singleDayDate: singleDayDate,
      intraday: intraday,
      hourly: hourly,
      hourlySpeeds: hourlySpeeds,
      cacheRate: (totalInput + totalCache) > 0 ? totalCache / (totalInput + totalCache) : 0,
      avgPerReq: reqCount > 0 ? totalTokens / reqCount : 0,
      modelTotals: modelTotals,
      modelReqs: modelReqs,
      modelInput: modelInput,
      modelCache: modelCache,
      modelOutput: modelOutput,
      prev: prevSummary,
      wsMap: wsMap,
      heat: hmData.matrix,
      heatmap: hmData,
      dailyMap: dailyMap,
      dailyKeys: dailyKeys,
      minHitDay: minHitDay,
      maxHitDay: maxHitDay,
      convAgg: convAgg,
      rootAgg: rootAgg,
      rows: rows,
      speedSampleCount: validSpeeds.length,
      speedValidOutSum: validOutSum,
      speedValidDurSum: validDurSum,
      speedWeighted: validDurSum > 0 ? validOutSum / validDurSum : null,
      speedP50: calcPercentile(sortedValidSpeeds, 0.5),
      speedP90: calcPercentile(sortedValidSpeeds, 0.9),
      speedAvgDur: validSpeeds.length > 0 ? validDurSum / validSpeeds.length : null,
      speedCoverage: reqCount > 0 ? (validSpeeds.length / reqCount) * 100 : 0,
      speedBins: speedBins,
      modelSpeeds: modelSpeeds,
      dailySpeedMap: dailySpeedMap,
      tools: typeof App.aggregateClientTools === 'function'
        ? App.aggregateClientTools(bounds, selectedModels, selectedWorkspaces)
        : null,
      derived: {}
    };
  }


  function aggregateClientHeatmap(scope, reuse) {
    var effScope = (scope === 'follow' || scope === '7d' || scope === '30d' || scope === 'all') ? scope : 'all';
    if (reuse && (effScope === 'follow' || effScope === reuse.preset)) {
      var isSingle = effScope === 'follow' && Boolean(reuse.isSingleDay);
      return {
        scope: effScope,
        matrix: reuse.matrix,
        reqMatrix: reuse.reqMatrix,
        activeDays: reuse.activeDays || 0,
        minDay: reuse.minDay || '',
        maxDay: reuse.maxDay || '',
        isSingleDay: isSingle,
        singleDayDate: isSingle ? (reuse.singleDayDate || '') : ''
      };
    }

    var matrix = Array.from({ length: 7 }, function () { return new Array(24).fill(0); });
    var reqMatrix = Array.from({ length: 7 }, function () { return new Array(24).fill(0); });
    var data = state.raw;
    if (!data || !Array.isArray(data.records)) {
      return { scope: effScope, matrix: matrix, reqMatrix: reqMatrix, activeDays: 0, minDay: '', maxDay: '', isSingleDay: false, singleDayDate: '' };
    }

    var startTs = -Infinity;
    var endTsExcl = Infinity;
    var isSingleDay = false;
    var singleDayDate = '';
    var isRolling24h = false;
    if (effScope === 'follow') {
      var b = App.getActiveTimeBounds();
      startTs = b.startTs;
      endTsExcl = b.endTsExcl;
      isRolling24h = Boolean(b.isRolling24h);
      var expSingle = !isRolling24h && state.preset !== 'all' && state.startDate && state.startDate === state.endDate;
      if (expSingle) {
        isSingleDay = true;
        singleDayDate = state.startDate;
      }
    } else if (effScope === '7d' || effScope === '30d') {
      var rng = App.computePresetRange(effScope);
      var sEpoch = rng.startDate ? App.parseLocalDayStartEpoch(rng.startDate) : NaN;
      var eEpoch = rng.endDate ? App.parseLocalNextDayStartEpoch(rng.endDate) : NaN;
      if (isFinite(sEpoch)) startTs = sEpoch;
      if (isFinite(eEpoch)) endTsExcl = eEpoch;
    }

    var records = data.records;
    var recTs = state.recTs;
    var recWeekdays = state.recWeekdays;
    var recHours = state.recHours;
    var recDayKeys = state.recDayKeys;
    var convWs = state.convWs;
    var selectedModels = state.selectedModels;
    var selectedWorkspaces = state.selectedWorkspaces;
    var seenDays = new Set();
    var minDay = '';
    var maxDay = '';

    for (var i = 0; i < records.length; i++) {
      var ts = recTs[i];
      if (ts < startTs || ts >= endTsExcl) continue;
      var rec = records[i];
      if (!selectedModels.has(rec[2])) continue;
      if (!selectedWorkspaces.has(convWs[rec[1]])) continue;
      var tot = (Number(rec[3]) || 0) + (Number(rec[4]) || 0) + (Number(rec[5]) || 0);
      var wd = recWeekdays[i];
      var hr = recHours[i];
      matrix[wd][hr] += tot;
      reqMatrix[wd][hr] += 1;
      var dk = recDayKeys[i];
      seenDays.add(dk);
      if (!minDay || dk < minDay) minDay = dk;
      if (!maxDay || dk > maxDay) maxDay = dk;
    }

    if (effScope === 'follow' && !isSingleDay && !isRolling24h && seenDays.size === 1 && minDay === maxDay) {
      isSingleDay = true;
      singleDayDate = minDay;
    }

    return {
      scope: effScope,
      matrix: matrix,
      reqMatrix: reqMatrix,
      activeDays: seenDays.size,
      minDay: minDay,
      maxDay: maxDay,
      isSingleDay: isSingleDay,
      singleDayDate: isSingleDay ? singleDayDate : ''
    };
  }

  App.newStat = newStat;
  App.addToStat = addToStat;
  App.aggregateRecords = aggregateRecords;
  App.aggregateClientHeatmap = aggregateClientHeatmap;
})(typeof window !== 'undefined' ? window : globalThis);

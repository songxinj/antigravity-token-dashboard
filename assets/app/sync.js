/* Antigravity Token Dashboard - Live Sync Execution, JSON Import & Dual-Mode Bootstrap */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function handleSyncFailure(err, silent) {
    if (App.isAbortError && App.isAbortError(err)) {
      return;
    }
    if (silent) {
      if (err && err.status === 409) {
        return;
      }
      if (err && (err.isUnsupported || err.isNetwork)) {
        state.syncAvailable = false;
        App.pauseAutoSyncOnOffline('本地同步服务已断开，已暂停自动同步');
        return;
      }
      App.pauseAutoSyncOnOffline((err && err.message) ? ('自动同步失败，已暂停：' + err.message) : '自动同步失败，已暂停');
      return;
    }
    if (err && err.isUnsupported) {
      state.syncAvailable = false;
      App.pauseAutoSyncOnOffline('');
      App.openSyncGuideModal();
      return;
    }
    if (err && err.isNetwork) {
      // 服务可能已停止：重置可用状态并重新探测，不可达时引导用户启动服务
      state.syncAvailable = false;
      App.probeSyncHealth().then(function (ok) {
        if (ok) {
          App.showToast('同步失败：与本地服务的连接中断，请重试', true);
          if (state.autoSyncSec > 0) App.scheduleNextAutoSync();
        } else {
          App.pauseAutoSyncOnOffline('');
          App.showToast('本地同步服务已断开', true);
          App.openSyncGuideModal();
        }
      });
      return;
    }
    App.showToast((err && err.message) ? ('同步失败：' + err.message) : '同步失败', true);
  }

  function performSync(modeOrOpts) {
    var silent = false;
    var syncMode = 'incremental';
    if (modeOrOpts && typeof modeOrOpts === 'object') {
      syncMode = (modeOrOpts.full === true || modeOrOpts.mode === 'full') ? 'full' : 'incremental';
      silent = Boolean(modeOrOpts.silent);
    } else if (modeOrOpts === 'full') {
      syncMode = 'full';
    }

    if (!silent) App.closeAllPopovers(null);
    if (state.isSyncing) return;

    if (!App.isHttpPage()) {
      if (silent) {
        App.pauseAutoSyncOnOffline('');
      } else {
        App.openSyncGuideModal();
      }
      return;
    }

    var ensureHealth = state.syncAvailable ? Promise.resolve(true) : App.probeSyncHealth();
    ensureHealth.then(function (available) {
      if (!available) {
        if (silent) {
          App.pauseAutoSyncOnOffline('本地同步服务已断开，已暂停自动同步');
        } else {
          App.openSyncGuideModal();
        }
        return;
      }
      if (state.isSyncing) return;

      App.stopAutoSyncTimer();
      var prevCount = (state.dataMode === 'server' && state.serverMeta)
        ? (Number(state.serverMeta.total_records) || 0)
        : (state.raw ? state.raw.records.length : 0);
      var startImportSeq = state.offlineImportSeq || 0;
      var startMs = Date.now();
      App.setSyncingUI(true, syncMode, silent);

      var syncUrl = syncMode === 'full'
        ? '/api/sync?full=1'
        : (silent ? '/api/sync?offline=0' : '/api/sync');
      App.fetchWithTimeout(syncUrl, {
        method: 'POST',
        cache: 'no-store'
      }, App.SYNC_TIMEOUT_MS[syncMode])
        .then(function (res) {
          if (res.status === 404 || res.status === 405 || res.status === 501) {
            var errUnsup = new Error('UNSUPPORTED_STATIC_SERVER');
            errUnsup.isUnsupported = true;
            throw errUnsup;
          }
          return res.json().catch(function () {
            return {};
          }).then(function (body) {
            if (res.status === 409) {
              var errBusy = new Error(body.error || '已有同步任务正在进行，请稍后重试');
              errBusy.status = 409;
              throw errBusy;
            }
            if (!res.ok || !body.ok) {
              throw new Error(body.error || ('HTTP ' + res.status));
            }
            return body;
          });
        })
        .then(function (syncMeta) {
          // 若自动同步在途期间用户导入了本地 JSON，丢弃本次后台同步结果，不静默覆盖离线文件
          if (silent && (state.offlineImportSeq || 0) !== startImportSeq) {
            return;
          }

          var syncElapsedMs = App.extractLastSyncMs ? App.extractLastSyncMs(syncMeta) : null;
          if (syncElapsedMs === null) {
            syncElapsedMs = Math.max(0, Date.now() - startMs);
          }
          state.lastSyncMs = syncElapsedMs;

          // 即使服务端返回 unchanged: true，若 data_version 与本地不一致（外部/跨页签已重建库），也必须强制重载 /api/meta
          var versionDrifted = Boolean(
            state.dataMode === 'server' &&
            syncMeta &&
            syncMeta.data_version &&
            state.dataVersion &&
            String(syncMeta.data_version) !== String(state.dataVersion)
          );

          // P2-FE：增量同步返回 unchanged: true 且数据版本一致时跳过拉取与全量 DOM 重建，但立即刷新顶栏同步耗时
          if (
            syncMode !== 'full' &&
            syncMeta &&
            syncMeta.unchanged === true &&
            !versionDrifted &&
            state.raw &&
            (state.dataMode === 'server' || !state.sourceName)
          ) {
            state.lastSyncDoneAt = Date.now();
            var nowDt = new Date();
            var nextRange = null;
            if (state.preset === '24h') {
              var rollingRange = App.computePresetRange('24h', nowDt);
              if (rollingRange.rollingEndSec !== state.rolling24hEndSec) nextRange = rollingRange;
            } else if (state.preset === 'today' && state.lastRenderHourKey) {
              var nowHourKey = App.toLocalDateStr(nowDt) + ':' + App.pad2(nowDt.getHours());
              if (nowHourKey !== state.lastRenderHourKey) nextRange = App.computePresetRange('today', nowDt);
            } else if (
              state.preset === 'yesterday' ||
              state.preset === '3d' ||
              state.preset === '7d' ||
              state.preset === '30d' ||
              state.preset === '90d'
            ) {
              var relRange = App.computePresetRange(state.preset, nowDt);
              if (relRange.startDate !== state.startDate || relRange.endDate !== state.endDate) {
                nextRange = relRange;
              }
            }
            if (nextRange) {
              state.startDate = nextRange.startDate;
              state.endDate = nextRange.endDate;
              state.rolling24hEndSec = nextRange.rollingEndSec || 0;
              App.syncDateControlsUI();
              App.recomputeAndRenderAll();
            }
            if (typeof App.updateHeaderMeta === 'function') {
              App.updateHeaderMeta();
            }
            if (dom.generatedAtBadge) {
              var rootPart = state.raw.root ? ('数据来源根目录: ' + state.raw.root + ' · ') : '';
              dom.generatedAtBadge.title = rootPart + '上次同步检查：' + App.formatEpochLocal(Math.floor(Date.now() / 1000), true) + '（无变化）';
            }
            if (!silent) {
              App.showToast('已是最新数据（无变化）');
            }
            return;
          }

          function emitSyncDoneToast(totalCount) {
            if (silent) return;
            var delta = totalCount - prevCount;
            var modeLabel = (syncMeta.mode || syncMode) === 'full' ? '全量重建' : '增量同步';
            var msg = modeLabel + '完成：' +
              (delta >= 0 ? '新增 ' + App.fmtFull(delta) : '减少 ' + App.fmtFull(-delta)) + ' 条记录（共 ' + App.fmtFull(totalCount) + ' 条）' +
              ' · 耗时 ' + (syncElapsedMs / 1000).toFixed(1) + ' s';
            if (typeof syncMeta.cache_hits === 'number' || typeof syncMeta.cache_misses === 'number') {
              msg += ' · 缓存命中 ' + App.fmtFull(syncMeta.cache_hits || 0) + ' / 重新解析 ' + App.fmtFull(syncMeta.cache_misses || 0);
            }
            App.showToast(msg);
          }

          // 延迟到应用新数据前一刻再采集筛选/抽屉实时快照，避免覆盖同步期间的筛选修改或复活已关闭抽屉
          function captureLiveSnapshot() {
            return state.raw && typeof App.captureFilterSnapshot === 'function'
              ? App.captureFilterSnapshot()
              : null;
          }

          function fallbackLoadFullApiData() {
            return App.fetchWithTimeout('/api/data', { method: 'GET', cache: 'no-store' }, App.DATA_TIMEOUT_MS)
              .then(function (dataRes) {
                if (!dataRes.ok) throw new Error('拉取最新数据失败 (HTTP ' + dataRes.status + ')');
                return dataRes.json();
              })
              .then(function (newData) {
                if (silent && (state.offlineImportSeq || 0) !== startImportSeq) return;
                var vErr = App.validateTokenData(newData);
                if (vErr) throw new Error('返回的数据结构无效：' + vErr);
                window.AGY_TOKEN_DATA = newData;
                var liveSnap = captureLiveSnapshot();
                App.loadData(newData, '', liveSnap);
                state.lastSyncDoneAt = Date.now();
                emitSyncDoneToast(newData.records.length);
              });
          }

          if (App.ApiClient && typeof App.loadServerMeta === 'function') {
            return App.ApiClient.fetchMeta(App.DATA_TIMEOUT_MS).then(function (meta) {
              if (silent && (state.offlineImportSeq || 0) !== startImportSeq) return;
              if (meta && meta.ok === true) {
                var liveSnap = captureLiveSnapshot();
                if (App.loadServerMeta(meta, liveSnap)) {
                  state.lastSyncDoneAt = Date.now();
                  emitSyncDoneToast(Number(meta.total_records) || 0);
                  return;
                }
              }
              return fallbackLoadFullApiData();
            }, function (metaErr) {
              if (metaErr && (metaErr.status === 404 || metaErr.status === 405 || metaErr.status === 501 || metaErr.status === 503)) {
                return fallbackLoadFullApiData();
              }
              throw metaErr;
            });
          }
          return fallbackLoadFullApiData();
        })
        .catch(function (err) {
          handleSyncFailure(err, silent);
        })
        .then(function () {
          App.setSyncingUI(false);
          if (state.autoSyncSec > 0 && state.syncAvailable) {
            App.scheduleNextAutoSync();
          }
        });
    });
  }

  function handleJsonFile(file) {
    if (!file) return;
    var reader = new FileReader();
    reader.onload = function (ev) {
      var parsed;
      try {
        var text = String(ev.target.result || '').replace(/^\uFEFF/, '');
        parsed = JSON.parse(text);
      } catch (err) {
        App.showToast('JSON 解析失败：' + (err && err.message ? err.message : '格式错误'), true);
        return;
      }
      var vErr = App.validateTokenData(parsed);
      if (vErr) {
        App.showToast('JSON 结构无效：' + vErr, true);
        return;
      }
      // 手动导入本地离线 JSON 时暂停自动同步，防止定时器静默覆盖用户导入的离线数据
      var wasAutoSyncOn = state.autoSyncSec > 0;
      App.stopAutoSyncTimer();
      if (wasAutoSyncOn) {
        state.autoSyncSec = 0;
        App.syncAutoSyncUI();
      }
      state.offlineImportSeq = (state.offlineImportSeq || 0) + 1;

      if (typeof App.closeDrawer === 'function') App.closeDrawer();
      if (App.loadData(parsed, file.name)) {
        App.showToast(
          '成功导入 ' + App.fmtFull(state.raw ? state.raw.records.length : parsed.records.length) + ' 条记录' +
          (wasAutoSyncOn ? '（已暂停自动同步）' : '')
        );
      }
    };
    reader.onerror = function () {
      App.showToast('读取文件失败', true);
    };
    reader.readAsText(file, 'utf-8');
  }

  function bindSyncControls() {
    if (!dom.syncDataBtn) return;
    dom.syncDataBtn.addEventListener('click', function () {
      performSync('incremental');
    });
    if (dom.syncSplitWrap) {
      dom.syncSplitWrap.addEventListener('click', function (e) {
        e.stopPropagation();
      });
    }
    if (dom.syncMenuBtn && dom.syncMenu) {
      dom.syncMenuBtn.addEventListener('click', function () {
        if (state.isSyncing) return;
        if (state.activePopover === 'syncMenu') {
          App.closeAllPopovers(null);
        } else {
          App.openPopover('syncMenu');
          var first = dom.syncMenu.querySelector('.sync-menu-item');
          if (first) first.focus();
        }
      });
      dom.syncMenu.addEventListener('click', function (e) {
        var item = e.target.closest('[data-sync-mode]');
        if (!item) return;
        var mode = item.getAttribute('data-sync-mode');
        App.closeAllPopovers(null);
        dom.syncDataBtn.focus();
        performSync(mode);
      });
      dom.syncMenu.addEventListener('keydown', function (e) {
        if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
        e.preventDefault();
        var items = Array.prototype.slice.call(dom.syncMenu.querySelectorAll('.sync-menu-item'));
        var idx = items.indexOf(document.activeElement);
        var next = e.key === 'ArrowDown' ? idx + 1 : idx - 1;
        next = (next + items.length) % items.length;
        if (items[next]) items[next].focus();
      });
    }

    if (dom.autoSyncWrap && dom.autoSyncBtn && dom.autoSyncMenu) {
      for (var ai = 0; ai < dom.autoSyncItems.length; ai++) {
        var chk = dom.autoSyncItems[ai].querySelector('.auto-sync-check');
        if (chk) chk.innerHTML = App.CHECK_SVG;
      }
      dom.autoSyncWrap.addEventListener('click', function (e) {
        e.stopPropagation();
      });
      dom.autoSyncBtn.addEventListener('click', function () {
        if (state.activePopover === 'autoSync') {
          App.closeAllPopovers(null);
        } else {
          App.openPopover('autoSync');
          var cur = dom.autoSyncMenu.querySelector('.auto-sync-item.is-selected') || dom.autoSyncMenu.querySelector('.auto-sync-item');
          if (cur) cur.focus();
        }
      });
      dom.autoSyncMenu.addEventListener('click', function (e) {
        var item = e.target.closest('.auto-sync-item[data-auto-sec]');
        if (!item) return;
        var sec = parseInt(item.getAttribute('data-auto-sec'), 10);
        App.closeAllPopovers(null);
        dom.autoSyncBtn.focus();
        App.applyAutoSyncChoice(isNaN(sec) ? 0 : sec);
      });
      dom.autoSyncMenu.addEventListener('keydown', function (e) {
        if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
        e.preventDefault();
        var items = dom.autoSyncItems;
        var idx = items.indexOf(document.activeElement);
        var next = e.key === 'ArrowDown' ? idx + 1 : idx - 1;
        next = (next + items.length) % items.length;
        if (items[next]) items[next].focus();
      });
    }

    document.addEventListener('visibilitychange', App.handleAutoSyncVisibilityChange);
  }

  function bindDropZone() {
    if (!dom.emptyDropZone) return;
    ['dragenter', 'dragover'].forEach(function (evtName) {
      dom.emptyDropZone.addEventListener(evtName, function (e) {
        e.preventDefault();
        e.stopPropagation();
        dom.emptyDropZone.classList.add('drag-over');
      });
    });
    dom.emptyDropZone.addEventListener('dragleave', function (e) {
      e.preventDefault();
      e.stopPropagation();
      // 在子元素之间移动时也会触发 dragleave：仅当真正离开拖放区时才移除高亮，避免闪烁
      if (e.relatedTarget && dom.emptyDropZone.contains(e.relatedTarget)) return;
      dom.emptyDropZone.classList.remove('drag-over');
    });
    dom.emptyDropZone.addEventListener('drop', function (e) {
      e.preventDefault();
      e.stopPropagation();
      dom.emptyDropZone.classList.remove('drag-over');
      var files = e.dataTransfer && e.dataTransfer.files;
      if (files && files[0]) handleJsonFile(files[0]);
    });
  }

  function loadOfflineDataScript() {
    return new Promise(function (resolve) {
      if (App.isValidTokenData(window.AGY_TOKEN_DATA)) {
        resolve(window.AGY_TOKEN_DATA);
        return;
      }
      var existing = document.querySelector('script[data-agy-offline-data="1"]');
      if (existing && existing.parentNode) existing.parentNode.removeChild(existing);
      var script = document.createElement('script');
      script.src = 'data/data.js';
      script.async = true;
      script.setAttribute('data-agy-offline-data', '1');
      script.onload = function () {
        resolve(window.AGY_TOKEN_DATA || null);
      };
      script.onerror = function () {
        resolve(null);
      };
      var host = document.body || document.head || document.documentElement;
      if (host && typeof host.appendChild === 'function') {
        host.appendChild(script);
      } else {
        resolve(null);
      }
    });
  }

  function tryFetchInitialDataFromApi() {
    if (!App.isHttpPage()) {
      App.showEmptyState();
      return;
    }
    if (dom.generatedAtBadge) dom.generatedAtBadge.textContent = '正在加载数据…';
    App.fetchWithTimeout('/api/data', { method: 'GET', cache: 'no-store' }, App.DATA_TIMEOUT_MS)
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (data) {
        if (state.raw) return;
        if (App.isValidTokenData(data)) {
          window.AGY_TOKEN_DATA = data;
          App.loadData(data, '');
        } else {
          App.showEmptyState();
        }
      })
      .catch(function () {
        if (state.raw) return;
        loadOfflineDataScript().then(function (offlineData) {
          if (state.raw) return;
          if (App.isValidTokenData(offlineData)) {
            App.loadData(offlineData, '');
          } else {
            App.showEmptyState();
          }
        });
      });
  }

  function tryBootstrapInitialData() {
    // http(s):// 优先走 SQLite /api/meta（零全量 data.js/data.json 下载）；不可用时回退 /api/data -> data/data.js
    if (App.isHttpPage() && App.ApiClient && typeof App.loadServerMeta === 'function') {
      if (dom.generatedAtBadge) dom.generatedAtBadge.textContent = '正在加载数据…';
      App.ApiClient.fetchMeta(15000).then(function (meta) {
        if (state.raw) return;
        if (meta && meta.ok === true && App.loadServerMeta(meta)) {
          return;
        }
        tryFetchInitialDataFromApi();
      }, function () {
        if (state.raw) return;
        tryFetchInitialDataFromApi();
      });
      return;
    }

    // file:// 离线模式按需动态注入 data/data.js，保持 100% 双击打开兼容
    loadOfflineDataScript().then(function (offlineData) {
      if (state.raw) return;
      if (App.isValidTokenData(offlineData)) {
        App.loadData(offlineData, '');
      } else {
        if (offlineData) {
          App.showToast('data/data.js 结构无效：' + App.validateTokenData(offlineData), true);
        }
        App.showEmptyState();
      }
    });
  }

  App.handleSyncFailure = handleSyncFailure;
  App.performSync = performSync;
  App.handleJsonFile = handleJsonFile;
  App.bindSyncControls = bindSyncControls;
  App.bindDropZone = bindDropZone;
  App.loadOfflineDataScript = loadOfflineDataScript;
  App.tryFetchInitialDataFromApi = tryFetchInitialDataFromApi;
  App.tryBootstrapInitialData = tryBootstrapInitialData;
})(typeof window !== 'undefined' ? window : globalThis);

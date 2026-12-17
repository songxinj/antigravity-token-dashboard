/* Antigravity Token Dashboard - Date Presets, Manual Date Input & Calendar Popover */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;

  function setDateInvalid(side, invalid) {
    var field = side === 'start' ? dom.startDateField : dom.endDateField;
    var err = side === 'start' ? dom.startDateError : dom.endDateError;
    if (field) field.classList.toggle('is-invalid', !!invalid);
    if (err) err.hidden = !invalid;
    var input = side === 'start' ? dom.startDate : dom.endDate;
    if (input) input.setAttribute('aria-invalid', invalid ? 'true' : 'false');
  }

  function syncDateControlsUI() {
    for (var i = 0; i < dom.presetButtons.length; i++) {
      var btn = dom.presetButtons[i];
      var on = btn.getAttribute('data-preset') === state.preset;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    if (dom.startDate) dom.startDate.value = state.startDate || '';
    if (dom.endDate) dom.endDate.value = state.endDate || '';
  }

  function initCalendarViewForSide(side) {
    var targetStr = side === 'start' ? state.startDate : state.endDate;
    var refStr = targetStr || (side === 'start' ? state.endDate : state.startDate) || state.globalMaxDate || App.toLocalDateStr(new Date());
    var parsed = App.parseUserDateInput(refStr);
    var dt = parsed.valid && !parsed.empty ? App.parseDayStr(parsed.value) : null;
    var now = new Date();
    var y = dt ? dt.y : now.getFullYear();
    var m = dt ? dt.m - 1 : now.getMonth();

    state.cal.viewYear = y;
    state.cal.viewMonth = m;
    state.cal.mode = 'days';
    state.cal.ymDecadeStart = Math.floor(y / 12) * 12;
    state.cal.kbdDate = targetStr || App.toLocalDateStr(now);
  }

  function makeCalButton(cls, text, attrs) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = cls;
    b.textContent = text;
    if (attrs) {
      for (var k in attrs) {
        if (Object.prototype.hasOwnProperty.call(attrs, k)) b.setAttribute(k, attrs[k]);
      }
    }
    return b;
  }

  function renderCalendar(side) {
    var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
    if (!pop) return;

    var toLocalDateStr = App.toLocalDateStr;
    var noonDate = App.noonDate;
    var calWeekdays = App.CAL_WEEKDAYS || ['一', '二', '三', '四', '五', '六', '日'];

    var vy = state.cal.viewYear;
    var vm = state.cal.viewMonth;
    var todayStr = toLocalDateStr(new Date());
    var rStart = state.startDate;
    var rEnd = state.endDate;
    var minData = state.globalMinDate;
    var maxData = state.globalMaxDate;
    var isDays = state.cal.mode === 'days';

    pop.innerHTML = '';

    var head = document.createElement('div');
    head.className = 'cal-head';
    head.appendChild(makeCalButton('cal-nav-btn', '‹', { 'data-cal-act': 'prev', 'aria-label': isDays ? '上一月' : '上一组年份' }));
    var titleBtn = makeCalButton(
      'cal-title-btn',
      isDays ? (vy + '年 ' + (vm + 1) + '月') : (state.cal.ymDecadeStart + ' - ' + (state.cal.ymDecadeStart + 11) + '（返回日历）'),
      { 'data-cal-act': 'toggle-ym' }
    );
    if (isDays) titleBtn.title = '点击快速选择年份与月份';
    head.appendChild(titleBtn);
    head.appendChild(makeCalButton('cal-nav-btn', '›', { 'data-cal-act': 'next', 'aria-label': isDays ? '下一月' : '下一组年份' }));
    pop.appendChild(head);

    if (!isDays) {
      var panel = document.createElement('div');
      panel.className = 'cal-ym-panel';
      var yearGrid = document.createElement('div');
      yearGrid.className = 'cal-year-grid';
      for (var yi = 0; yi < 12; yi++) {
        var yr = state.cal.ymDecadeStart + yi;
        yearGrid.appendChild(makeCalButton('cal-ym-btn' + (yr === vy ? ' active' : ''), String(yr), { 'data-cal-year': String(yr) }));
      }
      var monthGrid = document.createElement('div');
      monthGrid.className = 'cal-month-grid';
      for (var mi = 0; mi < 12; mi++) {
        monthGrid.appendChild(makeCalButton('cal-ym-btn' + (mi === vm ? ' active' : ''), (mi + 1) + '月', { 'data-cal-month': String(mi) }));
      }
      panel.appendChild(yearGrid);
      panel.appendChild(monthGrid);
      pop.appendChild(panel);
    } else {
      var wkRow = document.createElement('div');
      wkRow.className = 'cal-weekdays';
      for (var w = 0; w < 7; w++) {
        var wCell = document.createElement('div');
        wCell.className = 'cal-weekday';
        wCell.textContent = calWeekdays[w];
        wkRow.appendChild(wCell);
      }
      pop.appendChild(wkRow);

      var grid = document.createElement('div');
      grid.className = 'cal-grid';
      var firstOfMonth = noonDate(vy, vm, 1);
      var offset = (firstOfMonth.getDay() + 6) % 7;
      var cellDate = noonDate(vy, vm, 1 - offset);

      for (var cellIdx = 0; cellIdx < 42; cellIdx++) {
        var dStr = toLocalDateStr(cellDate);
        var inThisMonth = cellDate.getMonth() === vm && cellDate.getFullYear() === vy;
        var isToday = dStr === todayStr;
        var isStart = rStart && dStr === rStart;
        var isEnd = rEnd && dStr === rEnd;
        var isInRange = rStart && rEnd && dStr > rStart && dStr < rEnd;
        var isOutData = (minData && dStr < minData) || (maxData && dStr > maxData);

        var cls = ['cal-day'];
        if (!inThisMonth) cls.push('is-other-month');
        if (isToday) cls.push('is-today');
        if (isOutData) cls.push('is-out-of-data');
        if (isInRange) cls.push('is-in-range');
        if (isStart) cls.push('is-range-start');
        if (isEnd) cls.push('is-range-end');
        if (isStart || isEnd) cls.push('is-selected');
        if (state.cal.kbdDate === dStr) cls.push('is-kbd-focus');

        var dBtn = makeCalButton(cls.join(' '), String(cellDate.getDate()), { 'data-cal-date': dStr });
        dBtn.title = dStr + (isToday ? '（今天）' : '') + (isOutData ? '（超出当前数据日期范围，仍可选）' : '');
        if (isStart || isEnd) dBtn.setAttribute('aria-pressed', 'true');
        grid.appendChild(dBtn);
        cellDate.setDate(cellDate.getDate() + 1);
      }
      pop.appendChild(grid);
    }

    var foot = document.createElement('div');
    foot.className = 'cal-foot';
    foot.appendChild(makeCalButton('link-btn', '今天', { 'data-cal-act': 'today' }));
    foot.appendChild(makeCalButton('link-btn', '清除', { 'data-cal-act': 'clear' }));
    pop.appendChild(foot);
  }

  function shiftCalendarView(deltaMonths) {
    if (state.cal.mode === 'ym') {
      state.cal.ymDecadeStart += deltaMonths > 0 ? 12 : -12;
      return;
    }
    var dt = App.noonDate(state.cal.viewYear, state.cal.viewMonth + deltaMonths, 1);
    state.cal.viewYear = dt.getFullYear();
    state.cal.viewMonth = dt.getMonth();
    state.cal.ymDecadeStart = Math.floor(state.cal.viewYear / 12) * 12;
  }

  function moveCalendarKbdDate(side, deltaDays) {
    var base = state.cal.kbdDate || (side === 'start' ? state.startDate : state.endDate) || App.toLocalDateStr(new Date());
    var p = App.parseDayStr(base);
    var dt = App.noonDate(p.y, p.m - 1, p.d + deltaDays);
    var nextStr = App.toLocalDateStr(dt);
    state.cal.kbdDate = nextStr;
    state.cal.mode = 'days';
    state.cal.viewYear = dt.getFullYear();
    state.cal.viewMonth = dt.getMonth();
    state.cal.ymDecadeStart = Math.floor(state.cal.viewYear / 12) * 12;
    renderCalendar(side);
    var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
    var targetBtn = pop.querySelector('.cal-day[data-cal-date="' + nextStr + '"]');
    if (targetBtn) targetBtn.focus();
  }

  function commitDateValue(side, normalizedStr, closePopoverAfter) {
    if (side === 'start') {
      state.startDate = normalizedStr;
    } else {
      state.endDate = normalizedStr;
    }
    if (state.startDate && state.endDate && state.startDate > state.endDate) {
      var tmp = state.startDate;
      state.startDate = state.endDate;
      state.endDate = tmp;
      App.showToast('已交换起止日期');
    }

    state.preset = App.inferDatePreset(state.startDate, state.endDate);
    state.rolling24hEndSec = 0;

    // 两侧输入框都会被 state 中的合法值覆盖，因此两侧错误态都应一并清除（修复残留红框）
    setDateInvalid('start', false);
    setDateInvalid('end', false);
    syncDateControlsUI();

    if (closePopoverAfter) {
      App.closeAllPopovers(null);
    } else if (state.activePopover === 'startCal' || state.activePopover === 'endCal') {
      var openSide = state.activePopover === 'startCal' ? 'start' : 'end';
      initCalendarViewForSide(openSide);
      renderCalendar(openSide);
    }

    state.page = 1;
    App.scheduleRecompute();
  }

  function handleDateInputSubmit(side, closePopoverAfter) {
    var input = side === 'start' ? dom.startDate : dom.endDate;
    var res = App.parseUserDateInput(input.value);
    if (!res.valid) {
      setDateInvalid(side, true);
      if (closePopoverAfter) App.closeAllPopovers(null);
      return false;
    }
    commitDateValue(side, res.value, closePopoverAfter);
    return true;
  }

  function applyDatePreset(preset) {
    App.closeAllPopovers(null);
    setDateInvalid('start', false);
    setDateInvalid('end', false);
    state.preset = preset;
    var range = App.computePresetRange(preset);
    state.startDate = range.startDate;
    state.endDate = range.endDate;
    state.rolling24hEndSec = preset === '24h' ? (range.rollingEndSec || Math.ceil(Date.now() / 60000) * 60) : 0;
    syncDateControlsUI();
    state.page = 1;
    App.scheduleRecompute();
  }

  function bindDateField(side) {
    var wrap = side === 'start' ? dom.startDateWrap : dom.endDateWrap;
    var input = side === 'start' ? dom.startDate : dom.endDate;
    var calBtn = side === 'start' ? dom.startDateBtn : dom.endDateBtn;
    var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
    var popName = side === 'start' ? 'startCal' : 'endCal';

    wrap.addEventListener('click', function (e) {
      e.stopPropagation();
    });

    pop.addEventListener('mousedown', function (e) {
      e.preventDefault();
    });

    calBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (!state.raw) return;
      if (state.activePopover === popName) {
        App.closeAllPopovers(null);
      } else {
        App.openPopover(popName);
      }
    });

    input.addEventListener('focus', function () {
      if (!state.raw) return;
      if (state.activePopover !== popName) App.openPopover(popName);
    });

    // Esc 关闭后输入框仍保持焦点，再次点击不会触发 focus：用 click 兜底重新展开
    input.addEventListener('click', function () {
      if (!state.raw) return;
      if (state.activePopover !== popName) App.openPopover(popName);
    });

    input.addEventListener('input', function () {
      setDateInvalid(side, false);
    });

    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        handleDateInputSubmit(side, true);
      } else if (e.key === 'ArrowDown' && state.activePopover === popName) {
        e.preventDefault();
        var kbdTarget = pop.querySelector('.cal-day.is-kbd-focus') || pop.querySelector('.cal-day');
        if (kbdTarget) kbdTarget.focus();
      } else if (e.key === 'Escape' && state.activePopover === popName) {
        e.preventDefault();
        e.stopPropagation();
        App.closeAllPopovers(null);
      }
    });

    input.addEventListener('blur', function (e) {
      if (!state.raw) return;
      var next = e.relatedTarget;
      // 焦点移向快捷预设 / 重置按钮时，放弃提交半成品输入，避免与预设竞态并误弹“已交换起止日期”
      if (next && (dom.datePresetGroup.contains(next) || next === dom.resetFiltersBtn)) {
        setDateInvalid(side, false);
        syncDateControlsUI();
        return;
      }
      var curSaved = side === 'start' ? state.startDate : state.endDate;
      if (input.value !== curSaved) {
        handleDateInputSubmit(side, false);
      }
    });

    pop.addEventListener('click', function (e) {
      var target = e.target;
      var dayBtn = target.closest('.cal-day[data-cal-date]');
      if (dayBtn) {
        commitDateValue(side, dayBtn.getAttribute('data-cal-date'), true);
        return;
      }

      var yearBtn = target.closest('.cal-ym-btn[data-cal-year]');
      if (yearBtn) {
        state.cal.viewYear = parseInt(yearBtn.getAttribute('data-cal-year'), 10);
        state.cal.ymDecadeStart = Math.floor(state.cal.viewYear / 12) * 12;
        renderCalendar(side);
        return;
      }

      var monthBtn = target.closest('.cal-ym-btn[data-cal-month]');
      if (monthBtn) {
        state.cal.viewMonth = parseInt(monthBtn.getAttribute('data-cal-month'), 10);
        state.cal.mode = 'days';
        renderCalendar(side);
        return;
      }

      var actBtn = target.closest('[data-cal-act]');
      if (actBtn) {
        var act = actBtn.getAttribute('data-cal-act');
        if (act === 'prev') {
          shiftCalendarView(-1);
          renderCalendar(side);
        } else if (act === 'next') {
          shiftCalendarView(1);
          renderCalendar(side);
        } else if (act === 'toggle-ym') {
          state.cal.mode = state.cal.mode === 'days' ? 'ym' : 'days';
          renderCalendar(side);
        } else if (act === 'today') {
          commitDateValue(side, App.toLocalDateStr(new Date()), true);
        } else if (act === 'clear') {
          commitDateValue(side, '', true);
        }
      }
    });

    pop.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        App.closeAllPopovers(null);
        input.focus();
        return;
      }
      if (state.cal.mode !== 'days') return;
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        moveCalendarKbdDate(side, -1);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        moveCalendarKbdDate(side, 1);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        moveCalendarKbdDate(side, -7);
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        moveCalendarKbdDate(side, 7);
      } else if (e.key === 'Enter') {
        var focusedDay = document.activeElement && document.activeElement.getAttribute('data-cal-date');
        if (focusedDay) {
          e.preventDefault();
          commitDateValue(side, focusedDay, true);
          input.focus();
        }
      }
    });
  }

  App.setDateInvalid = setDateInvalid;
  App.syncDateControlsUI = syncDateControlsUI;
  App.initCalendarViewForSide = initCalendarViewForSide;
  App.makeCalButton = makeCalButton;
  App.renderCalendar = renderCalendar;
  App.shiftCalendarView = shiftCalendarView;
  App.moveCalendarKbdDate = moveCalendarKbdDate;
  App.commitDateValue = commitDateValue;
  App.handleDateInputSubmit = handleDateInputSubmit;
  App.applyDatePreset = applyDatePreset;
  App.bindDateField = bindDateField;
})(typeof window !== 'undefined' ? window : globalThis);

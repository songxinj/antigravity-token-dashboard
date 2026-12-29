/* Antigravity Token Dashboard - Calendar Popover Grid, Year/Month Panel & Keyboard Navigation */
(function (global) {
  'use strict';
  var App = global.AgyApp = global.AgyApp || {};
  var dom = App.dom;
  var state = App.state;
  var MIN_CAL_YEAR = 1970;
  var MAX_CAL_YEAR = 2100;
  var MIN_CAL_DECADE = Math.floor(MIN_CAL_YEAR / 12) * 12;
  var MAX_CAL_DECADE = Math.floor(MAX_CAL_YEAR / 12) * 12;

  function clampCalYear(y) {
    return Math.max(MIN_CAL_YEAR, Math.min(MAX_CAL_YEAR, y));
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

  function renderCalendarHeader(pop, vy, vm, isDays) {
    var head = document.createElement('div');
    head.className = 'cal-head';
    head.appendChild(makeCalButton('cal-nav-btn', '‹', { 'data-cal-act': 'prev', 'aria-label': isDays ? '上一月' : '上一组年份' }));
    var titleText = isDays
      ? (vy + '年 ' + (vm + 1) + '月')
      : (state.cal.ymDecadeStart + ' - ' + (state.cal.ymDecadeStart + 11) + '（返回日历）');
    var titleBtn = makeCalButton('cal-title-btn', titleText, { 'data-cal-act': 'toggle-ym' });
    if (isDays) titleBtn.title = '点击快速选择年份与月份';
    head.appendChild(titleBtn);
    head.appendChild(makeCalButton('cal-nav-btn', '›', { 'data-cal-act': 'next', 'aria-label': isDays ? '下一月' : '下一组年份' }));
    pop.appendChild(head);
  }

  function renderCalendarYmPanel(pop, vy, vm) {
    var panel = document.createElement('div');
    panel.className = 'cal-ym-panel';
    var yearGrid = document.createElement('div');
    yearGrid.className = 'cal-year-grid';
    for (var yi = 0; yi < 12; yi++) {
      var yr = state.cal.ymDecadeStart + yi;
      var yrBtn = makeCalButton('cal-ym-btn' + (yr === vy ? ' active' : ''), String(yr), { 'data-cal-year': String(yr) });
      if (yr < MIN_CAL_YEAR || yr > MAX_CAL_YEAR) yrBtn.disabled = true;
      yearGrid.appendChild(yrBtn);
    }
    var monthGrid = document.createElement('div');
    monthGrid.className = 'cal-month-grid';
    for (var mi = 0; mi < 12; mi++) {
      monthGrid.appendChild(makeCalButton('cal-ym-btn' + (mi === vm ? ' active' : ''), (mi + 1) + '月', { 'data-cal-month': String(mi) }));
    }
    panel.appendChild(yearGrid);
    panel.appendChild(monthGrid);
    pop.appendChild(panel);
  }

  function buildCalendarDayButton(cellDate, vy, vm, todayStr) {
    var dStr = App.toLocalDateStr(cellDate);
    var inThisMonth = cellDate.getMonth() === vm && cellDate.getFullYear() === vy;
    var isToday = dStr === todayStr;
    var rStart = state.startDate;
    var rEnd = state.endDate;
    var isStart = Boolean(rStart && dStr === rStart);
    var isEnd = Boolean(rEnd && dStr === rEnd);
    var isInRange = Boolean(rStart && rEnd && dStr > rStart && dStr < rEnd);
    var isOutData = Boolean((state.globalMinDate && dStr < state.globalMinDate) || (state.globalMaxDate && dStr > state.globalMaxDate));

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
    var cellYear = cellDate.getFullYear();
    if (cellYear < MIN_CAL_YEAR || cellYear > MAX_CAL_YEAR) dBtn.disabled = true;
    dBtn.title = dStr + (isToday ? '（今天）' : '') + (isOutData ? '（超出当前数据日期范围，仍可选）' : '');
    if (isStart || isEnd) dBtn.setAttribute('aria-pressed', 'true');
    return dBtn;
  }

  function renderCalendarDaysGrid(pop, vy, vm) {
    var calWeekdays = App.CAL_WEEKDAYS || ['一', '二', '三', '四', '五', '六', '日'];
    var wkRow = document.createElement('div');
    wkRow.className = 'cal-weekdays';
    for (var w = 0; w < 7; w++) {
      var wCell = document.createElement('div');
      wCell.className = 'cal-weekday';
      wCell.textContent = calWeekdays[w];
      wkRow.appendChild(wCell);
    }
    pop.appendChild(wkRow);

    var todayStr = App.toLocalDateStr(new Date());
    var grid = document.createElement('div');
    grid.className = 'cal-grid';
    var firstOfMonth = App.noonDate(vy, vm, 1);
    var cellDate = App.noonDate(vy, vm, 1 - ((firstOfMonth.getDay() + 6) % 7));

    for (var cellIdx = 0; cellIdx < 42; cellIdx++) {
      grid.appendChild(buildCalendarDayButton(cellDate, vy, vm, todayStr));
      cellDate.setDate(cellDate.getDate() + 1);
    }
    pop.appendChild(grid);
  }

  function renderCalendar(side) {
    var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
    if (!pop) return;
    var vy = state.cal.viewYear;
    var vm = state.cal.viewMonth;
    var isDays = state.cal.mode === 'days';

    pop.innerHTML = '';
    renderCalendarHeader(pop, vy, vm, isDays);
    if (isDays) renderCalendarDaysGrid(pop, vy, vm);
    else renderCalendarYmPanel(pop, vy, vm);

    var foot = document.createElement('div');
    foot.className = 'cal-foot';
    foot.appendChild(makeCalButton('link-btn', '今天', { 'data-cal-act': 'today' }));
    foot.appendChild(makeCalButton('link-btn', '清除', { 'data-cal-act': 'clear' }));
    pop.appendChild(foot);
  }

  function shiftCalendarView(deltaMonths) {
    if (state.cal.mode === 'ym') {
      var nextDecade = state.cal.ymDecadeStart + (deltaMonths > 0 ? 12 : -12);
      state.cal.ymDecadeStart = Math.max(MIN_CAL_DECADE, Math.min(MAX_CAL_DECADE, nextDecade));
      return;
    }
    var dt = App.noonDate(state.cal.viewYear, state.cal.viewMonth + deltaMonths, 1);
    var nextY = dt.getFullYear();
    if (nextY < MIN_CAL_YEAR) {
      state.cal.viewYear = MIN_CAL_YEAR;
      state.cal.viewMonth = 0;
    } else if (nextY > MAX_CAL_YEAR) {
      state.cal.viewYear = MAX_CAL_YEAR;
      state.cal.viewMonth = 11;
    } else {
      state.cal.viewYear = nextY;
      state.cal.viewMonth = dt.getMonth();
    }
    state.cal.ymDecadeStart = Math.floor(state.cal.viewYear / 12) * 12;
  }

  function moveCalendarKbdDate(side, deltaDays) {
    var base = state.cal.kbdDate || (side === 'start' ? state.startDate : state.endDate) || App.toLocalDateStr(new Date());
    var p = App.parseDayStr(base);
    var dt = App.noonDate(p.y, p.m - 1, p.d + deltaDays);
    if (dt.getFullYear() < MIN_CAL_YEAR) dt = App.noonDate(MIN_CAL_YEAR, 0, 1);
    else if (dt.getFullYear() > MAX_CAL_YEAR) dt = App.noonDate(MAX_CAL_YEAR, 11, 31);
    var nextStr = App.toLocalDateStr(dt);
    state.cal.kbdDate = nextStr;
    state.cal.mode = 'days';
    state.cal.viewYear = clampCalYear(dt.getFullYear());
    state.cal.viewMonth = dt.getMonth();
    state.cal.ymDecadeStart = Math.floor(state.cal.viewYear / 12) * 12;
    renderCalendar(side);
    var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
    var targetBtn = pop ? pop.querySelector('.cal-day[data-cal-date="' + nextStr + '"]') : null;
    if (targetBtn) targetBtn.focus();
  }

  App.initCalendarViewForSide = initCalendarViewForSide;
  App.renderCalendar = renderCalendar;
  App.shiftCalendarView = shiftCalendarView;
  App.moveCalendarKbdDate = moveCalendarKbdDate;
})(typeof window !== 'undefined' ? window : globalThis);

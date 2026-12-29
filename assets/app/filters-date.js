/* Antigravity Token Dashboard - Date Presets, Manual Date Input & Calendar Field Wiring */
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

  function commitDateValue(side, normalizedStr, closePopoverAfter) {
    if (side === 'start') state.startDate = normalizedStr;
    else state.endDate = normalizedStr;

    if (state.startDate && state.endDate && state.startDate > state.endDate) {
      var tmp = state.startDate;
      state.startDate = state.endDate;
      state.endDate = tmp;
      App.showToast('已交换起止日期');
    }

    state.preset = App.inferDatePreset(state.startDate, state.endDate);
    state.rolling24hEndSec = 0;

    setDateInvalid('start', false);
    setDateInvalid('end', false);
    syncDateControlsUI();

    if (closePopoverAfter) {
      App.closeAllPopovers(null);
    } else if (state.activePopover === 'startCal' || state.activePopover === 'endCal') {
      var openSide = state.activePopover === 'startCal' ? 'start' : 'end';
      App.initCalendarViewForSide(openSide);
      App.renderCalendar(openSide);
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

  function bindDateInputEvents(side, input, pop, popName) {
    input.addEventListener('focus', function () {
      if (state.raw && state.activePopover !== popName) App.openPopover(popName);
    });
    // Esc 关闭后输入框仍保持焦点，再次点击不会触发 focus，用 click 兜底展开
    input.addEventListener('click', function () {
      if (state.raw && state.activePopover !== popName) App.openPopover(popName);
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
      if (next && pop && pop.contains(next)) return;
      if (next && ((dom.datePresetGroup && dom.datePresetGroup.contains(next)) || next === dom.resetFiltersBtn)) {
        setDateInvalid(side, false);
        syncDateControlsUI();
        return;
      }
      var curSaved = side === 'start' ? state.startDate : state.endDate;
      if (input.value !== curSaved) handleDateInputSubmit(side, false);
    });
  }

  function handleCalendarPopoverClick(side, e) {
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
      App.renderCalendar(side);
      return;
    }
    var monthBtn = target.closest('.cal-ym-btn[data-cal-month]');
    if (monthBtn) {
      state.cal.viewMonth = parseInt(monthBtn.getAttribute('data-cal-month'), 10);
      state.cal.mode = 'days';
      App.renderCalendar(side);
      return;
    }
    var actBtn = target.closest('[data-cal-act]');
    if (!actBtn) return;
    var act = actBtn.getAttribute('data-cal-act');
    if (act === 'prev' || act === 'next') {
      App.shiftCalendarView(act === 'next' ? 1 : -1);
      App.renderCalendar(side);
    } else if (act === 'toggle-ym') {
      state.cal.mode = state.cal.mode === 'days' ? 'ym' : 'days';
      App.renderCalendar(side);
    } else if (act === 'today') {
      commitDateValue(side, App.toLocalDateStr(new Date()), true);
    } else if (act === 'clear') {
      commitDateValue(side, '', true);
    }
  }

  function handleCalendarPopoverKeydown(side, input, e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      App.closeAllPopovers(null);
      input.focus();
      return;
    }
    if (state.cal.mode !== 'days') return;
    var deltaMap = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
    if (Object.prototype.hasOwnProperty.call(deltaMap, e.key)) {
      e.preventDefault();
      App.moveCalendarKbdDate(side, deltaMap[e.key]);
      return;
    }
    if (e.key === 'Enter') {
      var focusedDay = document.activeElement && document.activeElement.getAttribute('data-cal-date');
      if (focusedDay) {
        e.preventDefault();
        commitDateValue(side, focusedDay, true);
        input.focus();
      }
    }
  }

  function bindDateField(side) {
    var wrap = side === 'start' ? dom.startDateWrap : dom.endDateWrap;
    var input = side === 'start' ? dom.startDate : dom.endDate;
    var calBtn = side === 'start' ? dom.startDateBtn : dom.endDateBtn;
    var pop = side === 'start' ? dom.startCalPopover : dom.endCalPopover;
    var popName = side === 'start' ? 'startCal' : 'endCal';
    if (!wrap || !input || !calBtn || !pop) return;

    wrap.addEventListener('click', function (e) { e.stopPropagation(); });
    pop.addEventListener('mousedown', function (e) { e.preventDefault(); });
    calBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (!state.raw) return;
      if (state.activePopover === popName) App.closeAllPopovers(null);
      else App.openPopover(popName);
    });

    bindDateInputEvents(side, input, pop, popName);
    pop.addEventListener('click', function (e) { handleCalendarPopoverClick(side, e); });
    pop.addEventListener('keydown', function (e) { handleCalendarPopoverKeydown(side, input, e); });
  }

  App.setDateInvalid = setDateInvalid;
  App.syncDateControlsUI = syncDateControlsUI;
  App.applyDatePreset = applyDatePreset;
  App.bindDateField = bindDateField;
})(typeof window !== 'undefined' ? window : globalThis);

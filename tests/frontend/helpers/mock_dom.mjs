// Mock DOM element with dataset Proxy, classList, event dispatching, and CSS selector matching
function camelToDataAttr(prop) {
  return 'data-' + String(prop).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
}

export function matchesSimpleSelector(el, sel) {
  if (!sel || !el) return false;
  const s = String(sel).trim();
  if (s.startsWith('.') && !s.includes('[')) {
    return Boolean(el.classList && el.classList.contains(s.slice(1)));
  }
  const clsAttrMatch = /^\.([a-z0-9_-]+)\[([^\]=]+)(?:="([^"]*)")?\]$/i.exec(s);
  if (clsAttrMatch) {
    const [, cls, attr, val] = clsAttrMatch;
    if (!el.classList || !el.classList.contains(cls)) return false;
    const got = el.getAttribute(attr);
    return val === undefined ? got !== null : got === val;
  }
  const attrMatch = /^([a-z0-9_-]*)\[([^\]=]+)(?:="([^"]*)")?\]$/i.exec(s);
  if (attrMatch) {
    const [, tag, attr, val] = attrMatch;
    if (tag && el.tagName !== tag.toUpperCase()) return false;
    const got = el.getAttribute(attr);
    return val === undefined ? got !== null : got === val;
  }
  return el.tagName === s.toUpperCase();
}

export function createMockElement(tag = 'div', attrs = {}) {
  const classes = new Set();
  const attrMap = new Map(Object.entries(attrs).map(([k, v]) => [k, String(v)]));
  const listeners = new Map();
  const children = [];
  let _innerHTML = '';
  let _textContent = '';
  let _styleWrites = 0;

  const style = new Proxy({}, {
    set(obj, prop, val) {
      _styleWrites += 1;
      obj[prop] = val;
      return true;
    }
  });

  const dataset = new Proxy(Object.create(null), {
    get(_t, prop) {
      if (typeof prop !== 'string') return undefined;
      const k = camelToDataAttr(prop);
      return attrMap.has(k) ? attrMap.get(k) : undefined;
    },
    set(_t, prop, val) {
      if (typeof prop === 'string') attrMap.set(camelToDataAttr(prop), String(val));
      return true;
    },
    deleteProperty(_t, prop) {
      if (typeof prop === 'string') attrMap.delete(camelToDataAttr(prop));
      return true;
    },
    has(_t, prop) {
      return typeof prop === 'string' && attrMap.has(camelToDataAttr(prop));
    }
  });

  const el = {
    tagName: String(tag).toUpperCase(),
    parentNode: null,
    get isConnected() {
      return el.tagName === 'BODY' || el.tagName === 'HTML' || Boolean(el.parentNode && el.parentNode.isConnected);
    },
    children,
    childNodes: children,
    dataset,
    hidden: false,
    value: '',
    title: '',
    scrollTop: 0,
    clientWidth: 640,
    clientHeight: 240,
    offsetWidth: 200,
    offsetHeight: 80,
    style,
    get __styleWrites() { return _styleWrites; },
    resetStyleWrites() { _styleWrites = 0; },
    get className() { return Array.from(classes).join(' '); },
    set className(val) {
      classes.clear();
      String(val || '').trim().split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
    },
    classList: {
      add(...cs) { cs.forEach((c) => classes.add(c)); },
      remove(...cs) { cs.forEach((c) => classes.delete(c)); },
      toggle(c, force) {
        const on = force === undefined ? !classes.has(c) : Boolean(force);
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
      contains(c) { return classes.has(c); }
    },
    get innerHTML() { return _innerHTML; },
    set innerHTML(v) {
      _innerHTML = String(v);
      children.length = 0;
    },
    get textContent() { return _textContent; },
    set textContent(v) {
      _textContent = String(v);
      if (v === '') children.length = 0;
    },
    setAttribute(k, v) { attrMap.set(String(k), String(v)); },
    getAttribute(k) { return attrMap.has(String(k)) ? attrMap.get(String(k)) : null; },
    removeAttribute(k) { attrMap.delete(String(k)); },
    appendChild(child) {
      if (!child) return child;
      if (child.tagName === 'FRAGMENT') {
        child.children.slice().forEach((c) => el.appendChild(c));
        child.children.length = 0;
        return child;
      }
      if (child.parentNode && Array.isArray(child.parentNode.children)) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx >= 0) children.splice(idx, 1);
      if (child) child.parentNode = null;
      return child;
    },
    contains(other) {
      if (!other) return false;
      if (other === el) return true;
      for (const c of children) {
        if (c.contains && c.contains(other)) return true;
      }
      return false;
    },
    closest(sel) {
      let cur = el;
      while (cur) {
        if (matchesSimpleSelector(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    addEventListener(type, fn, opts) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push({ fn, opts });
    },
    dispatch(type, evt = {}) {
      for (const item of listeners.get(type) || []) item.fn(evt);
    },
    getListeners(type) { return listeners.get(type) || []; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (node) => {
        for (const c of node.children || []) {
          if (matchesSimpleSelector(c, sel)) out.push(c);
          walk(c);
        }
      };
      walk(el);
      return out;
    },
    querySelector(sel) {
      return el.querySelectorAll(sel)[0] || null;
    },
    focus() { el._focused = true; },
    scrollIntoView() { el._scrolled = true; },
    getBoundingClientRect() {
      return el._rect || { left: 0, top: 0, right: 600, bottom: 220, width: 600, height: 220 };
    }
  };
  return el;
}

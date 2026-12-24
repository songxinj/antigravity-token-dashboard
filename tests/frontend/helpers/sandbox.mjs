// Shared VM sandbox & dynamic templates/shell.html script loader for frontend unit tests
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { Blob } from 'node:buffer';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(__dirname, '../../..');

export function readShellDeferredScripts({ includeAppEntry = false } = {}) {
  const shellPath = path.join(ROOT, 'templates', 'shell.html');
  const html = fs.readFileSync(shellPath, 'utf8');
  const matches = Array.from(html.matchAll(/<script\s+defer\s+src="(assets\/[^"]+\.js)"\s*><\/script>/g));
  const scripts = matches.map((m) => m[1]);
  if (scripts.length === 0) {
    throw new Error('Failed to parse deferred <script> tags from templates/shell.html');
  }
  return includeAppEntry ? scripts : scripts.filter((rel) => rel !== 'assets/app.js');
}

export function createNoopElement(tag = 'div') {
  const dataset = Object.create(null);
  const attrs = new Map();
  return {
    tagName: String(tag).toUpperCase(),
    parentNode: null,
    children: [],
    childNodes: [],
    dataset,
    hidden: false,
    textContent: '',
    innerHTML: '',
    value: '',
    title: '',
    className: '',
    style: {},
    classList: { add: () => {}, remove: () => {}, toggle: () => {}, contains: () => false },
    setAttribute: (k, v) => {
      const key = String(k);
      const val = String(v);
      attrs.set(key, val);
      if (key.startsWith('data-')) {
        const camel = key.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        dataset[camel] = val;
      }
    },
    getAttribute: (k) => (attrs.has(String(k)) ? attrs.get(String(k)) : null),
    removeAttribute: (k) => {
      const key = String(k);
      attrs.delete(key);
      if (key.startsWith('data-')) {
        const camel = key.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        delete dataset[camel];
      }
    },
    addEventListener: () => {},
    querySelectorAll: () => [],
    querySelector: () => null,
    closest: () => null,
    appendChild: () => {},
    removeChild: () => {},
    click: () => {},
    select: () => {},
    focus: () => {},
    contains: () => false,
    scrollIntoView: () => {},
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 })
  };
}

export function createSandbox(extraFiles = []) {
  const storage = new Map();
  const toasts = [];
  const docEl = {
    getAttribute: () => 'dark',
    setAttribute: () => {},
    classList: { add: () => {}, remove: () => {}, toggle: () => {}, contains: () => false },
    clientWidth: 1400,
    scrollHeight: 2000
  };
  const elementsById = new Map();
  const getEl = (id) => {
    if (!elementsById.has(id)) elementsById.set(id, createNoopElement('div'));
    return elementsById.get(id);
  };

  const ctx = {
    console,
    Math,
    Date,
    Number,
    String,
    Boolean,
    Array,
    Object,
    RegExp,
    Error,
    Map,
    Set,
    WeakMap,
    Float64Array,
    Int32Array,
    Uint32Array,
    Uint8Array,
    JSON,
    Intl,
    Promise,
    isFinite,
    isNaN,
    parseInt,
    parseFloat,
    encodeURIComponent,
    decodeURIComponent,
    AbortController,
    Blob,
    URL: Object.assign(function MockURL(u, b) { return new URL(u, b); }, {
      createObjectURL: () => 'blob:mock-csv',
      revokeObjectURL: () => {}
    }),
    URLSearchParams,
    setTimeout: (fn, ms) => {
      const t = setTimeout(fn, ms);
      if (t && typeof t.unref === 'function' && Number(ms) >= 500) t.unref();
      return t;
    },
    clearTimeout,
    requestAnimationFrame: (cb) => {
      const t = setTimeout(() => cb(Date.now()), 0);
      if (t && typeof t.unref === 'function') t.unref();
      return t;
    },
    cancelAnimationFrame: (id) => clearTimeout(id),
    performance: { now: () => Date.now() },
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k)
    },
    document: {
      documentElement: docEl,
      body: createNoopElement('body'),
      readyState: 'loading',
      hidden: false,
      getElementById: (id) => getEl(id),
      createElement: (tag) => createNoopElement(tag),
      createElementNS: (_ns, tag) => createNoopElement(tag),
      createDocumentFragment: () => createNoopElement('fragment'),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: () => {}
    },
    addEventListener: () => {},
    innerWidth: 1400,
    innerHeight: 900,
    scrollY: 0,
    scrollTo: () => {},
    location: { protocol: 'http:', search: '', pathname: '/', hash: '' },
    history: { replaceState: () => {} },
    __toasts: toasts,
    __noopEl: createNoopElement
  };
  ctx.window = ctx;
  ctx.globalThis = ctx;
  vm.createContext(ctx);

  const includeAppEntry = extraFiles.includes('assets/app.js');
  const shellScripts = readShellDeferredScripts({ includeAppEntry });
  const seen = new Set();
  for (const rel of [...shellScripts, ...extraFiles]) {
    if (seen.has(rel)) continue;
    seen.add(rel);
    const fullPath = path.join(ROOT, rel);
    const code = fs.readFileSync(fullPath, 'utf8');
    vm.runInContext(code, ctx, { filename: rel });
  }

  const App = ctx.AgyApp;
  if (typeof App.cacheDom === 'function') App.cacheDom();
  const toastBox = createNoopElement('div');
  toastBox.appendChild = (el) => {
    toasts.push(String(el && el.textContent ? el.textContent : ''));
  };
  App.dom.toastBox = toastBox;
  return ctx;
}

'use strict';
/* Headless harness: loads the real dashboard.js with DOM/ECharts stubs,
   feeds an init message containing LOCF samples, then clicks #locfBtn
   and records the chart options the page actually sets. */
const fs = require('fs');
const path = require('path');

const REPO = '/home/clive/PycharmProjects/avalon-utilities/olmon';
const SRC = path.join(REPO, 'src/olmon/web/static/js/dashboard.js');

function ClassList() { this.set = new Set(); }
ClassList.prototype.add = function (c) { this.set.add(c); };
ClassList.prototype.remove = function (c) { this.set.delete(c); };
ClassList.prototype.contains = function (c) { return this.set.has(c); };
ClassList.prototype.toggle = function (c, force) {
  if (force === undefined) {
    if (this.set.has(c)) { this.set.delete(c); return false; }
    this.set.add(c); return true;
  }
  if (force) this.set.add(c); else this.set.delete(c);
  return !!force;
};

function Elem(id) {
  this.id = id;
  this.attrs = {};
  this.dataset = {};
  this.children = [];
  this.hidden = false;
  this.open = true;
  this.classList = new ClassList();
  this.style = {};
  this.value = '';
  this.textContent = '';
  this._innerHTML = '';
  this.disabled = false;
  this._listeners = {};
  this.parentElement = null;
}
Object.defineProperty(Elem.prototype, 'innerHTML', {
  get() { return this._innerHTML; },
  set(v) { this._innerHTML = String(v); }
});
Elem.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
Elem.prototype.getAttribute = function (k) { return this.attrs[k]; };
Elem.prototype.addEventListener = function (t, f) {
  (this._listeners[t] = this._listeners[t] || []).push(f);
};
Elem.prototype.click = function () {
  (this._listeners.click || []).forEach(f => f.call(this, { type: 'click', target: this, preventDefault() {}, stopPropagation() {} }));
};
Elem.querySelector = null; // set per-element where needed
Elem.prototype.querySelector = function () { throw new Error('querySelector not stubbed: ' + this.id); };
Elem.prototype.appendChild = function (c) { this.children.push(c); return c; };
Elem.prototype.removeChild = function (c) { const i = this.children.indexOf(c); if (i !== -1) this.children.splice(i, 1); };
Elem.prototype.focus = function () {};
Elem.prototype.select = function () {};

const IDS = ['dashboard','online','activity','freshness','ws','overview','models','inference','prefill',
  'resources','footnote','chartList','genChart','prefillChart','contextChart','historyNavigator',
  'locfBtn','legendBtn','ctxBtn','csvBtn','jsonBtn','layoutBtn','compactBtn','detailedBtn',
  'serviceDetails','modelHeadline','inferenceHeadline','prefillHeadline','resourcesHeadline',
  'liveBtn','pauseBtn','ranges','dashboardError','exportDialog','exportStatus','exportFilename',
  'exportCopyStatus','exportFormat','exportRange','exportSamples','exportCreatedAt','exportLocation',
  'exportCopyBtn','exportOkBtn','chartLegend','inferencePanel','prefillPanel','resourcesPanel'];
const byId = {};
for (const id of IDS) byId[id] = new Elem(id);

// ranges group buttons
const rangeButtons = [300, 900, 3600, 21600, 86400].map(sec => {
  const b = new Elem('range-' + sec);
  b.dataset.range = String(sec);
  byId.ranges.appendChild(b);
  return b;
});
// chart wraps + expand buttons
const chartWraps = [];
for (const chartId of ['genChart', 'prefillChart', 'contextChart']) {
  const wrap = new Elem('wrap-' + chartId);
  const btn = new Elem('expand-' + chartId);
  btn.parentElement = wrap;
  wrap.appendChild(btn);
  wrap.querySelector = () => byId[chartId];
  chartWraps.push(wrap);
}
const expandButtons = chartWraps.map(w => w.children[0]);

const doc = {
  readyState: 'complete',
  body: new Elem('body'),
  getElementById: id => byId[id] || null,
  querySelectorAll: sel => {
    if (sel === '.expand-chart') return expandButtons;
    if (sel === '#ranges button') return rangeButtons;
    if (sel === '.chart-wrap') return chartWraps;
    if (sel === '.stats, #serviceDetails') return [byId.inferencePanel, byId.prefillPanel, byId.resourcesPanel, byId.serviceDetails];
    return [];
  },
  addEventListener() {},
  createElement: tag => new Elem(tag)
};

// --- ECharts stub ---
const chartInstances = new Map();
function makeChart(dom) {
  const c = {
    dom,
    calls: [],
    setOption(opts) { c.calls.push(JSON.parse(JSON.stringify(opts))); },
    on() {},
    getDom() { return dom; },
    getOption() { return { dataZoom: [{ startValue: undefined, endValue: undefined }] }; },
    dispatchAction() {},
    convertToPixel() { return 0; },
    resize() {}
  };
  chartInstances.set(dom, c);
  return c;
}
const echarts = {
  init(dom) { return makeChart(dom); },
  getInstanceByDom(dom) { return chartInstances.get(dom); }
};

// --- misc globals ---
class ResizeObserver { constructor() {} observe() {} }
function getComputedStyle() { return { getPropertyValue() { return ''; } }; }
const localStorageShim = { _d: {}, getItem(k) { return Object.prototype.hasOwnProperty.call(this._d, k) ? this._d[k] : null; }, setItem(k, v) { this._d[k] = String(v); } };
class FakeWS {
  constructor(url) { FakeWS.last = this; this.url = url; }
  close() {}
}
FakeWS.last = null;

global.document = doc;
global.echarts = echarts;
global.ResizeObserver = ResizeObserver;
global.getComputedStyle = getComputedStyle;
global.localStorage = localStorageShim;
global.WebSocket = FakeWS;
global.location = { protocol: 'http:', host: 'localhost:8888' };
global.window = global;
global.setInterval = () => 0;

// --- load the real dashboard script ---
// eslint-disable-next-line no-eval
(0, eval)(fs.readFileSync(SRC, 'utf8'));

// --- feed an init message with LOCF samples ---
const now = Date.now();
const snapshot = {
  host: { hostname: 'host', clock: '00:00:00', endpoint: 'http://localhost:11434', version: 'v0.10',
          online: true, activity: 'Generating', activity_role: 'ok', refresh_interval: 2,
          sample: 3, journal_status: 'following' },
  models: [], requests: [], resources: [], shared_ram_warning: '', last_update_ms: now
};
const history = [
  { timestamp: 1.0, generation: 50.2, generation_quality: 'observed', prefill: 120.0, prefill_quality: 'observed', context: 40.0, context_quality: 'calculated', wall_ms: now - 6000 },
  { timestamp: 2.0, generation: 49.8, generation_quality: 'carried_forward', prefill: 118.0, prefill_quality: 'carried_forward', context: 41.0, context_quality: 'carried_forward', wall_ms: now - 3000 },
  { timestamp: 3.0, generation: 51.0, generation_quality: 'observed', prefill: null, prefill_quality: 'unknown', context: 42.0, context_quality: 'calculated', wall_ms: now - 1000 }
];
FakeWS.last.onmessage({ data: JSON.stringify({ type: 'init', snapshot: snapshot, history: history }) });

function lastSeriesCall(chartId) {
  const c = chartInstances.get(byId[chartId]);
  for (let i = c.calls.length - 1; i >= 0; i--) if (c.calls[i].series) return c.calls[i];
  return null;
}
function nullCount(arr) { return arr.filter(p => p.value[1] === null).length; }

const results = [];
function check(name, cond) { results.push({ name, pass: !!cond }); console.log((cond ? 'PASS  ' : 'FAIL  ') + name); }

let o = lastSeriesCall('genChart');
check('LOCF ON: gen LOCF series has 1 non-null point', o && o.series[1].data.filter(p => p.value[1] !== null).length === 1);
check('LOCF ON: gen observed series has 2 non-null points', o && o.series[0].data.filter(p => p.value[1] !== null).length === 2);

const ariaBefore = byId.locfBtn.getAttribute('aria-pressed');
byId.locfBtn.click();

o = lastSeriesCall('genChart');
check('click toggles aria-pressed', byId.locfBtn.getAttribute('aria-pressed') !== ariaBefore);
check('LOCF OFF: gen LOCF series all null', o && o.series[1].data.every(p => p.value[1] === null));
check('LOCF OFF: gen observed series unchanged (2 non-null)', o && o.series[0].data.filter(p => p.value[1] !== null).length === 2);

const oPrefill = lastSeriesCall('prefillChart');
check('LOCF OFF: prefill LOCF series all null', oPrefill && oPrefill.series[1].data.every(p => p.value[1] === null));
check('LOCF OFF: ctx LOCF series unaffected', lastSeriesCall('contextChart').series[1].data.some(p => p.value[1] !== null));

byId.locfBtn.click();
o = lastSeriesCall('genChart');
check('LOCF re-ON: gen LOCF series restored', o && o.series[1].data.filter(p => p.value[1] !== null).length === 1);

const failed = results.filter(r => !r.pass).length;
console.log('\n' + (failed ? failed + ' FAILURE(S)' : 'ALL CHECKS PASSED'));
process.exit(failed ? 1 : 0);

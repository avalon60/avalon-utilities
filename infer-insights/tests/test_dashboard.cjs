/* Behaviour checks for the offline browser dashboard. */
// Author: Clive Bostock
// Date: 22-Dec-2026
// Description: Exercise dashboard startup, stream recovery and chart quality.
// Purpose: Protect dashboard presentation and LOCF contracts.
// Usage: node --test tests/test_dashboard.cjs
// Codex-assisted generated/modified.
// Codex SDK reviewability guardrails followed.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function dashboard(prefs = new Map()) {
  const html = fs.readFileSync(path.join(__dirname, '../src/olmon/web/static/index.html'), 'utf8');
  const elements = new Map([...html.matchAll(/id="([^"]+)"/g)].map(m => [m[1], {
    id: m[1], textContent: '', className: '', listeners: {}, hidden: false,
    attributes: {}, setAttribute(name, value) { this.attributes[name] = value; }, addEventListener(event, handler) { this.listeners[event] = handler; },
    classList: {toggle() {}, add() {}, remove() {}}
  }]));
  const filename = elements.get('exportFilename');
  filename.focus = () => { filename.focused = true; };
  filename.select = () => { filename.selected = filename.value; };
  const charts = [];
  const timers = [];
  const sockets = [];
  const downloads = new Map();
  let downloadContent;
  const clipboardCalls = [];
  const docListeners = {keydown: []};
  class Socket {
    constructor() { sockets.push(this); }
    close() { this.onclose(); }
  }
  const sandbox = {
    document: {readyState: 'complete', getElementById: id => elements.get(id),
      querySelectorAll: () => [], body: {appendChild() {}, removeChild() {}},
      createElement: () => ({click() { downloads.set(this.download, downloadContent); }}),
      addEventListener: (type, handler) => { (docListeners[type] = docListeners[type] || []).push(handler); },
      removeEventListener: (type, handler) => { docListeners[type] = (docListeners[type] || []).filter(h => h !== handler); }},
    Blob: class { constructor(parts) { this.content = parts.join(''); } },
    URL: {createObjectURL(blob) { downloadContent = blob.content; return 'blob:test'; },
      revokeObjectURL() {}},
    window: {addEventListener() {}, setInterval() {}, setTimeout: fn => timers.push(fn),
      navigator: {clipboard: {writeText: text => { clipboardCalls.push(text); return Promise.resolve(); }}}},
    localStorage: {getItem: key => prefs.get(key), setItem: (key, value) => prefs.set(key, value)},
    location: {protocol: 'http:', host: 'localhost'},
    getComputedStyle: () => ({getPropertyValue: () => ''}),
    ResizeObserver: class {observe() {}}, WebSocket: Socket, console,
    echarts: {init(element) {
      assert.ok(element, 'Every chart must have an existing DOM target');
      const chart = {
        id: element.id, options: [], listeners: {},
        setOption(option) { this.options.push(option); },
        on(event, listener) { this.listeners[event] = listener; },
        resize() {},
        getDom() { return element; },
        getOption() {
          return {dataZoom: [Object.assign({}, ...this.options.map(o => o.dataZoom?.[0]))]};
        },
        dispatchAction(action) {
          if (this.getOption().dataZoom[0].id !== action.dataZoomId) return;
          this.options.push({dataZoom: [{startValue: action.startValue, endValue: action.endValue}]});
          this.listeners.datazoom();
        }
      };
      charts.push(chart); return chart;
    }}
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../src/olmon/web/static/js/dashboard.js'), 'utf8'), sandbox);
  function dispatchKeydown(key) {
    const handlers = (docListeners.keydown || []).slice();
    for (const handler of handlers) handler({key, preventDefault() {}, stopPropagation() {}});
  }
  return {elements, charts, timers, sockets, downloads, clipboardCalls, dispatchKeydown,
    navigator: sandbox.window.navigator, document: sandbox.document,
    buildExportFilename: sandbox.window.olmon.buildExportFilename,
    capacityText: sandbox.window.olmon.capacityText,
    contextUsed: sandbox.window.olmon.contextUsed};
}

function snapshot() {
  return {host: {online: false, activity: 'idle', refresh_interval: 1},
    models: [], requests: [], resources: [], last_update_ms: Date.now()};
}
function send(socket, data) { socket.onmessage({data: JSON.stringify(data)}); }
function latestSeries(chart) { return chart.options.filter(o => o.series).at(-1).series; }

test('startup initialises all charts and reports stream independently of Ollama', () => {
  const d = dashboard();
  assert.equal(d.charts.length, 4);
  d.sockets[0].onopen();
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: []});
  assert.equal(d.elements.get('ws').textContent, 'WS: connected');
  assert.equal(d.elements.get('online').textContent, 'OFFLINE');
  d.sockets[0].onclose();
  assert.match(d.elements.get('ws').textContent, /reconnecting/);
  d.timers.at(-1)();
  assert.equal(d.sockets.length, 2);
  send(d.sockets[1], {type: 'init', snapshot: snapshot(), history: []});
  assert.equal(d.elements.get('ws').textContent, 'WS: connected');
});

test('Charts and both exports consume the same corrected telemetry', () => {
  const d = dashboard();
  const wall_ms = Date.now();
  const unknown = {wall_ms, generation: null, generation_quality: 'unknown',
    prefill: null, prefill_quality: 'unknown', context: null, context_quality: 'unknown'};
  const corrected = {...unknown, generation: 23, generation_quality: 'observed',
    prefill: 80, prefill_quality: 'reconstructed', context: 12.5, context_quality: 'carried_forward'};
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [unknown]});
  send(d.sockets[0], {type: 'tick', snapshot: snapshot(), corrections: [corrected]});
  for (const [index, metric] of ['generation', 'prefill', 'context'].entries()) {
    const entries = latestSeries(d.charts[index]).flatMap(series => series.data)
      .filter(point => point.value[1] !== null);
    assert.equal(entries.length, 1);
    assert.equal(entries[0].value[0], wall_ms);
    assert.equal(entries[0].value[1], corrected[metric]);
    assert.equal(entries[0].q, corrected[metric + '_quality']);
  }
  d.elements.get('jsonBtn').listeners.click();
  d.elements.get('csvBtn').listeners.click();
  const jsonName = [...d.downloads.keys()].find(name => name.endsWith('.json'));
  const csvName = [...d.downloads.keys()].find(name => name.endsWith('.csv'));
  assert.ok(jsonName, 'JSON export must initiate a download');
  assert.ok(csvName, 'CSV export must initiate a download');
  assert.match(jsonName, /^olmon-history-\d{8}-\d{6}-\d{3}\.json$/);
  assert.match(csvName, /^olmon-history-\d{8}-\d{6}-\d{3}\.csv$/);
  assert.deepEqual(JSON.parse(d.downloads.get(jsonName)).samples, [corrected]);
  const [, row] = d.downloads.get(csvName).split('\n');
  assert.deepEqual(row.split(','), [
    new Date(wall_ms).toISOString(), '23', 'observed', '80', 'reconstructed', '12.5', 'carried_forward'
  ]);
});

test('LOCF hides throughput only, corrections replace history and unknown stays a gap', () => {
  const d = dashboard();
  const wall_ms = Date.now();
  const held = {wall_ms, generation: 12, generation_quality: 'carried_forward',
    prefill: null, prefill_quality: 'unknown', context: 8, context_quality: 'carried_forward'};
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [held]});
  assert.equal(d.elements.get('locfBtn').textContent, 'LOCF On · 1 shown');
  d.elements.get('locfBtn').listeners.click();
  assert.equal(d.elements.get('locfBtn').textContent, 'LOCF Off · 1 hidden');
  assert.equal(latestSeries(d.charts[0])[1].data[0].value[1], null);
  assert.equal(latestSeries(d.charts[2])[1].data[0].value[1], 8);
  assert.equal(latestSeries(d.charts[2])[1].data[0].symbol, 'circle',
    'An isolated retained context sample must remain visible');
  assert.equal(latestSeries(d.charts[1])[0].data[0].value[1], null);
  const corrected = {...held, prefill: 25, prefill_quality: 'reconstructed'};
  send(d.sockets[0], {type: 'tick', snapshot: snapshot(), corrections: [corrected]});
  assert.equal(latestSeries(d.charts[1])[2].data.length, 1);
  assert.equal(latestSeries(d.charts[1])[2].data[0].value[1], 25);
  send(d.sockets[0], {type: 'tick', snapshot: snapshot(),
    corrections: [{...corrected, generation_quality: 'observed'}]});
  assert.equal(d.elements.get('locfBtn').textContent, 'LOCF Off · 0 held');
  send(d.sockets[0], {type: 'tick', snapshot: snapshot(),
    appended: {...held, wall_ms: wall_ms + 1, generation: 0, generation_quality: 'zero',
      prefill: 120, prefill_quality: 'observed', context: 9, context_quality: 'observed'}});
  assert.equal(latestSeries(d.charts[0])[0].data[1].value[1], 0);
  assert.equal(latestSeries(d.charts[0])[0].data[1].q, 'zero');
  assert.equal(latestSeries(d.charts[1])[0].data[1].value[1], 120);
  assert.equal(latestSeries(d.charts[1])[0].data[1].q, 'observed');
  assert.equal(latestSeries(d.charts[2])[0].data[1].value[1], 9);
  assert.equal(latestSeries(d.charts[2])[0].data[1].q, 'observed');
});

test('Compact is the default and Detailed survives reload alongside existing preferences', () => {
  const prefs = new Map([['olmon.prefs', JSON.stringify({locf: false})]]);
  const first = dashboard(prefs);
  assert.equal(first.elements.get('compactBtn').attributes['aria-pressed'], 'true');
  first.elements.get('detailedBtn').listeners.click();
  const reloaded = dashboard(prefs);
  assert.equal(reloaded.elements.get('detailedBtn').attributes['aria-pressed'], 'true');
  assert.equal(reloaded.elements.get('locfBtn').attributes['aria-pressed'], 'false');
});

test('Both display modes identify resource telemetry by monitor hostname rather than server endpoint', () => {
  for (const displayMode of ['compact', 'detailed']) {
    const d = dashboard(new Map([['olmon.prefs', JSON.stringify({displayMode})]]));
    const s = snapshot();
    s.host.hostname = 'liberator';
    s.host.endpoint = 'http://zen:8080';
    s.resources = [
      {label: 'CPU', value: 12.5},
      {label: 'System RAM', value: 42},
      {label: 'GPU VRAM', value: 67}
    ];
    send(d.sockets[0], {type: 'init', snapshot: s, history: []});
    assert.equal(d.elements.get('resourcesTitle').textContent, 'Monitor host resources (liberator)');
    for (const {label, value} of s.resources) {
      assert.ok(d.elements.get('resourcesHeadline').innerHTML.includes(label + ' ' + value.toFixed(1) + '%'));
      assert.ok(d.elements.get('resources').innerHTML.includes(value.toFixed(1) + '%'));
    }
    // Hostnames remain literal text, including long names and HTML-like input.
    s.host.hostname = 'monitor-'.repeat(32) + '<host>';
    send(d.sockets[0], {type: 'tick', snapshot: s});
    assert.equal(d.elements.get('resourcesTitle').textContent,
      'Monitor host resources (' + s.host.hostname + ')');
    delete s.host.hostname;
    send(d.sockets[0], {type: 'tick', snapshot: s});
    assert.equal(d.elements.get('resourcesTitle').textContent, 'Monitor host resources');
  }
});

test('Resource summary explains local CPU, RAM and GPU semantics before telemetry arrives', () => {
  const html = fs.readFileSync(path.join(__dirname, '../src/olmon/web/static/index.html'), 'utf8');
  assert.match(html, /title="CPU, system RAM and GPU statistics are collected on the machine running the monitor, not on the remote inference server\."/);
});


test('Side by side persists independently of Compact and can be switched off', () => {
  const prefs = new Map();
  const first = dashboard(prefs);
  assert.equal(first.elements.get('layoutBtn').attributes['aria-pressed'], 'false');
  first.elements.get('layoutBtn').listeners.click();
  const reloaded = dashboard(prefs);
  assert.equal(reloaded.elements.get('layoutBtn').attributes['aria-pressed'], 'true');
  assert.equal(reloaded.elements.get('compactBtn').attributes['aria-pressed'], 'true');
  reloaded.elements.get('layoutBtn').listeners.click();
  assert.equal(dashboard(prefs).elements.get('layoutBtn').attributes['aria-pressed'], 'false');
});

test('A shared navigator and all metrics use identical date bounds through gestures and live updates', () => {
  const d = dashboard();
  const now = Date.now();
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [
    {wall_ms: now - 3_600_000, generation: 32, generation_quality: 'observed'},
    {wall_ms: now - 10_000, prefill: 28, prefill_quality: 'reconstructed'},
    {wall_ms: now, context: 3, context_quality: 'observed'}
  ]});
  function checkWindow(start, end) {
    for (const chart of d.charts) {
      const zoom = chart.getOption().dataZoom[0];
      assert.equal(zoom.startValue, start, chart.id);
      assert.equal(zoom.endValue, end, chart.id);
    }
  }
  const slider = d.charts.find(c => c.getOption().dataZoom[0].type === 'slider');
  assert.equal(d.charts.filter(c => c.getOption().dataZoom[0].type === 'slider').length, 1);
  assert.equal(slider.id, 'historyNavigator');
  checkWindow(now - 900_000, now);
  const id = slider.getOption().dataZoom[0].id;
  for (const [chart, offset] of [[slider, 300_000], [d.charts[1], 200_000]]) {
    chart.dispatchAction({type: 'dataZoom', dataZoomId: id, startValue: now - offset, endValue: now - 1000});
    checkWindow(now - offset, now - 1000);
  }
  assert.equal(d.elements.get('liveBtn').attributes['aria-pressed'], 'false');
  send(d.sockets[0], {type: 'tick', snapshot: snapshot(), appended: {wall_ms: now + 1000}});
  checkWindow(now - 200_000, now - 1000);

  d.elements.get('liveBtn').listeners.click();
  checkWindow(now + 1000 - 900_000, now + 1000);
  d.elements.get('pauseBtn').listeners.click();
  send(d.sockets[0], {type: 'tick', snapshot: snapshot(), appended: {wall_ms: now + 2000}});
  checkWindow(now + 1000 - 900_000, now + 1000);
  d.elements.get('pauseBtn').listeners.click();
  checkWindow(now + 2000 - 900_000, now + 2000);
});

test('Dark tooltips retain series colours, non-null values and measurement quality', () => {
  const d = dashboard();
  for (const chart of d.charts.slice(0, 3)) {
    const {tooltip, series} = chart.options[0];
    assert.equal(tooltip.backgroundColor, '#16263d');
    assert.equal(tooltip.textStyle.color, '#e0e8f3');
    const label = tooltip.axisPointer.label;
    assert.equal(label.backgroundColor, tooltip.backgroundColor);
    assert.equal(label.color, tooltip.textStyle.color);
    assert.equal(label.borderColor, tooltip.borderColor);
    const quality = ['observed', 'carried_forward', 'reconstructed'];
    const time = Date.now();
    const rendered = tooltip.formatter(series.map((entry, index) => ({
      axisValue: time, color: entry.itemStyle.color, seriesName: entry.name,
      value: [time, index], data: {q: quality[index]}
    })).concat([{value: [time, null], seriesName: 'Missing'}]));
    assert.match(rendered, /0\.00/);
    assert.doesNotMatch(rendered, /Missing/);
    series.forEach((entry, index) => {
      assert.ok(rendered.includes(entry.itemStyle.color));
      assert.ok(rendered.includes(entry.name));
      assert.ok(rendered.includes(quality[index]));
    });
  }
});

test('Export filenames follow the olmon-history-YYYYMMDD-HHMMSS-mmm convention per format', () => {
  const d = dashboard();
  const when = new Date(2026, 11, 23, 19, 24, 15, 967); // 23-Dec-2026 19:24:15.967 local
  assert.equal(d.buildExportFilename('csv', when), 'olmon-history-20261223-192415-967.csv');
  assert.equal(d.buildExportFilename('json', when), 'olmon-history-20261223-192415-967.json');
});

test('Consecutive exports yield distinct, chronologically sortable filenames', () => {
  const d = dashboard();
  const first = new Date(2026, 0, 5, 0, 7, 9, 4);  // 05-Jan-2026 00:07:09.004
  const second = new Date(2026, 0, 5, 0, 7, 9, 5); // one millisecond later
  const a = d.buildExportFilename('csv', first);
  const b = d.buildExportFilename('csv', second);
  assert.match(a, /^olmon-history-20260105-000709-004\.csv$/,
    'Single-digit month, hour, minute, second and milliseconds must be zero-padded');
  assert.notEqual(a, b, 'Exports one millisecond apart must not collide');
  assert.ok(a < b, 'Filenames must sort chronologically for a single client');
});

test('CSV export initiates a download and opens the acknowledgement dialog with its details', () => {
  const d = dashboard();
  const now = Date.now();
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [
    {wall_ms: now - 1000, generation: 10, generation_quality: 'observed', prefill: 20, prefill_quality: 'observed', context: 50, context_quality: 'observed'},
    {wall_ms: now, generation: 12, generation_quality: 'observed', prefill: null, prefill_quality: 'unknown', context: 51, context_quality: 'observed'}
  ]});
  d.elements.get('csvBtn').listeners.click();

  const dialog = d.elements.get('exportDialog');
  assert.equal(dialog.hidden, false, 'The acknowledgement dialog must be shown after download initiation');
  const filename = d.elements.get('exportFilename').value;
  assert.match(filename, /^olmon-history-\d{8}-\d{6}-\d{3}\.csv$/);
  assert.equal(d.elements.get('exportFormat').textContent, 'CSV');
  assert.match(d.elements.get('exportRange').textContent, /^\d+(m|h|s)$/);
  assert.equal(d.elements.get('exportSamples').textContent, '2', 'Both in-window samples must be reported');
  assert.ok(d.elements.get('exportCreatedAt').textContent.length > 0, 'Export creation time must be shown');
  assert.equal(d.elements.get('exportLocation').textContent, "Your browser's configured download location.");
  assert.match(d.elements.get('exportStatus').textContent, /Download started/i);
  assert.ok(d.downloads.has(filename), 'The browser download must use the shown filename');
});

test('The suggested filename can be copied to the clipboard', async () => {
  const d = dashboard();
  const now = Date.now();
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [
    {wall_ms: now, generation: 1, generation_quality: 'observed', context: 10, context_quality: 'observed'}
  ]});
  d.elements.get('jsonBtn').listeners.click();
  const filename = d.elements.get('exportFilename').value;
  assert.match(filename, /^olmon-history-\d{8}-\d{6}-\d{3}\.json$/);
  assert.equal(d.elements.get('exportFormat').textContent, 'JSON');

  await d.elements.get('exportCopyBtn').listeners.click();
  assert.ok(d.downloads.has(filename));
  assert.deepEqual(d.clipboardCalls, [filename], 'Copy must place exactly the shown filename on the clipboard');
  assert.match(d.elements.get('exportCopyBtn').textContent, /Copied/);
});

test('Without the Clipboard API the browser can copy the selected CSV filename', async () => {
  const d = dashboard();
  delete d.navigator.clipboard;
  const field = d.elements.get('exportFilename');
  let copied;
  d.document.execCommand = command => {
    if (command !== 'copy') return false;
    copied = field.selected;
    return true;
  };
  d.elements.get('csvBtn').listeners.click();
  await d.elements.get('exportCopyBtn').listeners.click();
  assert.ok(d.downloads.has(copied));
  assert.equal(copied, field.value);
  assert.match(d.elements.get('exportCopyBtn').textContent, /Copied/);
});

for (const failure of ['unavailable', 'denied', 'throws']) {
  test('Manual copy remains available for clipboard failure mode ' + failure, async () => {
    const d = dashboard();
    if (failure === 'unavailable') delete d.navigator.clipboard;
    if (failure === 'denied') {
      d.navigator.clipboard.writeText = async () => { throw new Error('NotAllowedError'); };
      d.document.execCommand = () => false;
    }
    if (failure === 'throws') {
      d.navigator.clipboard.writeText = () => { throw new Error('Blocked'); };
      d.document.execCommand = () => { throw new Error('Unsupported'); };
    }
    d.elements.get('jsonBtn').listeners.click();
    const field = d.elements.get('exportFilename');
    const button = d.elements.get('exportCopyBtn');
    const status = d.elements.get('exportCopyStatus');
    await button.listeners.click();
    assert.ok(field.focused);
    assert.equal(field.selected, [...d.downloads.keys()][0]);
    assert.doesNotMatch(button.textContent, /Copied/);
    assert.match(status.textContent, /Ctrl\+C.*⌘C.*touch and hold/);
    assert.equal(button.disabled, false);
    d.dispatchKeydown('Escape');
    d.elements.get('csvBtn').listeners.click();
    assert.equal(status.textContent, '');
  });
}

test('A delayed clipboard rejection cannot select a subsequent export', async () => {
  const d = dashboard();
  let rejectWrite;
  d.navigator.clipboard.writeText = () => new Promise((resolve, reject) => { rejectWrite = reject; });
  d.elements.get('csvBtn').listeners.click();
  const button = d.elements.get('exportCopyBtn');
  const pending = button.listeners.click();
  d.dispatchKeydown('Escape');
  d.elements.get('jsonBtn').listeners.click();
  rejectWrite(new Error('Denied'));
  await pending;
  assert.equal(button.disabled, false);
  assert.equal(d.elements.get('exportCopyStatus').textContent, '');
  assert.equal(d.elements.get('exportFilename').selected, undefined);
});

test('The acknowledgement dialog is dismissed by the OK button and by Escape', () => {
  const d = dashboard();
  const now = Date.now();
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [
    {wall_ms: now, generation: 1, generation_quality: 'observed', context: 10, context_quality: 'observed'}
  ]});

  d.elements.get('csvBtn').listeners.click();
  assert.equal(d.elements.get('exportDialog').hidden, false);
  d.elements.get('exportOkBtn').listeners.click();
  assert.equal(d.elements.get('exportDialog').hidden, true, 'OK must dismiss the dialog');

  d.elements.get('csvBtn').listeners.click();
  assert.equal(d.elements.get('exportDialog').hidden, false);
  d.dispatchKeydown('Escape');
  assert.equal(d.elements.get('exportDialog').hidden, true, 'Escape must dismiss the dialog');

  d.dispatchKeydown('Escape'); // no-op once already dismissed
  assert.equal(d.elements.get('exportDialog').hidden, true);
});

test('Capacity display keeps advertised and runtime capacities distinct', () => {
  const d = dashboard();
  const gufo = {context_runtime_label: 'runtime'};
  const model = (advertised, runtime, sessions) => ({
    context_length: advertised, context_capacity_runtime: runtime,
    context_sessions: sessions});
  assert.equal(d.capacityText(model(1048576, 1048576, 1), gufo),
    '1,048,576 advertised · 1,048,576 runtime tokens (1 session)');
  assert.equal(d.capacityText(model(1048576, 200000, 3), gufo),
    '1,048,576 advertised · 200,000 runtime tokens (3 sessions)');
  // An unknown runtime capacity stays unknown; the advertised value is
  // never presented as effective.
  assert.equal(d.capacityText(model(1048576, null, null), gufo),
    '1,048,576 advertised · runtime N/A');
  // Without a runtime label (OlMon) the single advertised value shows.
  assert.equal(d.capacityText(model(1048576, 200000, 3), {}), '1,048,576');
  assert.equal(d.capacityText(model(null, null, null), {}), 'N/A');
});

test('Context used shows the percentage when the token estimate is unknown', () => {
  const d = dashboard();
  assert.match(d.contextUsed({context_used: null, context_percent: 25}),
    /25\.00%.*tokens unknown/);
  assert.equal(d.contextUsed({context_used: null, context_percent: null}),
    'Unknown');
  assert.match(d.contextUsed({context_used: 50000, context_percent: 25}),
    /~<\/abbr>50,000 \(25\.00%\)/);
});

test('Model headline falls back to the advertised value without identity', () => {
  const d = dashboard();
  const snap = snapshot();
  snap.models = [{name: 'qwen', context_length: 1048576, context_used: 50000,
    context_percent: 25, context_quality: 'calculated',
    context_capacity_runtime: 200000, context_sessions: 1}];
  send(d.sockets[0], {type: 'init', snapshot: snap, history: []});
  const headline = d.elements.get('modelHeadline').innerHTML;
  // The sandbox never fetches an identity, so the OlMon fallback format
  // (advertised value only) applies.
  assert.match(headline, /Context capacity 1,048,576/);
  assert.match(d.elements.get('models').innerHTML, /<td[^>]*>1,048,576<\/td>/);
});

test('Fresh calculated context stays solid and exports its provenance', () => {
  const d = dashboard();
  const now = Date.now();
  const fresh = {wall_ms: now - 1000, generation: 0, generation_quality: 'zero',
    prefill: 300, prefill_quality: 'observed', context: 23, context_quality: 'calculated'};
  const held = {...fresh, wall_ms: now, context_quality: 'carried_forward'};
  const snap = snapshot();
  snap.models = [{name: 'zen', context_length: 153600, context_used: 35328,
    context_percent: 23, context_quality: 'estimated'}];
  send(d.sockets[0], {type: 'init', snapshot: snap, history: [fresh, held]});
  const ctx = d.charts.find(c => c.id === 'contextChart');
  const base = ctx.options.find(o => o.series?.some(s => s.lineStyle));
  const solidIndex = base.series.findIndex(s => s.lineStyle.type === 'solid');
  const dashedIndex = base.series.findIndex(s => Array.isArray(s.lineStyle.type));
  const series = latestSeries(ctx);
  assert.equal(series[solidIndex].data.find(p => p.value[1] !== null).q, 'calculated');
  assert.equal(series[dashedIndex].data.find(p => p.value[1] !== null).q, 'carried_forward');
  const formatter = ctx.options.find(o => o.tooltip?.formatter).tooltip.formatter;
  assert.match(formatter([{axisValue: now, value: [now, 23], data: {q: 'calculated'},
    color: '#58a6ff', seriesName: 'Estimated context'}]), /calculated.*fresh telemetry-derived estimate/);
  d.elements.get('jsonBtn').listeners.click();
  d.elements.get('csvBtn').listeners.click();
  const json = [...d.downloads].find(([name]) => name.endsWith('.json'))[1];
  const csv = [...d.downloads].find(([name]) => name.endsWith('.csv'))[1];
  assert.equal(JSON.parse(json).samples[0].context_quality, 'calculated');
  assert.match(csv, /,23,calculated/);
  assert.match(csv, /,23,carried_forward/);
});

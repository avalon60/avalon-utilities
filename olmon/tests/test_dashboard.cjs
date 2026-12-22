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
  const charts = [];
  const timers = [];
  const sockets = [];
  class Socket {
    constructor() { sockets.push(this); }
    close() { this.onclose(); }
  }
  const sandbox = {
    document: {readyState: 'complete', getElementById: id => elements.get(id),
      querySelectorAll: () => []},
    window: {addEventListener() {}, setInterval() {}, setTimeout: fn => timers.push(fn)},
    localStorage: {getItem: key => prefs.get(key), setItem: (key, value) => prefs.set(key, value)},
    location: {protocol: 'http:', host: 'localhost'},
    ResizeObserver: class {observe() {}}, WebSocket: Socket, console,
    echarts: {connect() {}, init(element) {
      assert.ok(element, 'Every chart must have an existing DOM target');
      const chart = {id: element.id, options: [], setOption(option) {this.options.push(option);},
        on() {}, resize() {}, getOption() {return {dataZoom: [{}]};}};
      charts.push(chart); return chart;
    }}
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../src/olmon/web/static/js/dashboard.js'), 'utf8'), sandbox);
  return {elements, charts, timers, sockets};
}

function snapshot() {
  return {host: {online: false, activity: 'idle', refresh_interval: 1},
    models: [], requests: [], resources: [], last_update_ms: Date.now()};
}
function send(socket, data) { socket.onmessage({data: JSON.stringify(data)}); }
function latestSeries(chart) { return chart.options.filter(o => o.series).at(-1).series; }

test('startup initialises all charts and reports stream independently of Ollama', () => {
  const d = dashboard();
  assert.equal(d.charts.length, 3);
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

test('LOCF hides throughput only, corrections replace history and unknown stays a gap', () => {
  const d = dashboard();
  const wall_ms = Date.now();
  const held = {wall_ms, generation: 12, generation_quality: 'carried_forward',
    prefill: null, prefill_quality: 'unknown', context: 8, context_quality: 'carried_forward'};
  send(d.sockets[0], {type: 'init', snapshot: snapshot(), history: [held]});
  d.elements.get('locfBtn').listeners.click();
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

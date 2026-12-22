/* OLMON dashboard: consume the shared telemetry stream and render it.
 * Dark, responsive, offline (bundled ECharts). Vanilla JavaScript only.
 */
// Author: clive
// Date: 2026-12-22
// Description: Render live telemetry and linked history charts in the browser.
// Codex-assisted generated/modified.
// Codex SDK reviewability guardrails followed.
(function () {
  'use strict';

  const COLORS = {
    green: '#3fb950', greenDim: '#2a6e3a',
    amber: '#e3b341', amberDim: '#8a6d1f',
    purple: '#bc8cff', blue: '#58a6ff', blueDim: '#2d5a86',
    red: '#f85149', muted: '#8b949e', text: '#c9d1d9'
  };

  const state = {
    ws: null,
    snapshot: null,
    history: new Map(),   // wall_ms -> sample
    rangeSec: 900,
    locf: true,
    legend: true,
    displayMode: 'compact',
    adaptiveCtx: true,
    live: true,
    paused: false,
    reconnectDelay: 1000
  };

  const el = {
    online: document.getElementById('online'),
    activity: document.getElementById('activity'),
    freshness: document.getElementById('freshness'),
    ws: document.getElementById('ws'),
    overview: document.getElementById('overview'),
    models: document.getElementById('models'),
    inference: document.getElementById('inference'),
    prefill: document.getElementById('prefill'),
    resources: document.getElementById('resources'),
    footnote: document.getElementById('footnote')
  };

  // --- persistence of display preferences (browser-local) ---
  const PREFS_KEY = 'olmon.prefs';
  function loadPrefs() {
    try {
      const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
      if ([300, 900, 3600, 21600, 86400].includes(p.rangeSec)) state.rangeSec = p.rangeSec;
      if (typeof p.locf === 'boolean') state.locf = p.locf;
      if (p.displayMode === 'compact' || p.displayMode === 'detailed') state.displayMode = p.displayMode;
      if (typeof p.legend === 'boolean') state.legend = p.legend;
      if (typeof p.adaptiveCtx === 'boolean') state.adaptiveCtx = p.adaptiveCtx;
    } catch (e) { /* ignore malformed prefs */ }
  }
  function savePrefs() {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify({
        rangeSec: state.rangeSec, locf: state.locf, legend: state.legend,
        adaptiveCtx: state.adaptiveCtx, displayMode: state.displayMode
      }));
    } catch (e) { /* storage may be unavailable */ }
  }

  // --- small formatting helpers ---
  function fmtRate(v) { return (v === null || v === undefined) ? 'N/A' : v.toFixed(1) + ' t/s'; }
  function fmtNum(v) { return (v === null || v === undefined) ? 'N/A' : Number(v).toLocaleString(); }
  function fmtSize(b) {
    if (b === null || b === undefined) return 'N/A';
    const u = ['B', 'KiB', 'MiB', 'GiB', 'TiB']; let i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return b.toFixed(1) + ' ' + u[i];
  }
  function fmtAgo(ms) {
    if (!ms) return 'N/A';
    const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
    if (s < 60) return s + 's ago';
    if (s < 3600) return Math.floor(s / 60) + 'm ago';
    return Math.floor(s / 3600) + 'h ago';
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }
  function qualityTag(q) {
    const map = { carried_forward: 'held', reconstructed: 'reconstructed', retained: 'retained' };
    const cls = map[q] || '';
    const label = { carried_forward: 'LOCF', reconstructed: 'Reconstructed' }[q] || '';
    return label ? '<span class="tag ' + cls + '">' + label + '</span>' : '';
  }

  // --- panel rendering (presentation only; data comes from the stream) ---
  function kv(pairs) {
    return '<div class="kv">' + pairs.filter(p => p[0])
      .map(p => '<div class="k">' + esc(p[0]) + '</div><div class="v">' + p[1] + '</div>').join('') + '</div>';
  }

  function renderOverview() {
    const h = state.snapshot && state.snapshot.host;
    if (!h) { el.overview.innerHTML = '<h2>Service overview</h2><div class="empty">No data yet</div>'; return; }
    const pairs = [
      ['Monitor host', esc(h.hostname)],
      ['Ollama endpoint', esc(h.endpoint)],
      ['Ollama version', esc(h.version)],
      ['Status', (h.online ? 'ONLINE' : 'OFFLINE')],
      ['Activity', esc(h.activity)],
      ['Journal', esc(h.journal_status)],
      ['Refresh interval', h.refresh_interval + 's'],
      ['Sample', String(h.sample)]
    ];
    el.overview.innerHTML = '<h2>Service overview</h2>' + kv(pairs);
  }

  function renderHeadline(id, items, emptyText) {
    document.getElementById(id).innerHTML = items.length
      ? items.map(item => '<span class="headline-item">' + item + '</span>').join('')
      : esc(emptyText);
  }

  function contextUsed(model) {
    return (model.context_used == null ? 'Unknown' : '~' + fmtNum(model.context_used)) +
      (model.context_percent == null ? '' : ' (' + model.context_percent.toFixed(2) + '%)') +
      (model.context_quality === 'retained' ? ' <span class="tag retained">retained</span>' : '');
  }

  function renderModels() {
    const models = (state.snapshot && state.snapshot.models) || [];
    const capacity = m => m.context_length ? fmtNum(m.context_length) : 'N/A';
    renderHeadline('modelHeadline', models.map(m =>
      '<strong class="model-name">' + esc(m.name) + '</strong> · Context capacity ' +
      capacity(m) + ' · Used ' + contextUsed(m)), 'No model loaded');
    if (!models.length) {
      el.models.innerHTML = '<h2>Loaded models</h2><div class="empty">No model loaded</div>';
      return;
    }
    el.models.innerHTML = '<h2>Loaded models</h2>' + table(
      ['Model', 'Quantisation', 'Loaded', 'Allocation', 'Context capacity', 'Context used', 'Keep-alive'],
      models.map(m => [
        esc(m.name), esc(m.quantization), fmtSize(m.size), esc(m.allocation || 'N/A'),
        capacity(m), contextUsed(m), esc(m.keep_alive)
      ]));
  }

  function table(headers, rows) {
    return '<div class="table-scroll"><table><thead><tr>' +
      headers.map(h => '<th scope="col">' + esc(h) + '</th>').join('') +
      '</tr></thead><tbody>' + rows.map(row => '<tr>' +
        row.map(v => '<td>' + v + '</td>').join('') + '</tr>').join('') +
      '</tbody></table></div>';
  }

  function renderRequests(reqs) {
    renderHeadline('inferenceHeadline', reqs.map(r =>
      esc(r.label || r.state) + ' · ' + fmtRate(r.current)), 'Waiting for generation');
    if (!reqs.length) {
      el.inference.innerHTML = '<div class="empty">Waiting for a generation request in the Ollama journal.</div>';
      return;
    }
    el.inference.innerHTML = table(
      ['Runner / Slot / Task', 'State', 'Current', '60s observed', 'Request average', 'Peak', 'Tokens', 'Duration', 'Last generation'],
      reqs.map(r => [esc(r.runner) + ' / ' + esc(r.slot) + ' / ' + esc(r.task),
        esc(r.state) + ' (' + esc(r.label) + ')', fmtRate(r.current), fmtRate(r.rolling),
        fmtRate(r.average), fmtRate(r.peak), fmtNum(r.tokens), esc(r.duration || 'N/A'), esc(r.last_age || 'N/A')]));
  }

  function renderPrefill() {
    const reqs = (state.snapshot && state.snapshot.requests) || [];
    renderHeadline('prefillHeadline', reqs.map(r =>
      'Live est. ' + fmtRate(r.prefill_live) + ' · Reported avg ' + fmtRate(r.prefill_reported)),
      'Waiting for prefill');
    let html = reqs.length ? '' : '<div class="empty">Waiting for a request</div>';
    for (const r of reqs) {
      html += '<div class="model-block">' + kv([
        ['Live est.', fmtRate(r.prefill_live)],
        ['Reported avg', fmtRate(r.prefill_reported)],
        ['Peak observed', fmtRate(r.prefill_peak)],
        ['Evaluated', fmtNum(r.prompt_tokens)],
        ['Prefill time', (r.prompt_seconds !== null && r.prompt_seconds !== undefined) ? r.prompt_seconds.toFixed(2) + 's' : 'N/A'],
        ['Prompt position', fmtNum(r.prompt_position)],
        ['Attribution', esc(r.attribution)]
      ]) + '</div>';
    }
    el.prefill.innerHTML = html;
  }

  function renderResources() {
    const res = (state.snapshot && state.snapshot.resources) || [];
    const format = r => r.value == null ? 'N/A' : r.value.toFixed(1) + '%';
    renderHeadline('resourcesHeadline', res.map(r => esc(r.label) + ' ' + format(r)),
      'Resource data unavailable');
    let html = res.length ? '' : '<div class="empty">Resource data unavailable</div>';
    for (const r of res) {
      const val = format(r);
      const cls = r.value !== null && r.value !== undefined ? (r.value >= 95 ? 'crit' : r.value >= 80 ? 'warn' : '') : '';
      const fill = (r.value === null || r.value === undefined) ? '' :
        '<div class="meter-track"><div class="meter-fill ' + cls + '" style="width:' + Math.min(100, Math.max(0, r.value)).toFixed(1) + '%"></div></div>';
      html += '<div class="meter-row"><div class="meter-label">' + esc(r.label) + '</div>' + fill +
        '<div class="meter-val">' + val + (r.detail ? '  ' + esc(r.detail) : '') + '</div></div>';
    }
    el.resources.innerHTML = html;
    el.footnote.textContent = (state.snapshot && state.snapshot.shared_ram_warning) || '';
  }

  function renderPanels() {
    if (!state.snapshot) return;
    renderOverview();
    renderModels();
    renderRequests(state.snapshot.requests);
    renderPrefill();
    renderResources();
    renderStatus();
  }

  function renderStatus() {
    const h = state.snapshot.host;
    el.online.textContent = h.online ? 'ONLINE' : 'OFFLINE';
    el.online.className = 'pill ' + (h.online ? 'online' : 'offline');
    el.activity.textContent = h.activity;
    if (state.snapshot.last_update_ms) {
      const age = Date.now() - state.snapshot.last_update_ms;
      el.freshness.textContent = 'updated ' + Math.round(age / 1000) + 's ago';
      el.freshness.className = 'pill' + (age > state.snapshot.host.refresh_interval * 2000 ? ' stale' : '');
    }
  }

  // --- history + charts ---
  let charts = {};
  let _settingWindow = false;

  function sortedSamples() {
    const arr = Array.from(state.history.values());
    arr.sort((a, b) => a.wall_ms - b.wall_ms);
    return arr;
  }

  const SERIES_SPECS = {
    gen: [
      { name: 'Observed generation', color: COLORS.green, q: ['observed', 'zero', 'calculated'], width: 2 },
      { name: 'Generation (LOCF)', color: COLORS.greenDim, q: ['carried_forward'], dash: [4, 3] }
    ],
    prefill: [
      { name: 'Observed prefill', color: COLORS.amber, q: ['observed', 'zero', 'calculated'], width: 2 },
      { name: 'Prefill (LOCF)', color: COLORS.amberDim, q: ['carried_forward'], dash: [4, 3] },
      { name: 'Reconstructed prefill', color: COLORS.purple, q: ['reconstructed'], dash: [2, 2] }
    ],
    ctx: [
      { name: 'Context estimate', color: COLORS.blue, q: ['observed'], width: 2 },
      { name: 'Context (LOCF)', color: COLORS.blueDim, q: ['carried_forward'], dash: [4, 3] }
    ]
  };
  const VALUE_KEY = { gen: 'generation', prefill: 'prefill', ctx: 'context' };
  const MAX_RENDER_POINTS = 6000;

  function seriesData(chartKey) {
    let samples = sortedSamples();
    if (samples.length > MAX_RENDER_POINTS) samples = samples.slice(-MAX_RENDER_POINTS);
    const key = VALUE_KEY[chartKey];
    const locfAffected = chartKey === 'gen' || chartKey === 'prefill';
    return SERIES_SPECS[chartKey].map(spec => {
      const isLocfSeries = spec.q.indexOf('carried_forward') !== -1;
      const hidden = isLocfSeries && locfAffected && !state.locf;
      const data = samples.map(s => {
        const q = s[key + '_quality'];
        const v = s[key];
        if (!hidden && spec.q.indexOf(q) !== -1 && v !== null && v !== undefined) {
          return { value: [s.wall_ms, v], q: q, symbol: 'circle' };
        }
        return { value: [s.wall_ms, null] };
      });
      return data;
    });
  }

  function contextAxis() {
    if (!state.adaptiveCtx) return { min: 0, max: 100 };
    const vals = [];
    for (const s of state.history.values()) {
      if (s.context !== null && s.context !== undefined && s.context_quality !== 'carried_forward') vals.push(s.context);
    }
    if (!vals.length) {
      for (const s of state.history.values()) if (s.context !== null && s.context !== undefined) vals.push(s.context);
    }
    if (!vals.length) return { min: 0, max: 100 };
    let lo = Math.max(0, Math.floor(Math.min.apply(null, vals) * 10) / 10);
    let hi = Math.min(100, Math.ceil(Math.max.apply(null, vals) * 10) / 10);
    if (hi - lo < 0.2) { hi = Math.min(100, lo + 0.2); lo = Math.max(0, hi - 0.2); }
    return { min: lo, max: hi };
  }

  function baseOption(chartKey) {
    const isCtx = chartKey === 'ctx';
    const axis = isCtx ? contextAxis() : { min: 0 };
    const specs = SERIES_SPECS[chartKey];
    const series = specs.map((spec, i) => ({
      name: spec.name, type: isCtx ? 'line' : 'bar', data: [],
      showSymbol: true, symbol: 'circle', symbolSize: 4,
      barGap: '-100%', barMaxWidth: 12, barMinHeight: 1,
      connectNulls: false,
      lineStyle: { color: spec.color, width: spec.width || 1, type: spec.dash ? spec.dash : 'solid' },
      itemStyle: { color: spec.color }
    }));
    return {
      animation: false,
      series: series,
      grid: { left: 56, right: 24, top: 25, bottom: 52 },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'cross' },
        formatter: function (params) {
          if (!params || !params.length) return '';
          const t = new Date(params[0].axisValue);
          let out = t.toLocaleString() + '<br/>';
          for (const p of params) {
            if (p.value && p.value[1] !== null && p.value[1] !== undefined) {
              const unit = isCtx ? '%' : ' t/s';
              out += '<span style="color:' + p.color + '">●</span> ' + p.seriesName + ': ' +
                Number(p.value[1]).toFixed(2) + unit +
                (p.data && p.data.q ? ' <span style="color:#8b949e">(' + p.data.q + ')</span>' : '') + '<br/>';
            }
          }
          return out || t.toLocaleString();
        }
      },
      legend: { type: 'scroll', top: 0, left: 50, right: 24, textStyle: { color: COLORS.text, fontSize: 12 }, show: state.legend },
      xAxis: { type: 'time', axisLabel: { color: COLORS.muted }, axisLine: { lineStyle: { color: COLORS.muted } } },
      yAxis: Object.assign({
        type: 'value', splitNumber: 4,
        axisLabel: { color: COLORS.muted }, splitLine: { lineStyle: { color: '#222831' } }
      }, axis),
      dataZoom: [
        { type: 'inside', xAxisIndex: 0, filterMode: 'none' },
        { type: 'slider', xAxisIndex: 0, height: 18, bottom: 5, filterMode: 'none',
          textStyle: { color: COLORS.muted }, borderColor: COLORS.muted }
      ]
    };
  }

  function initCharts() {
    ['gen', 'prefill', 'ctx'].forEach(key => {
      const dom = document.getElementById({gen: 'genChart', prefill: 'prefillChart', ctx: 'contextChart'}[key]);
      const chart = echarts.init(dom, 'dark');
      chart.setOption(baseOption(key));
      chart.on('datazoom', function () {
        if (!_settingWindow) { state.live = false; syncLiveBtn(); }
      });
      charts[key] = chart;
      new ResizeObserver(() => {
        if (dom.clientWidth && dom.clientHeight) chart.resize();
      }).observe(dom);
    });
    if (typeof echarts.connect === 'function') {
      echarts.connect([charts.gen, charts.prefill, charts.ctx]);
    }
    syncChartLayout();
  }

  function syncChartLayout() {
    const wraps = [...document.querySelectorAll('.chart-wrap')];
    const openCharts = wraps.filter(wrap => wrap.open);
    const lastOpen = openCharts[openCharts.length - 1];
    for (const wrap of wraps) {
      wrap.classList.toggle('time-axis', wrap === lastOpen);
      if (!wrap.open) continue;
      const chart = echarts.getInstanceByDom(wrap.querySelector('.chart'));
      if (!chart) continue;
      const showTime = wrap === lastOpen || wrap.classList.contains('expanded');
      // Merge display settings only, preserving the selected dataZoom window.
      chart.setOption({
        grid: { top: state.legend ? 25 : 10, bottom: showTime ? 52 : 12 },
        xAxis: { axisLabel: { show: showTime }, axisTick: { show: showTime } },
        dataZoom: [{}, { show: showTime }]
      });
    }
  }

  function updateCharts() {
    if (!charts.gen || !charts.prefill || !charts.ctx) return;
    ['gen', 'prefill', 'ctx'].forEach(key => {
      const data = seriesData(key);
      charts[key].setOption({ series: data.map((d, i) => ({ data: d })) });
    });
    if (state.adaptiveCtx) {
      const axis = contextAxis();
      charts.ctx.setOption({ yAxis: { min: axis.min, max: axis.max } });
    }
    if (state.live && !state.paused) applyWindow();
  }

  function latestWallMs() {
    let max = 0;
    for (const s of state.history.values()) if (s.wall_ms > max) max = s.wall_ms;
    return max || Date.now();
  }

  function applyWindow() {
    const end = latestWallMs();
    const start = end - state.rangeSec * 1000;
    _settingWindow = true;
    ['gen', 'prefill', 'ctx'].forEach(key => {
      charts[key].setOption({ dataZoom: [{ startValue: start, endValue: end }] });
    });
    window.setTimeout(function () { _settingWindow = false; }, 0);
  }

  // --- exports ---
  function selectedSamples() {
    const zoom = charts.gen && charts.gen.getOption().dataZoom[0];
    const end = zoom && typeof zoom.endValue === 'number' ? zoom.endValue : latestWallMs();
    const start = zoom && typeof zoom.startValue === 'number' ? zoom.startValue : end - state.rangeSec * 1000;
    return sortedSamples().filter(s => s.wall_ms >= start && s.wall_ms <= end);
  }
  function exportCsv() {
    const rows = ['timestamp_iso,generation,generation_quality,prefill,prefill_quality,context,context_quality'];
    for (const s of selectedSamples()) {
      rows.push([
        new Date(s.wall_ms).toISOString(),
        s.generation === null || s.generation === undefined ? '' : s.generation, s.generation_quality,
        s.prefill === null || s.prefill === undefined ? '' : s.prefill, s.prefill_quality,
        s.context === null || s.context === undefined ? '' : s.context, s.context_quality
      ].join(','));
    }
    download('olmon-history.csv', rows.join('\n'), 'text/csv');
  }
  function exportJson() {
    download('olmon-history.json',
      JSON.stringify({ exported: new Date().toISOString(), range_seconds: state.rangeSec, samples: selectedSamples() }, null, 2),
      'application/json');
  }
  function download(name, content, type) {
    const blob = new Blob([content], { type: type });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = name; document.body.appendChild(a); a.click();
    document.body.removeChild(a); URL.revokeObjectURL(url);
  }

  // --- websocket ---
  function applyMessage(msg) {
    if (msg.type === 'init') {
      state.snapshot = msg.snapshot;
      el.ws.textContent = 'WS: connected';
      el.ws.className = 'ws ok';
      state.history = new Map();
      for (const s of (msg.history || [])) state.history.set(s.wall_ms, s);
      renderPanels();
      updateCharts();
      return;
    }
    if (msg.type !== 'tick') return;
    el.ws.textContent = 'WS: connected';
    el.ws.className = 'ws ok';
    state.snapshot = msg.snapshot;
    if (msg.appended) state.history.set(msg.appended.wall_ms, msg.appended);
    if (msg.corrections) for (const c of msg.corrections) state.history.set(c.wall_ms, c);
    trimHistory();
    renderPanels();
    updateCharts();
  }
  function trimHistory() {
    // Keep the buffer bounded by the retention implied from server side; we only
    // need to bound client memory by the largest supported range (24h + margin).
    const cutoff = Date.now() - (86400 + 3600) * 1000;
    for (const k of Array.from(state.history.keys())) if (k < cutoff) state.history.delete(k);
  }

  function connect() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(proto + '//' + location.host + '/api/v1/stream');
    state.ws = ws;
    ws.onopen = function () {
      el.ws.className = 'ws ok'; el.ws.textContent = 'WS: connected';
      state.reconnectDelay = 1000;
    };
    ws.onmessage = function (e) {
      try { applyMessage(JSON.parse(e.data)); } catch (err) {
        el.ws.textContent = 'WS: data error — waiting for next update';
        el.ws.className = 'ws error';
        console.error('OLMON stream update failed', err);
      }
    };
    ws.onclose = function () {
      el.ws.textContent = 'WS: disconnected — reconnecting';
      el.ws.className = 'ws';
      window.setTimeout(connect, state.reconnectDelay);
      state.reconnectDelay = Math.min(15000, state.reconnectDelay * 2);
    };
    ws.onerror = function () { ws.close(); };
  }

  // --- controls ---
  function wireControls() {
    const compactBtn = document.getElementById('compactBtn');
    const detailedBtn = document.getElementById('detailedBtn');
    function setDisplayMode(mode) {
      state.displayMode = mode;
      const detailed = mode === 'detailed';
      document.getElementById('dashboard').classList.toggle('detailed', detailed);
      compactBtn.setAttribute('aria-pressed', String(!detailed));
      detailedBtn.setAttribute('aria-pressed', String(detailed));
      document.querySelectorAll('.stats, #serviceDetails').forEach(panel => { panel.open = detailed; });
    }
    setDisplayMode(state.displayMode);
    [compactBtn, detailedBtn].forEach((button, index) => {
      button.addEventListener('click', () => {
        const mode = index === 0 ? 'compact' : 'detailed';
        if (mode !== state.displayMode) {
          setDisplayMode(mode);
          savePrefs();
        }
      });
    });
    document.querySelectorAll('.chart-wrap').forEach(wrap => {
      wrap.addEventListener('toggle', syncChartLayout);
    });
    document.querySelectorAll('.expand-chart').forEach(button => {
      button.addEventListener('click', () => {
        const expanded = button.parentElement.classList.toggle('expanded');
        button.setAttribute('aria-pressed', String(expanded));
        button.textContent = expanded ? 'Restore chart' : 'Expand chart';
        syncChartLayout();
      });
    });
    document.querySelectorAll('#ranges button').forEach(btn => {
      if (Number(btn.dataset.range) === state.rangeSec) setActiveRange(btn);
      btn.addEventListener('click', function () {
        state.rangeSec = Number(btn.dataset.range);
        setActiveRange(btn);
        savePrefs();
        state.live = true;
        syncLiveBtn();
        applyWindow();
      });
    });
    document.getElementById('liveBtn').addEventListener('click', function () {
      state.live = true; state.paused = false;
      syncPauseBtn(); syncLiveBtn(); applyWindow();
    });
    document.getElementById('pauseBtn').addEventListener('click', function () {
      state.paused = !state.paused; syncPauseBtn(); syncLiveBtn();
    });
    const locfBtn = document.getElementById('locfBtn');
    locfBtn.setAttribute('aria-pressed', String(state.locf));
    locfBtn.addEventListener('click', function () {
      state.locf = !state.locf; locfBtn.setAttribute('aria-pressed', String(state.locf));
      savePrefs(); updateCharts();
    });
    const legendBtn = document.getElementById('legendBtn');
    legendBtn.setAttribute('aria-pressed', String(state.legend));
    document.getElementById('chartLegend').hidden = !state.legend;
    legendBtn.addEventListener('click', function () {
      state.legend = !state.legend; legendBtn.setAttribute('aria-pressed', String(state.legend));
      savePrefs();
      document.getElementById('chartLegend').hidden = !state.legend;
      Object.values(charts).forEach(chart => chart.setOption({ legend: { show: state.legend } }));
      syncChartLayout();
    });
    const ctxBtn = document.getElementById('ctxBtn');
    ctxBtn.setAttribute('aria-pressed', String(state.adaptiveCtx));
    ctxBtn.textContent = state.adaptiveCtx ? 'Adaptive' : 'Fixed 0-100%';
    ctxBtn.addEventListener('click', function () {
      state.adaptiveCtx = !state.adaptiveCtx;
      ctxBtn.setAttribute('aria-pressed', String(state.adaptiveCtx));
      ctxBtn.textContent = state.adaptiveCtx ? 'Adaptive' : 'Fixed 0-100%';
      savePrefs();
      if (!state.adaptiveCtx) charts.ctx.setOption({ yAxis: { min: 0, max: 100 } });
      else updateCharts();
    });
    document.getElementById('csvBtn').addEventListener('click', exportCsv);
    document.getElementById('jsonBtn').addEventListener('click', exportJson);
  }
  function setActiveRange(btn) {
    document.querySelectorAll('#ranges button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  function syncPauseBtn() {
    const b = document.getElementById('pauseBtn');
    b.textContent = state.paused ? 'Resume' : 'Pause';
    b.classList.toggle('active', state.paused);
  }
  function syncLiveBtn() {
    const b = document.getElementById('liveBtn');
    b.setAttribute('aria-pressed', String(state.live && !state.paused));
  }

  // --- boot ---
  function init() {
    loadPrefs();
    wireControls();
    syncLiveBtn();
    try {
      initCharts();
      renderPanels();
    } catch (err) {
      document.getElementById('dashboardError').hidden = false;
      console.error('OLMON chart initialisation failed', err);
    }
    connect();
    window.setInterval(() => { if (state.snapshot) renderStatus(); }, 1000);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

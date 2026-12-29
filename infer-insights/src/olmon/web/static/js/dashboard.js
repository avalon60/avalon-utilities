/* OLMON dashboard: consume the shared telemetry stream and render it.
 * Dark, responsive, offline (bundled ECharts). Vanilla JavaScript only.
 */
// Author: clive
// Date: 2026-12-22
// Modified: 2026-12-28 - model capacity display distinguishes advertised
// from runtime capacity; context-used cell handles a percentage with an
// unknown token estimate.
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
    identity: null,
    history: new Map(),   // wall_ms -> sample
    rangeSec: 900,
    locf: true,
    legend: true,
    displayMode: 'compact',
    chartLayout: 'vertical',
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
    stats: document.getElementById('stats'),
    resources: document.getElementById('resources'),
    footnote: document.getElementById('footnote')
  };

  // --- display identity (server-provided; bundled OlMon strings are fallbacks) ---
  function applyIdentity(identity) {
    state.identity = identity;
    if (identity.page_title) document.title = identity.page_title;
    const brand = document.getElementById('brand');
    if (brand) {
      brand.innerHTML = esc(identity.name) + ' <small>' + esc(identity.tagline) + '</small>';
    }
    const notes = identity.legend_notes || {};
    for (const key of Object.keys(notes)) {
      const node = document.getElementById(key);
      if (node) node.textContent = notes[key];
    }
    renderPanels();
  }
  function fetchIdentity() {
    // Sandboxes and older browsers may lack fetch; the bundled fallbacks then apply.
    if (typeof fetch !== 'function') return;
    fetch('/api/v1/identity')
      .then(response => (response && response.ok) ? response.json() : null)
      .then(identity => { if (identity && identity.name) applyIdentity(identity); })
      .catch(() => { /* keep the bundled fallback strings */ });
  }

  // --- persistence of display preferences (browser-local) ---
  const PREFS_KEY = 'olmon.prefs';
  function loadPrefs() {
    try {
      const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
      if ([300, 900, 3600, 21600, 86400].includes(p.rangeSec)) state.rangeSec = p.rangeSec;
      if (typeof p.locf === 'boolean') state.locf = p.locf;
      if (p.displayMode === 'compact' || p.displayMode === 'detailed') state.displayMode = p.displayMode;
      if (p.chartLayout === 'horizontal') state.chartLayout = p.chartLayout;
      if (typeof p.legend === 'boolean') state.legend = p.legend;
      if (typeof p.adaptiveCtx === 'boolean') state.adaptiveCtx = p.adaptiveCtx;
    } catch (e) { /* ignore malformed prefs */ }
  }
  function savePrefs() {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify({
        rangeSec: state.rangeSec, locf: state.locf, legend: state.legend,
        adaptiveCtx: state.adaptiveCtx, displayMode: state.displayMode, chartLayout: state.chartLayout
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
    const ident = state.identity || {};
    if (!h) { el.overview.innerHTML = '<h2>Service overview</h2><div class="empty">No data yet</div>'; return; }
    const pairs = [
      ['Monitor host', esc(h.hostname)],
      [ident.endpoint_label || 'Ollama endpoint', esc(h.endpoint)],
      [ident.version_label || 'Ollama version', esc(h.version)],
      ['Status', (h.online ? 'ONLINE' : 'OFFLINE')],
      ['Activity', esc(h.activity)],
      [ident.journal_label || 'Journal', esc(h.journal_status)],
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
    if (model.context_used == null) {
      // The server normalises the ratio by its own effective context, so a
      // percentage stays meaningful even when the token estimate cannot be
      // computed; the tokens themselves stay unknown.
      return model.context_percent == null
        ? 'Unknown'
        : model.context_percent.toFixed(2) + '% <span class="tag">tokens unknown</span>';
    }
    return '<abbr title="Approximately">~</abbr>' + fmtNum(model.context_used) +
      (model.context_percent == null ? '' : ' (' + model.context_percent.toFixed(2) + '%)') +
      (model.context_quality === 'retained' ? ' <span class="tag retained">retained</span>' : '');
  }

  // Advertised and runtime capacities are distinct facts: when the identity
  // supplies a runtime label, both are shown and an unknown runtime capacity
  // stays N/A rather than falling back to the advertised value. Exposed as a
  // pure helper for deterministic testing (like buildExportFilename).
  function capacityText(model, ident) {
    const advertised = model.context_length ? fmtNum(model.context_length) : 'N/A';
    const label = ident && ident.context_runtime_label;
    if (!label) return advertised;
    if (!model.context_capacity_runtime) return advertised + ' advertised · ' + label + ' N/A';
    let runtime = fmtNum(model.context_capacity_runtime) + ' ' + label + ' tokens';
    if (model.context_sessions) {
      runtime += ' (' + model.context_sessions + ' session' +
        (model.context_sessions === 1 ? '' : 's') + ')';
    }
    return advertised + ' advertised · ' + runtime;
  }

  function renderModels() {
    const ident = state.identity || {};
    const models = (state.snapshot && state.snapshot.models) || [];
    const capacity = m => capacityText(m, ident);
    let heading = '<h2>' + esc(ident.models_heading || 'Loaded models') + '</h2>';
    const empty = esc(ident.models_empty || 'No model loaded');
    renderHeadline('modelHeadline', models.map(m =>
      '<strong class="model-name">' + esc(m.name) + '</strong> · Context capacity ' +
      capacity(m) + ' · Used ' + contextUsed(m)), empty);
    if (!models.length) {
      el.models.innerHTML = heading + '<div class="empty">' + empty + '</div>';
      return;
    }
    if (ident.context_basis) {
      heading += '<div class="note">' + esc(ident.context_basis) + '</div>';
    }
    el.models.innerHTML = heading + table(
      ['Model', 'Quantisation', 'Loaded', 'Allocation', 'Context capacity', 'Context used', 'Keep-alive'],
      models.map(m => [
        esc(m.name), esc(m.quantization), fmtSize(m.size), esc(m.allocation || 'N/A'),
        capacity(m), contextUsed(m), esc(m.keep_alive)
      ]),
      [null, null, null, null,
       ident.context_basis || 'Advertised model context capacity.',
       ident.context_used_basis || 'In-flight context tokens; the percentage is against the total capacity shown (per-session capacity multiplied by the session count).']);
  }

  // table() renders a scrollable data table. Each cell carries its column
  // heading as data-label so narrow panels can reflow rows into stacked
  // label/value cards (see the @container rules in dashboard.css) without
  // losing the meaning of any value. Optional titles add per-column
  // tooltips explaining the measurement semantics.
  function table(headers, rows, titles) {
    return '<div class="table-scroll"><table><thead><tr>' +
      headers.map((h, i) => '<th scope="col"' +
        (titles && titles[i] ? ' title="' + esc(titles[i]) + '"' : '') +
        '>' + esc(h) + '</th>').join('') +
      '</tr></thead><tbody>' + rows.map(row => '<tr>' +
        row.map((v, i) => '<td data-label="' + esc(headers[i]) + '">' + v + '</td>').join('') +
        '</tr>').join('') +
      '</tbody></table></div>';
  }

  // Make horizontally scrollable tables keyboard-accessible and label them
  // for assistive technology. Called after each render and on resize, since
  // scrollability depends on the current layout width.
  function enhanceScrollRegions() {
    document.querySelectorAll('.table-scroll').forEach(div => {
      if (div.scrollWidth > div.clientWidth + 1) {
        div.setAttribute('tabindex', '0');
        div.setAttribute('role', 'region');
        if (!div.getAttribute('aria-label')) {
          div.setAttribute('aria-label', 'Data table, scrollable');
        }
      } else {
        div.removeAttribute('tabindex');
        div.removeAttribute('role');
        div.removeAttribute('aria-label');
      }
    });
  }

  function renderRequests(reqs) {
    const ident = state.identity || {};
    renderHeadline('inferenceHeadline', reqs.map(r =>
      esc(r.label || r.state) + ' · ' + fmtRate(r.current)), 'Waiting for generation');
    if (!reqs.length) {
      el.inference.innerHTML = '<div class="empty">' +
        esc(ident.idle_hint || 'Waiting for a generation request in the Ollama journal.') + '</div>';
      return;
    }
    // Per-column measurement semantics come from the identity so the shared
    // table never branches on engine type; generic fallbacks stay true for
    // both engines.
    const rn = ident.rate_notes || {};
    const note = (key, fallback) => rn[key] || fallback;
    el.inference.innerHTML = table(
      [ident.request_column || 'Runner / Slot / Task', 'State', 'Current', '60s observed', ident.avg_column || 'Request average', 'Peak', 'Tokens', 'Duration', 'Last generation'],
      reqs.map(r => [[r.runner, r.slot, r.task].filter(Boolean).map(esc).join(' / '),
        esc(r.state) + ' (' + esc(r.label) + ')', fmtRate(r.current), fmtRate(r.rolling),
        fmtRate(r.average), fmtRate(r.peak), fmtNum(r.tokens), esc(r.duration || 'N/A'), esc(r.last_age || 'N/A')]),
      [null, null,
       note('current', 'Most recent measured rate over the latest sampling interval.'),
       note('rolling', 'Rate across the retained 60-second window.'),
       note('average', 'Average measured rate.'),
       note('peak', 'Highest measured rate since the monitor started or was reset.'),
       null, null, null]);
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

  function fmtStatValue(row) {
    if (row.value === null || row.value === undefined) return 'N/A';
    const v = Number(row.value);
    switch (row.kind) {
      case 'percent': return v.toFixed(1) + '%';
      case 'count': return Math.round(v).toLocaleString();
      case 'seconds': return v.toFixed(3) + 's';
      case 'rate': return v.toFixed(1) + ' t/s';
      default: return String(v);
    }
  }

  function renderStats() {
    const rows = (state.snapshot && state.snapshot.stats) || [];
    const panel = document.getElementById('statsPanel');
    if (!rows.length) {
      // Engine statistics are optional; hide the panel rather than show zeros.
      if (panel) panel.hidden = true;
      return;
    }
    renderHeadline('statsHeadline', rows.slice(0, 2).map(r =>
      esc(r.label) + ' ' + esc(fmtStatValue(r))), '');
    if (panel) panel.hidden = false;
    el.stats.innerHTML = table(['Statistic', 'Value', 'Detail'],
      rows.map(r => [esc(r.label), esc(fmtStatValue(r)), esc(r.detail || '')]));
  }

  // Explanatory tooltips for resource readings, matched by label prefix in
  // order (most specific first). These describe what each counter means and
  // why overlapping pools must not be added together; they are shared by
  // both applications because the readings come from the same collector.
  const RESOURCE_NOTES = [
    ['GPU GTT', 'System RAM mapped for GPU access (Graphics Translation Table), reported by the AMD driver. '
      + 'On unified-memory APUs (for example AMD Strix Halo) most GPU working sets live here rather than in '
      + 'dedicated VRAM. It is drawn from the same physical memory as System RAM, so VRAM, GTT and System '
      + 'RAM percentages must not be added together.'],
    ['GPU VRAM', 'Dedicated graphics memory reported by the driver. On a discrete GPU this is the card\'s own '
      + 'memory; on a unified-memory APU it is a small reserved framebuffer pool, so a high percentage here '
      + 'does not mean the GPU is nearly out of memory.'],
    ['GPU ', 'GPU memory used and total from nvidia-smi.'],
    ['AMD ', 'GPU busy percentage and temperature from DRM/sysfs counters.'],
    ['NVIDIA ', 'GPU utilisation and temperature from nvidia-smi.'],
    ['System RAM', 'System memory in use, estimated from /proc/meminfo (MemTotal minus MemAvailable). '
      + 'GTT memory and other GPU buffers drawn from system memory are included in this figure.'],
    ['CPU', 'System-wide CPU utilisation from successive /proc/stat readings.']
  ];
  function resourceNote(label) {
    for (const [prefix, note] of RESOURCE_NOTES) {
      if (label.startsWith(prefix)) return note;
    }
    return '';
  }

  function renderResources() {
    const hostname = state.snapshot && state.snapshot.host && state.snapshot.host.hostname;
    document.getElementById('resourcesTitle').textContent = 'Monitor host resources' +
      (hostname ? ' (' + hostname + ')' : '');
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
      const note = resourceNote(r.label);
      html += '<div class="meter-row"' + (note ? ' title="' + esc(note) + '"' : '') +
        '><div class="meter-label">' + esc(r.label) + '</div>' + fill +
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
    renderStats();
    renderResources();
    renderStatus();
    enhanceScrollRegions();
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
  const charts = {};
  const HISTORY_ZOOM = 'history-window';
  let navigator;
  let timeDomain;
  let timeWindow;
  const chartLayoutOptions = new WeakMap();
  const chartList = document.getElementById('chartList');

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
      { name: 'Reconstructed prefill average', color: COLORS.purple, q: ['reconstructed'], dash: [2, 2] }
    ],
    ctx: [
      { name: 'Estimated context', color: COLORS.blue, q: ['calculated', 'observed', 'zero'], width: 2 },
      { name: 'Context (LOCF)', color: COLORS.blueDim, q: ['carried_forward'], dash: [4, 3] }
    ]
  };
  const VALUE_KEY = { gen: 'generation', prefill: 'prefill', ctx: 'context' };
  const MAX_RENDER_POINTS = 6000;

  function seriesData(chartKey, samples) {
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
      grid: { left: 56, right: 24, top: 25, bottom: 28 },
      tooltip: {
        trigger: 'axis', confine: true,
        axisPointer: {
          type: 'cross',
          label: { backgroundColor: '#16263d', borderColor: '#283c58', borderWidth: 1, color: '#e0e8f3' }
        },
        backgroundColor: '#16263d', borderColor: '#283c58',
        textStyle: { color: '#e0e8f3', fontSize: 12 },
        formatter: function (params) {
          if (!params || !params.length) return '';
          const t = new Date(params[0].axisValue);
          let out = t.toLocaleString() + '<br/>';
          for (const p of params) {
            if (p.value && p.value[1] !== null && p.value[1] !== undefined) {
              const unit = isCtx ? '%' : ' t/s';
              const quality = p.data?.q;
              const basis = quality === 'zero' ? 'confirmed zero'
                : quality === 'carried_forward' ? (isCtx ? 'retained estimate (LOCF)' : 'held value (LOCF)')
                : isCtx ? 'fresh telemetry-derived estimate'
                : chartKey === 'gen' ? ((state.identity && state.identity.gen_basis) || 'runner rolling rate')
                : quality === 'reconstructed' ? 'reported prompt average'
                : 'active-phase counter rate';
              out += '<span style="color:' + p.color + '">●</span> ' + p.seriesName + ': ' +
                Number(p.value[1]).toFixed(2) + unit +
                (quality ? ' <span style="color:#a4b4c9">(' + quality + ', ' + basis + ')</span>' : '') + '<br/>';
            }
          }
          return out || t.toLocaleString();
        }
      },
      legend: {
        type: 'scroll', top: 0, left: 50, right: 24, show: state.legend,
        textStyle: { color: COLORS.text, fontSize: 12 },
        pageTextStyle: { color: '#a4b4c9' },
        pageIconColor: COLORS.blue, pageIconInactiveColor: '#526581'
      },
      xAxis: { type: 'time', axisLabel: { color: COLORS.muted, hideOverlap: true }, axisLine: { lineStyle: { color: COLORS.muted } } },
      yAxis: Object.assign({
        type: 'value', splitNumber: 4,
        axisLabel: { color: COLORS.muted }, splitLine: { lineStyle: { color: '#222831' } }
      }, axis),
      dataZoom: [{ id: HISTORY_ZOOM, type: 'inside', xAxisIndex: 0, filterMode: 'none' }]
    };
  }

  function initCharts() {
    for (const [key, id] of Object.entries({gen: 'genChart', prefill: 'prefillChart', ctx: 'contextChart'})) {
      charts[key] = initChart(id, baseOption(key));
    }
    navigator = initChart('historyNavigator', {
      animation: false,
      grid: { left: 20, right: 20, top: 0, bottom: 0 },
      xAxis: { type: 'time', show: false },
      yAxis: { show: false },
      series: [],
      dataZoom: [{
        id: HISTORY_ZOOM, type: 'slider', xAxisIndex: 0, filterMode: 'none',
        left: 20, right: 20, bottom: 7, height: 18, realtime: true,
        showDataShadow: false, showDetail: false,
        backgroundColor: '#16263d', borderColor: '#283c58',
        fillerColor: 'rgba(88, 166, 255, 0.25)', handleStyle: { color: COLORS.blue }
      }]
    });
    for (const chart of Object.values(charts)) {
      chart.on('updateAxisPointer', event => syncCrosshair(chart, event));
    }
    navigator.getDom().addEventListener('keydown', navigateHistory);
    new ResizeObserver(syncChartLayout).observe(chartList);
    applyWindow();
    syncChartLayout();
  }

  function initChart(id, options) {
    const dom = document.getElementById(id);
    const chart = echarts.init(dom, 'dark');
    chart.setOption(options);
    chart.on('datazoom', () => {
      const { startValue, endValue } = chart.getOption().dataZoom[0];
      if (startValue === timeWindow.start && endValue === timeWindow.end) return;
      timeWindow = { start: startValue, end: endValue };
      syncLocfButton(sortedSamples().slice(-MAX_RENDER_POINTS));
      state.live = false;
      syncLiveBtn();
      // Update peers only. setOption does not emit a datazoom action.
      for (const peer of [...Object.values(charts), navigator]) {
        if (peer !== chart) peer.setOption({
          dataZoom: [{ id: HISTORY_ZOOM, startValue, endValue }]
        });
      }
    });
    new ResizeObserver(() => {
      if (dom.clientWidth && dom.clientHeight) chart.resize();
    }).observe(dom);
    return chart;
  }

  function syncCrosshair(source, event) {
    // Relay the time coordinate. Series indices and y values are local to
    // each chart, and one chart can have a reading when another has a gap.
    const time = event.axesInfo?.find(axis => axis.axisDim === 'x')?.value;
    for (const chart of Object.values(charts)) {
      const dom = chart.getDom();
      if (chart === source || !dom.clientWidth || !dom.clientHeight) continue;
      const payload = time === undefined ? { currTrigger: 'leave' } : {
        x: chart.convertToPixel({ xAxisIndex: 0 }, time),
        y: dom.clientHeight / 2,
        axesInfo: [{ axisDim: 'x', axisIndex: 0, value: time }]
      };
      chart.dispatchAction({ type: 'updateAxisPointer', ...payload }, { silent: true });
    }
  }

  function syncChartLayout() {
    if (!navigator) return;
    const wraps = [...document.querySelectorAll('.chart-wrap')];
    const openCharts = wraps.filter(wrap => wrap.open);
    const lastOpen = openCharts[openCharts.length - 1];
    const horizontal = getComputedStyle(chartList).getPropertyValue('--chart-columns').trim() === '3';
    for (const wrap of wraps) {
      wrap.classList.toggle('time-axis', !horizontal && wrap === lastOpen);
      if (!wrap.open) continue;
      const chart = echarts.getInstanceByDom(wrap.querySelector('.chart'));
      if (!chart) continue;
      const showTime = horizontal || wrap === lastOpen || wrap.classList.contains('expanded');
      const previous = chartLayoutOptions.get(chart);
      if (previous?.showTime === showTime && previous.legend === state.legend) continue;
      chartLayoutOptions.set(chart, { showTime, legend: state.legend });
      // Merge display settings only, preserving the selected dataZoom window.
      chart.setOption({
        grid: { top: state.legend ? 25 : 10, bottom: showTime ? 28 : 12 },
        legend: { show: state.legend },
        xAxis: { axisLabel: { show: showTime }, axisTick: { show: showTime } }
      });
    }
  }

  function syncLocfButton(samples) {
    const button = document.getElementById('locfBtn');
    let held = 0;
    for (const sample of samples) {
      if (sample.wall_ms < timeWindow.start || sample.wall_ms > timeWindow.end) continue;
      if (sample.generation_quality === 'carried_forward') held++;
      if (sample.prefill_quality === 'carried_forward') held++;
    }
    const count = held ? `${held} ${state.locf ? 'shown' : 'hidden'}` : '0 held';
    const label = `LOCF ${state.locf ? 'On' : 'Off'} · ${count}`;
    button.textContent = label;
    button.setAttribute('aria-pressed', String(state.locf));
    button.setAttribute('aria-description', label);
  }

  function updateCharts(resetWindow = false, redrawSeries = true) {
    if (!navigator) return;
    const samples = sortedSamples();
    const latest = samples.at(-1)?.wall_ms ?? Date.now();
    const presetStart = latest - state.rangeSec * 1000;
    const next = resetWindow || !timeWindow || (state.live && !state.paused)
      ? { start: presetStart, end: latest } : timeWindow;
    // Include the whole retained timeline and any empty part of the selected
    // window. Every axis uses these bounds, even if its series have only gaps.
    const domain = {
      min: Math.min(samples[0]?.wall_ms ?? latest, next.start, presetStart),
      max: Math.max(latest, next.end)
    };
    const boundsChanged = !timeDomain || domain.min !== timeDomain.min || domain.max !== timeDomain.max;
    const windowChanged = !timeWindow || next.start !== timeWindow.start || next.end !== timeWindow.end;
    const timeOptions = {};
    if (boundsChanged) timeOptions.xAxis = domain;
    if (boundsChanged || windowChanged) {
      timeOptions.dataZoom = [{ id: HISTORY_ZOOM, startValue: next.start, endValue: next.end }];
      navigator.setOption(timeOptions);
    }
    timeDomain = domain;
    timeWindow = next;

    const rendered = samples.slice(-MAX_RENDER_POINTS);
    syncLocfButton(rendered);
    for (const [key, chart] of Object.entries(charts)) {
      const options = { ...timeOptions };
      if (redrawSeries) {
        options.series = seriesData(key, rendered).map(data => ({ data }));
        if (key === 'ctx') options.yAxis = contextAxis();
      }
      if (redrawSeries || boundsChanged || windowChanged) chart.setOption(options);
    }
  }

  function applyWindow() {
    updateCharts(true, false);
  }

  function navigateHistory(event) {
    const { min, max } = timeDomain;
    const { start, end } = timeWindow;
    const span = end - start;
    let nextStart;
    let nextSpan = span;
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      nextStart = start + span * (event.key === 'ArrowLeft' ? -0.1 : 0.1);
    } else if (event.key === '+' || event.key === '-') {
      nextSpan = Math.min(max - min, Math.max(1000, span * (event.key === '+' ? 0.8 : 1.25)));
      nextStart = start + (span - nextSpan) / 2;
    } else {
      return;
    }
    event.preventDefault();
    nextStart = Math.round(Math.max(min, Math.min(max - nextSpan, nextStart)));
    const nextEnd = Math.min(max, Math.round(nextStart + nextSpan));
    if (nextStart === start && nextEnd === end) return;
    navigator.dispatchAction({
      type: 'dataZoom', dataZoomId: HISTORY_ZOOM, startValue: nextStart, endValue: nextEnd
    });
  }

  // --- exports ---
  const EXPORT_FORMATS = { csv: 'CSV', json: 'JSON' };
  const DOWNLOAD_LOCATION = "Your browser's configured download location.";
  let currentExport = null;

  function selectedSamples() {
    if (!timeWindow) return [];
    const { start, end } = timeWindow;
    return sortedSamples().filter(s => s.wall_ms >= start && s.wall_ms <= end);
  }
  function buildCsv(samples) {
    const rows = ['timestamp_iso,generation,generation_quality,prefill,prefill_quality,context,context_quality'];
    for (const s of samples) {
      rows.push([
        new Date(s.wall_ms).toISOString(),
        s.generation === null || s.generation === undefined ? '' : s.generation, s.generation_quality,
        s.prefill === null || s.prefill === undefined ? '' : s.prefill, s.prefill_quality,
        s.context === null || s.context === undefined ? '' : s.context, s.context_quality
      ].join(','));
    }
    return rows.join('\n');
  }
  function buildJson(samples) {
    return JSON.stringify({ exported: new Date().toISOString(), range_seconds: state.rangeSec, samples }, null, 2);
  }
  // Timestamped, filesystem-safe and chronologically sortable filename, e.g.
  // olmon-history-20261223-192415-967.json. Always derived from the export's
  // creation instant so the name and the dialog's "exported at" match.
  function pad(value, width) { return String(value).padStart(width, '0'); }
  function buildExportFilename(format, when) {
    const prefix = (state.identity && state.identity.export_prefix) || 'olmon-history';
    return prefix + '-'
      + when.getFullYear() + pad(when.getMonth() + 1, 2) + pad(when.getDate(), 2)
      + '-' + pad(when.getHours(), 2) + pad(when.getMinutes(), 2) + pad(when.getSeconds(), 2)
      + '-' + pad(when.getMilliseconds(), 3)
      + '.' + format;
  }
  // Exposed as namespaced, pure helpers for deterministic tests and programmatic use.
  window.olmon = window.olmon || {};
  window.olmon.buildExportFilename = buildExportFilename;
  window.olmon.capacityText = capacityText;
  window.olmon.contextUsed = contextUsed;
  function formatRange(sec) {
    if (sec % 3600 === 0) return (sec / 3600) + 'h';
    if (sec % 60 === 0) return (sec / 60) + 'm';
    return sec + 's';
  }
  function download(filename, content, type) {
    const blob = new Blob([content], { type: type });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename; document.body.appendChild(a); a.click();
    document.body.removeChild(a); URL.revokeObjectURL(url);
  }
  function runExport(format) {
    let samples;
    let content;
    try {
      samples = selectedSamples();
      content = format === 'json' ? buildJson(samples) : buildCsv(samples);
    } catch (err) {
      showExportError(err);
      return;
    }
    const when = new Date();
    const filename = buildExportFilename(format, when);
    try {
      download(filename, content, format === 'json' ? 'application/json' : 'text/csv');
    } catch (err) {
      showExportError(err);
      return;
    }
    showExportAck({
      filename: filename,
      format: EXPORT_FORMATS[format],
      range: formatRange(state.rangeSec),
      samples: samples.length,
      created: when,
      location: DOWNLOAD_LOCATION
    });
  }
  function setExportStatus(text, isError) {
    const status = document.getElementById('exportStatus');
    if (!status) return;
    status.textContent = text;
    status.className = isError ? 'export-status error' : 'export-status';
  }
  function showExportAck(meta) {
    currentExport = meta;
    setExportStatus('Download started — your browser will save the file.', false);
    document.getElementById('exportFilename').value = meta.filename;
    document.getElementById('exportFormat').textContent = meta.format;
    document.getElementById('exportRange').textContent = meta.range;
    document.getElementById('exportSamples').textContent = String(meta.samples);
    document.getElementById('exportCreatedAt').textContent = meta.created.toLocaleString();
    document.getElementById('exportLocation').textContent = meta.location;
    document.getElementById('exportCopyStatus').textContent = '';
    const copyBtn = document.getElementById('exportCopyBtn');
    copyBtn.disabled = false;
    copyBtn.textContent = 'Copy filename';
    document.getElementById('exportDialog').hidden = false;
    const okBtn = document.getElementById('exportOkBtn');
    if (okBtn && typeof okBtn.focus === 'function') okBtn.focus();
  }
  function showExportError(err) {
    currentExport = null;
    setExportStatus('Export failed — no download was started.', true);
    const dialog = document.getElementById('exportDialog');
    if (dialog) dialog.hidden = false;
    if (typeof console !== 'undefined' && console.error) console.error('OLMON telemetry export failed', err);
  }
  function dismissExportAck() {
    const dialog = document.getElementById('exportDialog');
    if (dialog) dialog.hidden = true;
    currentExport = null;
  }
  function onExportDialogKey(event) {
    if (!event || event.key !== 'Escape') return;
    const dialog = document.getElementById('exportDialog');
    if (dialog && !dialog.hidden) dismissExportAck();
  }
  async function copyExportFilename() {
    const target = currentExport;
    if (!target) return;
    const field = document.getElementById('exportFilename');
    const button = document.getElementById('exportCopyBtn');
    const status = document.getElementById('exportCopyStatus');
    status.textContent = '';
    button.textContent = 'Copy filename';
    button.disabled = true;
    let copied = false;
    try {
      // The history navigator shadows the browser's global navigator.
      const clipboard = window.navigator.clipboard;
      if (typeof clipboard?.writeText === 'function') {
        await clipboard.writeText(target.filename);
        copied = true;
      }
    } catch {
      // Permission policies can block access or reject the write.
    }
    if (currentExport !== target) return;
    if (!copied) {
      field.focus();
      field.select();
      // Older browsers and insecure HTTP origins may still allow selection-based copying.
      try {
        copied = document.execCommand?.('copy') === true;
      } catch {
        // Leave the filename selected for manual copying.
      }
    }
    button.disabled = false;
    if (copied) {
      button.textContent = 'Copied';
    } else {
      status.textContent = 'Automatic copy failed. Press Ctrl+C or ⌘C, or touch and hold the filename and choose Copy.';
    }
  }
  function exportCsv() { runExport('csv'); }
  function exportJson() { runExport('json'); }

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
    const layoutBtn = document.getElementById('layoutBtn');
    function setChartLayout() {
      const horizontal = state.chartLayout === 'horizontal';
      layoutBtn.setAttribute('aria-pressed', String(horizontal));
      document.getElementById('dashboard').classList.toggle('horizontal-charts', horizontal);
      syncChartLayout();
    }
    setChartLayout();
    layoutBtn.addEventListener('click', () => {
      state.chartLayout = state.chartLayout === 'horizontal' ? 'vertical' : 'horizontal';
      setChartLayout();
      savePrefs();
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
      if (!state.paused && state.live) applyWindow();
    });
    const locfBtn = document.getElementById('locfBtn');
    locfBtn.setAttribute('aria-pressed', String(state.locf));
    locfBtn.addEventListener('click', function () {
      state.locf = !state.locf;
      savePrefs(); updateCharts();
    });
    const legendBtn = document.getElementById('legendBtn');
    legendBtn.setAttribute('aria-pressed', String(state.legend));
    document.getElementById('chartLegend').hidden = !state.legend;
    legendBtn.addEventListener('click', function () {
      state.legend = !state.legend; legendBtn.setAttribute('aria-pressed', String(state.legend));
      savePrefs();
      document.getElementById('chartLegend').hidden = !state.legend;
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

    const exportOkBtn = document.getElementById('exportOkBtn');
    if (exportOkBtn) exportOkBtn.addEventListener('click', dismissExportAck);
    const exportCopyBtn = document.getElementById('exportCopyBtn');
    if (exportCopyBtn) exportCopyBtn.addEventListener('click', copyExportFilename);
    document.addEventListener('keydown', onExportDialogKey);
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
    fetchIdentity();
    window.addEventListener('resize', enhanceScrollRegions);
    window.setInterval(() => { if (state.snapshot) renderStatus(); }, 1000);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

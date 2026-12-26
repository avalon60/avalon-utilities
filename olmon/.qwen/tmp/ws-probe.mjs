const ws = new WebSocket('ws://localhost:8765/api/v1/stream');
const timer = setTimeout(() => { console.log('TIMEOUT'); process.exit(2); }, 15000);
ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.type === 'init') {
    const h = msg.history || [];
    const counts = {};
    for (const s of h) {
      for (const k of ['generation_quality','prefill_quality','context_quality']) {
        counts[k] = counts[k] || {};
        counts[k][s[k]] = (counts[k][s[k]] || 0) + 1;
      }
    }
    console.log('history samples:', h.length);
    console.log(JSON.stringify(counts, null, 1));
    const held = h.filter(s => s.generation_quality === 'carried_forward' || s.prefill_quality === 'carried_forward');
    console.log('held throughput samples:', held.length, held.slice(-3));
    console.log('journal:', msg.snapshot?.host?.journal_status, 'activity:', msg.snapshot?.host?.activity);
    clearTimeout(timer); ws.close(); process.exit(0);
  }
  if (msg.type === 'tick') {
    const a = msg.appended;
    console.log('tick appended:', a && a.generation_quality, a && a.prefill_quality);
  }
};
ws.onerror = (e) => { console.log('WS ERROR', e.message || ''); process.exit(3); };

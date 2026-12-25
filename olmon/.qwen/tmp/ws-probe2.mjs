const ws = new WebSocket('ws://localhost:8765/api/v1/stream');
const t = setTimeout(() => process.exit(2), 15000);
ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.type === 'init') {
    const h = msg.history;
    const first = new Date(h[0].wall_ms).toISOString();
    const last = new Date(h[h.length-1].wall_ms).toISOString();
    console.log('span:', first, '->', last, 'samples:', h.length);
    const zero = h.filter(s => s.generation_quality === 'zero').slice(-3);
    console.log('last zero samples:', JSON.stringify(zero));
    console.log('host:', JSON.stringify(msg.snapshot.host));
    clearTimeout(t); process.exit(0);
  }
};

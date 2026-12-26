"""Exercise the dashboard through a real browser and loopback WebSocket."""
# Author: clive
# Date: 2026-12-26
# Description: Check browser LOCF filtering as new telemetry arrives.
# Codex-assisted modified.
# Codex SDK reviewability guardrails followed.
from __future__ import annotations

import shutil
import socket
import threading
import time
from pathlib import Path

import pytest

import olmon
from olmon.core.models import Snapshot
from olmon.core.models import ThroughputSample

playwright = pytest.importorskip('playwright.sync_api')
uvicorn = pytest.importorskip('uvicorn')
pytest.importorskip('fastapi')
pytest.importorskip('websockets')

from olmon.web.server import create_app  # noqa: E402


@pytest.fixture
def dashboard(online_engine, telemetry_config, web_config, monkeypatch):
    """Serve real assets and stream controlled samples without inference."""
    if not shutil.which('chromium') and not Path(playwright_path()).is_file():
        pytest.skip('Install Chromium for the browser dashboard regression')
    app = create_app(telemetry_config, web_config)
    service = app.state.service
    monkeypatch.setattr(service, 'start', lambda: None)
    service._latest = service.engine.snapshot(1)
    service.engine.history.clear()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]})
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and time.monotonic() < deadline:
                time.sleep(.02)
            assert server.started
            yield service, f'http://127.0.0.1:{sock.getsockname()[1]}/'
        finally:
            # A real collector would wake the sender after disconnect.
            service._broadcast({'type': 'tick'})
            server.should_exit = True
            thread.join(timeout=6)
            assert not thread.is_alive()


def playwright_path():
    """Find the browser installed by Playwright on hosts without Chromium."""
    with playwright.sync_playwright() as pw:
        return pw.chromium.executable_path


def push(service, sample):
    """Send a tick through the dashboard's normal client queue."""
    service.engine.history.append(sample)
    service._broadcast({'type': 'tick', 'snapshot': service.snapshot_dict(),
                        'appended': Snapshot._sample_dict(sample),
                        'corrections': []})


def series(page):
    """Read the non-gap points the browser supplied to ECharts."""
    return page.evaluate("""() => {
        const result = {};
        for (const id of ['genChart', 'prefillChart', 'contextChart']) {
            const chart = echarts.getInstanceByDom(document.getElementById(id));
            for (const line of chart.getOption().series) {
                result[line.name] = line.data.map(p => p.value[1]).filter(v => v !== null);
            }
        }
        return result;
    }""")


def test_locf_during_websocket_updates(dashboard):
    """Hide only held throughput and restore arrivals made whilst hidden."""
    service, url = dashboard
    stamp = int(time.time() * 1000) - 30000
    observed = ThroughputSample(1, 12, 'observed', 70, 'observed',
                                20, 'calculated', stamp)
    held = ThroughputSample(2, 12, 'carried_forward', 70, 'carried_forward',
                            20, 'carried_forward', stamp + 5000)
    rebuilt = ThroughputSample(3, None, 'unknown', 55, 'reconstructed',
                               None, 'unknown', stamp + 10000)
    for sample in (observed, held, rebuilt):
        service.engine.history.append(sample)
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which('chromium'))
        page = browser.new_page()
        page.set_default_timeout(6000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        sockets = []
        page.on('websocket', lambda ws: sockets.append(ws.url))
        with (page.expect_response('**/dashboard.js*') as response,
              page.expect_response('**/echarts.min.js*') as library):
            page.goto(url)
        assets = Path(olmon.__file__).parent / 'web/static'
        assert response.value.body() == (assets / 'js/dashboard.js').read_bytes()
        assert library.value.body() == (assets / 'vendor/echarts.min.js').read_bytes()
        page.wait_for_function("""() => window.echarts &&
            echarts.getInstanceByDom(document.getElementById('genChart'))
                ?.getOption().series[1].data.length === 3""")
        button = page.get_by_role('button', name='LOCF', exact=True)
        assert button.inner_text() == 'LOCF On · 2 shown'
        initial = series(page)
        assert initial['Generation (LOCF)'] == [12]
        assert initial['Prefill (LOCF)'] == [70]
        assert initial['Context (LOCF)'] == [20]
        # Check the visible bars at the normal dashboard scale as well as
        # the data supplied to ECharts. Both captures use the same history.
        generation = page.get_by_role('img', name='Generation throughput history')
        page.mouse.move(0, 0)
        shown_bars = generation.screenshot()
        button.click()
        assert button.get_attribute('aria-pressed') == 'false'
        assert button.inner_text() == 'LOCF Off · 2 hidden'
        assert generation.screenshot() != shown_bars
        push(service, ThroughputSample(4, 12, 'carried_forward', 70,
                                      'carried_forward', 23, 'carried_forward',
                                      stamp + 15000))
        page.wait_for_function("""() => echarts.getInstanceByDom(
            document.getElementById('contextChart')).getOption()
            .series[1].data.some(p => p.value[1] === 23)""")
        hidden = series(page)
        assert button.inner_text() == 'LOCF Off · 4 hidden'
        assert hidden['Generation (LOCF)'] == hidden['Prefill (LOCF)'] == []
        assert hidden['Observed generation'] == [12]
        assert hidden['Observed prefill'] == [70]
        assert hidden['Reconstructed prefill average'] == [55]
        assert hidden['Estimated context'] == [20]
        assert hidden['Context (LOCF)'] == [20, 23]
        button.click()
        assert button.get_attribute('aria-pressed') == 'true'
        restored = series(page)
        assert button.inner_text() == 'LOCF On · 4 shown'
        assert restored['Generation (LOCF)'] == [12, 12]
        assert restored['Prefill (LOCF)'] == [70, 70]
        assert restored['Context (LOCF)'] == [20, 23]
        push(service, ThroughputSample(5, 0, 'zero', 0, 'zero',
                                      None, 'unknown', stamp + 20000))
        page.wait_for_function("""() => echarts.getInstanceByDom(
            document.getElementById('genChart')).getOption()
            .series[0].data.some(p => p.value[1] === 0)""")
        assert series(page)['Observed generation'] == [12, 0]
        assert sockets == [url.replace('http:', 'ws:') + 'api/v1/stream']
        assert not errors
        browser.close()

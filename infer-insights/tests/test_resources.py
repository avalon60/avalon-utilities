"""Tests for CPU, memory and GPU resource collection.

``/proc`` and GPU tooling are stubbed so the tests are deterministic and need
no real GPU or specific memory layout.
"""
from __future__ import annotations

import pytest

import olmon.core.resources as res
from olmon.core.resources import ResourceCollector


def test_read_parses_integer_and_handles_errors(tmp_path):
    good = tmp_path / 'v'
    good.write_text('42\n')
    assert res.read(str(good)) == 42
    assert res.read(str(tmp_path / 'missing')) is None

    bad = tmp_path / 'bad'
    bad.write_text('not-an-int')
    assert res.read(str(bad)) is None


class FakePath:
    """A Path stand-in serving canned ``/proc`` and sysfs contents."""

    def __init__(self, path: str) -> None:
        self.path = path

    @property
    def name(self) -> str:
        import os
        return os.path.basename(self.path)

    def read_text(self) -> str:
        table = {
            '/proc/stat': 'cpu  100 0 50 0 0 0 0 0 0 0\n',
            '/proc/meminfo': ('MemTotal:       8000000 kB\n'
                             'MemAvailable:   4000000 kB\n'),
        }
        if self.path in table:
            return table[self.path]
        if self.path.endswith('/vendor'):
            return '0x1002\n'
        if self.path.endswith('/gpu_busy_percent'):
            return '33\n'
        if self.path.endswith('/mem_info_vram_used'):
            return '1000\n'
        if self.path.endswith('/mem_info_vram_total'):
            return '4000\n'
        if self.path.endswith('/mem_info_gtt_used'):
            return '3000\n'
        if self.path.endswith('/mem_info_gtt_total'):
            return '12000\n'
        raise OSError('no such file')


def test_cpu_ram_reads_proc(monkeypatch):
    monkeypatch.setattr(res, 'Path', FakePath)
    readings = ResourceCollector().cpu_ram()
    by_label = {r.label: r for r in readings}
    assert by_label['System RAM'].value == 50.0
    assert by_label['System RAM'].kind == 'ram'
    # CPU is a float or None (first reading has no previous sample).
    assert by_label['CPU'].kind == 'cpu'
    assert by_label['CPU'].value is None or isinstance(by_label['CPU'].value, float)


def test_cpu_ram_degrades_on_missing_proc(monkeypatch):
    def raise_oserror(path):
        raise OSError('no proc')

    class BrokenPath:
        def __init__(self, path):
            self.path = path

        def read_text(self):
            raise_oserror(self.path)

    monkeypatch.setattr(res, 'Path', BrokenPath)
    readings = ResourceCollector().cpu_ram()
    assert {r.label for r in readings} == {'CPU', 'System RAM'}
    assert all(r.value is None for r in readings)


def test_nvidia_parses_smi(monkeypatch):
    monkeypatch.setattr(res.shutil, 'which', lambda name: '/usr/bin/nvidia-smi')

    class FakeRun:
        stdout = '0, 50, 2048, 8192, 60\n'

    monkeypatch.setattr(res.subprocess, 'run', lambda *a, **k: FakeRun())
    readings = ResourceCollector().nvidia()
    by_label = {r.label: r for r in readings}
    assert by_label['NVIDIA 0'].value == 50
    assert by_label['GPU 0 VRAM'].value == 25.0
    assert by_label['GPU 0 VRAM'].detail == '2048 / 8192 MiB'


def test_nvidia_absent_is_empty(monkeypatch):
    monkeypatch.setattr(res.shutil, 'which', lambda name: None)
    assert ResourceCollector().nvidia() == []


def test_amd_reads_sysfs(monkeypatch):
    monkeypatch.setattr(res, 'Path', FakePath)
    monkeypatch.setattr(res.glob, 'glob',
                        lambda pattern: ['/sys/class/drm/card0']
                        if 'drm/card' in pattern else [])
    readings = ResourceCollector().amd()
    by_label = {r.label: r for r in readings}
    assert by_label['AMD card0'].value == 33
    assert by_label['AMD card0'].detail == 'N/A'
    assert by_label['GPU VRAM'].value == 25.0
    # GTT is reported alongside VRAM: on unified-memory APUs most of the
    # GPU working set lives in GTT, not the dedicated VRAM reservation.
    assert by_label['GPU GTT (system)'].value == 25.0
    assert by_label['GPU GTT (system)'].kind == 'vram'
    assert by_label['GPU GTT (system)'].detail == '2.9 KiB / 11.7 KiB'


def test_amd_omits_gtt_when_kernel_does_not_expose_it(monkeypatch):
    class NoGttPath(FakePath):
        def read_text(self) -> str:
            if 'gtt' in self.path:
                raise OSError('no gtt counters')
            return super().read_text()

    monkeypatch.setattr(res, 'Path', NoGttPath)
    monkeypatch.setattr(res.glob, 'glob',
                        lambda pattern: ['/sys/class/drm/card0']
                        if 'drm/card' in pattern else [])
    readings = ResourceCollector().amd()
    labels = {r.label for r in readings}
    assert 'GPU VRAM' in labels
    assert 'GPU GTT (system)' not in labels


def test_amd_ignores_non_amd_vendors(monkeypatch):
    class IntelPath(FakePath):
        def read_text(self) -> str:
            if self.path.endswith('/vendor'):
                return '0x8086\n'
            raise OSError

    monkeypatch.setattr(res, 'Path', IntelPath)
    monkeypatch.setattr(res.glob, 'glob',
                        lambda pattern: ['/sys/class/drm/card0']
                        if 'drm/card' in pattern else [])
    assert ResourceCollector().amd() == []


def test_read_all_reports_shared_flag(monkeypatch):
    monkeypatch.setattr(res, 'Path', FakePath)
    monkeypatch.setattr(res.glob, 'glob',
                        lambda pattern: ['/sys/class/drm/card0']
                        if 'drm/card' in pattern else [])
    monkeypatch.setattr(res.shutil, 'which', lambda name: None)
    readings, shared = ResourceCollector().read_all()
    assert shared is True  # An AMD card is present.
    assert any(r.label == 'AMD card0' for r in readings)

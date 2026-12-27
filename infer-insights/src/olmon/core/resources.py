"""Linux CPU, memory and GPU resource collection.

Readings describe the host on which OLMON runs, not necessarily the host that
serves the Ollama API. Collection uses the standard library, ``nvidia-smi``
when present and AMD DRM/sysfs counters where available.
"""
from __future__ import annotations

import glob
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from olmon.core.formatting import size
from olmon.core.models import ResourceReading


def read(path: str) -> Optional[int]:
    """Read an integer sysfs value when available.

    Args:
        path: The sysfs attribute path.

    Returns:
        The parsed integer, or ``None`` when unreadable.
    """
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return None


class ResourceCollector:
    """Track successive CPU readings and collect available resource telemetry."""

    def __init__(self) -> None:
        """Initialise with no previous CPU sample."""
        self.cpu_previous: Optional[tuple[int, int]] = None

    def cpu_ram(self) -> list[ResourceReading]:
        """Read system CPU and RAM utilisation from ``/proc``.

        Returns:
            CPU and RAM readings; unknown when the counters are unavailable.
        """
        readings: list[ResourceReading] = []
        try:
            vals = [int(x) for x in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
            total, idle = sum(vals[:8]), vals[3] + vals[4]
            cpu: Optional[float] = None
            if self.cpu_previous and total > self.cpu_previous[0]:
                cpu = 100 * (1 - (idle - self.cpu_previous[1]) / (total - self.cpu_previous[0]))
            self.cpu_previous = total, idle
            mem = {m.group(1): int(m.group(2)) * 1024
                   for m in re.finditer(r'^(\w+):\s+(\d+)', Path('/proc/meminfo').read_text(), re.M)}
            used, totalmem = mem['MemTotal'] - mem['MemAvailable'], mem['MemTotal']
            readings.append(ResourceReading('CPU', cpu, '', 'cpu'))
            readings.append(ResourceReading(
                'System RAM', 100 * used / totalmem, f'{size(used)} / {size(totalmem)}', 'ram'))
        except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError):
            readings.append(ResourceReading('CPU', None, '', 'cpu'))
            readings.append(ResourceReading('System RAM', None, '', 'ram'))
        return readings

    def nvidia(self) -> list[ResourceReading]:
        """Read NVIDIA GPU utilisation, temperature and memory.

        Returns:
            Per-GPU utilisation and VRAM readings when ``nvidia-smi`` exists.
        """
        readings: list[ResourceReading] = []
        nvidia = shutil.which('nvidia-smi')
        if not nvidia:
            return readings
        try:
            output = subprocess.run(
                [nvidia, '--query-gpu=index,utilization.gpu,memory.used,memory.total,temperature.gpu',
                 '--format=csv,noheader,nounits'],
                capture_output=True, text=True, timeout=2, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return [ResourceReading('NVIDIA GPU', None, '', 'gpu')]
        for row in output.splitlines():
            fields = [x.strip() for x in row.split(',')]
            if len(fields) != 5:
                continue
            def number(s: str) -> Optional[float]:
                try:
                    return float(s)
                except ValueError:
                    return None

            gpu, used, total, temp = map(number, fields[1:])
            pct = 100 * used / total if used is not None and total else None
            readings.append(ResourceReading(f'NVIDIA {fields[0]}', gpu, f'{fields[4]} C', 'gpu'))
            readings.append(ResourceReading(
                f'GPU {fields[0]} VRAM', pct, f'{fields[2]} / {fields[3]} MiB', 'vram'))
        return readings

    def amd(self) -> list[ResourceReading]:
        """Read AMD GPU busy, temperature and memory from DRM/sysfs.

        Dedicated VRAM and GTT are reported separately: on unified-memory
        APUs (for example Strix Halo) the dedicated VRAM reservation is
        tiny while most GPU working sets live in GTT, which is system RAM
        mapped for GPU access. Reporting VRAM alone would understate GPU
        memory use by orders of magnitude there.

        Returns:
            Per-card utilisation, VRAM and (when the kernel exposes them)
            GTT readings.
        """
        readings: list[ResourceReading] = []
        for card in sorted(glob.glob('/sys/class/drm/card[0-9]*')):
            device = card + '/device'
            try:
                vendor = Path(device + '/vendor').read_text().strip()
            except OSError:
                continue
            if vendor != '0x1002':
                continue
            busy, used, total = (read(device + '/' + x) for x in (
                'gpu_busy_percent', 'mem_info_vram_used', 'mem_info_vram_total'))
            gtt_used = read(device + '/mem_info_gtt_used')
            gtt_total = read(device + '/mem_info_gtt_total')
            temps = glob.glob(device + '/hwmon/hwmon*/temp1_input')
            temp = read(temps[0]) if temps else None
            pct = 100 * used / total if used is not None and total else None
            readings.append(ResourceReading(
                f"AMD {Path(card).name}", busy,
                f'{temp / 1000:.0f} C' if temp is not None else 'N/A', 'gpu'))
            readings.append(ResourceReading(
                'GPU VRAM', pct, f'{size(used)} / {size(total)}', 'vram'))
            if gtt_total:
                gtt_pct = (100 * gtt_used / gtt_total
                           if gtt_used is not None else None)
                readings.append(ResourceReading(
                    'GPU GTT (system)', gtt_pct,
                    f'{size(gtt_used)} / {size(gtt_total)}', 'vram'))
        return readings

    def read_all(self) -> tuple[list[ResourceReading], bool]:
        """Collect every available resource reading.

        Returns:
            The readings and a flag indicating shared AMD system RAM.
        """
        readings = self.cpu_ram() + self.nvidia() + self.amd()
        shared = any(r.label.startswith('AMD') for r in readings)
        return readings, shared

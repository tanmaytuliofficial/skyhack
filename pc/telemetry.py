"""Real PC telemetry collector using psutil — zero fake or simulated numbers."""

from __future__ import annotations

import time
from pathlib import Path

import psutil

from shared.schemas import TelemetryPayload


class TelemetryCollector:
    def __init__(self) -> None:
        self._start_time = time.time()
        self._last_net = psutil.net_io_counters()
        self._last_net_ts = time.time()
        # Prime CPU percent calculation without blocking
        psutil.cpu_percent(interval=None)

    def snapshot(
        self,
        pi_online: bool = False,
        pi_device_id: str | None = None,
        pi_last_seen: float | None = None,
    ) -> TelemetryPayload:
        now = time.time()
        cpu = float(psutil.cpu_percent(interval=None))
        vm = psutil.virtual_memory()
        ram_total_gb = round(vm.total / (1024**3), 2)
        ram_used_gb = round(vm.used / (1024**3), 2)

        def free_gb(drive: str) -> float:
            p = Path(drive)
            if not p.exists():
                return 0.0
            try:
                return round(psutil.disk_usage(str(p)).free / (1024**3), 2)
            except OSError:
                return 0.0

        net = psutil.net_io_counters()
        dt = max(now - self._last_net_ts, 0.001)
        sent_kbps = round(((net.bytes_sent - self._last_net.bytes_sent) / 1024.0) / dt, 1)
        recv_kbps = round(((net.bytes_recv - self._last_net.bytes_recv) / 1024.0) / dt, 1)
        self._last_net = net
        self._last_net_ts = now

        return TelemetryPayload(
            cpu_percent=round(cpu, 1),
            ram_percent=round(float(vm.percent), 1),
            ram_used_gb=ram_used_gb,
            ram_total_gb=ram_total_gb,
            disk_c_free_gb=free_gb("C:\\"),
            disk_g_free_gb=free_gb("G:\\"),
            net_sent_kbps=max(sent_kbps, 0.0),
            net_recv_kbps=max(recv_kbps, 0.0),
            uptime_sec=round(now - self._start_time, 1),
            pc_online=True,
            pi_online=pi_online,
            pi_device_id=pi_device_id,
            pi_last_seen=pi_last_seen,
        )

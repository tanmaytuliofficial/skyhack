"""Real async timers & reminders with Windows chime + live callback notification."""

from __future__ import annotations

import asyncio
import time
import winsound
from dataclasses import dataclass
from typing import Awaitable, Callable


@dataclass
class ActiveTimer:
    timer_id: int
    label: str
    total_sec: int
    end_ts: float
    task: asyncio.Task | None = None


class TimerManager:
    def __init__(self, on_fire: Callable[[ActiveTimer], Awaitable[None]]) -> None:
        self._on_fire = on_fire
        self._next_id = 1
        self._timers: dict[int, ActiveTimer] = {}

    def start_timer(self, seconds: int, label: str = "Timer") -> ActiveTimer:
        secs = max(1, min(int(seconds), 24 * 3600))
        tid = self._next_id
        self._next_id += 1
        clean_label = (label or "Timer").strip() or "Timer"
        t = ActiveTimer(timer_id=tid, label=clean_label, total_sec=secs, end_ts=time.time() + secs)

        async def _wait() -> None:
            try:
                await asyncio.sleep(secs)
                self._timers.pop(tid, None)
                try:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    pass
                await self._on_fire(t)
            except asyncio.CancelledError:
                self._timers.pop(tid, None)

        t.task = asyncio.create_task(_wait())
        self._timers[tid] = t
        return t

    def cancel_all(self) -> int:
        count = len(self._timers)
        for t in list(self._timers.values()):
            if t.task and not t.task.done():
                t.task.cancel()
        self._timers.clear()
        return count

    def status_summary(self) -> str:
        if not self._timers:
            return "No active timers."
        now = time.time()
        parts = []
        for t in sorted(self._timers.values(), key=lambda x: x.end_ts):
            rem = max(0, int(round(t.end_ts - now)))
            m, s = divmod(rem, 60)
            h, m = divmod(m, 60)
            clock = f"{h}h {m}m {s}s" if h else (f"{m}m {s}s" if m else f"{s}s")
            parts.append(f"{t.label}: {clock} left")
        return " | ".join(parts)

    def active_count(self) -> int:
        return len(self._timers)

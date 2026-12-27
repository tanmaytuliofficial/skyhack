"""Optional physical K1/K2/K3 hardware button listener for the 3.2-inch LCD32 blue PCB.

Safe no-op when `gpiozero` is not installed or GPIO pins are unavailable.
Default pin mapping (override via env vars if your PCB differs):
  K1 (GPIO 17): Toggle Mic Mute / Listen
  K2 (GPIO 22): Toggle Desk Clock Mode
  K3 (GPIO 27): Emergency STOP on PC
"""

from __future__ import annotations

import os
from typing import Callable


class LCDButtonListener:
    def __init__(
        self,
        on_k1_mute: Callable[[], None],
        on_k2_clock: Callable[[], None],
        on_k3_stop: Callable[[], None],
    ) -> None:
        self._buttons: list = []
        self.enabled = False
        try:
            from gpiozero import Button
        except Exception:
            return

        pins = {
            "K1": (int(os.getenv("BUDDY_K1_PIN", "17")), on_k1_mute),
            "K2": (int(os.getenv("BUDDY_K2_PIN", "22")), on_k2_clock),
            "K3": (int(os.getenv("BUDDY_K3_PIN", "27")), on_k3_stop),
        }
        for name, (pin, handler) in pins.items():
            try:
                btn = Button(pin, pull_up=True, bounce_time=0.2)
                btn.when_pressed = handler
                self._buttons.append(btn)
                self.enabled = True
            except Exception:
                continue

    def close(self) -> None:
        for b in self._buttons:
            try:
                b.close()
            except Exception:
                pass
        self._buttons.clear()

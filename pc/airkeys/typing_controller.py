"""AirKeys Phase 2 — Pinch typing controller with debounce, Shift/Space/Backspace/Enter, & instant kill switch.

- Typing is ALWAYS OFF by default (`typing_enabled=False`)!
- Reuses BUDDY's exact pinch hysteresis from pc/static/gesture_math.js (< 0.25 down, > 0.40 up).
- Supports local PC typing via `pynput` OR remote Raspberry Pi USB HID forwarding via callback sink.
- Instant kill switch: `emergency_stop()` (bound to F9 global hotkey & window Esc/F9).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

# Reused constants from BUDDY pc/static/gesture_math.js
PINCH_ON_THRESHOLD = 0.25
PINCH_OFF_THRESHOLD = 0.40
DEFAULT_DEBOUNCE_MS = 220


class KeyEventSink:
    """Abstraction wrapping local pynput keyboard output (can also forward to Pi USB HID)."""

    def __init__(self, hid_client: Any = None, enable_local: bool = True) -> None:
        self.hid_client = hid_client
        self.enable_local = enable_local
        self._kb = None
        self._Key = None
        if enable_local:
            from pynput.keyboard import Controller, Key

            self._kb = Controller()
            self._Key = Key

    def _resolve_pynput(self, token: str):
        if self._Key is None:
            return token
        special = {
            "space": self._Key.space,
            "backspace": self._Key.backspace,
            "enter": self._Key.enter,
            "tab": self._Key.tab,
            "caps_lock": self._Key.caps_lock,
            "shift": self._Key.shift,
            "esc": self._Key.esc,
        }
        return special.get(token, token)

    def tap_key(self, key_token: str, shifted_char: str = "", shift_active: bool = False) -> None:
        if self.hid_client is not None:
            self.hid_client.send_key(key_token, action="tap", shift=shift_active)
            return
        if not self.enable_local or self._kb is None:
            return
        if key_token in ("space", "backspace", "enter", "tab", "caps_lock"):
            k = self._resolve_pynput(key_token)
            self._kb.press(k)
            self._kb.release(k)
        elif shift_active and shifted_char:
            self._kb.type(shifted_char)
        elif len(key_token) == 1:
            self._kb.type(key_token)

    def release_all(self) -> None:
        if self.hid_client is not None:
            self.hid_client.release_all()
        if self.enable_local and self._kb is not None and self._Key is not None:
            try:
                self._kb.release(self._Key.shift)
            except Exception:
                pass


class AirKeysTypingController:
    """Stateful per-hand pinch-to-key controller with debounce, sticky Shift, & instant kill."""

    def __init__(
        self,
        sink: Any = None,
        debounce_ms: int = DEFAULT_DEBOUNCE_MS,
        pinch_on: float = PINCH_ON_THRESHOLD,
        pinch_off: float = PINCH_OFF_THRESHOLD,
    ) -> None:
        self.sink = sink
        self.debounce_sec = max(0.06, float(debounce_ms) / 1000.0)
        self.pinch_on = float(pinch_on)
        self.pinch_off = float(pinch_off)

        # SAFETY: typing is ALWAYS OFF by default!
        self.typing_enabled: bool = False
        self.shift_sticky: bool = False
        self.caps_active: bool = False
        self.last_typed_label: str = ""
        self.last_typed_ts: float = 0.0
        self.typed_history: list[str] = []

        self._hand_pinched: dict[int, bool] = {}
        self._last_key_ts: dict[str, float] = {}
        self._lock = threading.Lock()
        self._hotkeys = None

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.typing_enabled = bool(enabled)
            if not self.typing_enabled:
                self.shift_sticky = False
                self._hand_pinched.clear()
                if self.sink is not None:
                    self.sink.release_all()

    def toggle_enabled(self) -> bool:
        with self._lock:
            self.typing_enabled = not self.typing_enabled
            if not self.typing_enabled:
                self.shift_sticky = False
                self._hand_pinched.clear()
                if self.sink is not None:
                    self.sink.release_all()
            return self.typing_enabled

    def emergency_stop(self) -> None:
        """Instant kill switch: halts all typing immediately & releases any modifier."""
        self.set_enabled(False)

    def start_global_hotkeys(
        self,
        on_toggle: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        """Bind F8 = toggle typing ON/OFF, F9 = INSTANT STOP (works from any focused app!)."""
        try:
            from pynput import keyboard

            def _toggle() -> None:
                self.toggle_enabled()
                if on_toggle:
                    on_toggle()

            def _stop() -> None:
                self.emergency_stop()
                if on_stop:
                    on_stop()

            self._hotkeys = keyboard.GlobalHotKeys({"<f8>": _toggle, "<f9>": _stop})
            self._hotkeys.start()
        except Exception:
            self._hotkeys = None

    def stop_global_hotkeys(self) -> None:
        hk = self._hotkeys
        self._hotkeys = None
        if hk is not None:
            try:
                hk.stop()
            except Exception:
                pass

    def emit_key(self, key_dict: dict[str, Any] | None, now: float | None = None) -> str | None:
        """Emit a single debounced key press (called by pinch edge OR ESP32 piezo tap!)."""
        if key_dict is None:
            return None
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            if not self.typing_enabled:
                return None
            kid = str(key_dict.get("id", ""))
            token = str(key_dict.get("key", ""))
            if not kid or not token:
                return None

            last_t = self._last_key_ts.get(kid, -999.0)
            if (ts - last_t) < self.debounce_sec:
                return None
            self._last_key_ts[kid] = ts

            if token == "shift":
                self.shift_sticky = not self.shift_sticky
                self.last_typed_label = "SHIFT ON" if self.shift_sticky else "SHIFT OFF"
                self.last_typed_ts = ts
                return self.last_typed_label

            if token == "caps_lock":
                self.caps_active = not self.caps_active
                self.last_typed_label = "CAPS ON" if self.caps_active else "CAPS OFF"
                self.last_typed_ts = ts
                if self.sink is not None:
                    self.sink.tap_key("caps_lock", "", False)
                return self.last_typed_label

            shifted_char = str(key_dict.get("shifted", ""))
            is_alpha = len(token) == 1 and token.isalpha()
            use_shift = (self.shift_sticky ^ self.caps_active) if is_alpha else self.shift_sticky

            if self.sink is not None:
                self.sink.tap_key(token, shifted_char=shifted_char, shift_active=use_shift)

            emitted = shifted_char if (use_shift and shifted_char) else (
                " " if token == "space" else (f"<{token.upper()}>" if len(token) > 1 else token)
            )
            if self.shift_sticky:
                self.shift_sticky = False  # sticky Shift auto-releases after 1 character!

            self.last_typed_label = str(key_dict.get("label", token)) if not use_shift or len(token) > 1 else emitted
            self.last_typed_ts = ts
            self.typed_history.append(emitted)
            if len(self.typed_history) > 40:
                self.typed_history.pop(0)
            return emitted

    def update_hand_pinch(
        self,
        hand_idx: int,
        pinch_ratio: float,
        key_dict: dict[str, Any] | None,
        now: float | None = None,
    ) -> str | None:
        """Apply hysteresis pinch detection per hand and emit key ONLY on rising pinch edge."""
        ts = time.monotonic() if now is None else float(now)
        was = self._hand_pinched.get(hand_idx, False)
        is_now = (pinch_ratio <= self.pinch_off) if was else (pinch_ratio < self.pinch_on)
        self._hand_pinched[hand_idx] = is_now
        if (not was) and is_now:
            return self.emit_key(key_dict, now=ts)
        return None

    def clear_missing_hands(self, active_hand_ids: set[int]) -> None:
        for stale in [h for h in self._hand_pinched if h not in active_hand_ids]:
            del self._hand_pinched[stale]

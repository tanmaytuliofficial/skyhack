"""BUDDY Edge Voice Node — hands-free Auto-VAD mic streaming to PC Hub."""

from __future__ import annotations

import asyncio
import collections
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import websockets

from pi.config import load_pi_settings
from pi.voice.audio_stream import AudioPacketizer
from pi.voice.microphone import MicrophoneStream, compute_rms_and_peak
from pi.voice.vad import EnergyVAD
from pi.voice.wake_word import WakeWordDetector
from shared.protocol import HEARTBEAT_INTERVAL_SEC, MessageType
from shared.schemas import make_message


class PiVoiceNode:
    def __init__(self) -> None:
        self.cfg = load_pi_settings()
        if not self.cfg.auth_token:
            raise SystemExit("Missing SKYDIVE_AUTH_TOKEN in environment or ~/jarvis/.env file.")
        self.mic = MicrophoneStream(self.cfg.sample_rate, self.cfg.channels, self.cfg.block_size)
        self.vad = EnergyVAD(self.cfg.vad_threshold, self.cfg.silence_timeout_sec)
        self.packetizer = AudioPacketizer(self.cfg.sample_rate, self.cfg.channels)
        self.wake = WakeWordDetector(self.cfg.wake_word_enabled)
        self.auto_vad = not self.cfg.wake_word_enabled
        self.muted = False
        self.capturing = False
        self._preroll: collections.deque[bytes] = collections.deque(maxlen=4)

    async def _heartbeat_loop(self, ws) -> None:
        seq = 0
        while True:
            seq += 1
            await ws.send(json.dumps(make_message(MessageType.HEARTBEAT, {"ts": time.time()}, source="pi", seq=seq)))
            await asyncio.sleep(HEARTBEAT_INTERVAL_SEC)

    async def _receiver_loop(self, ws) -> None:
        async for raw in ws:
            msg = json.loads(raw)
            mtype = msg.get("type")
            if mtype == MessageType.START_LISTENING.value:
                self.muted = False
                self.capturing = True
                self.vad.reset()
                print("[MIC] Listening started from HUD.")
                await ws.send(
                    json.dumps(
                        make_message(
                            MessageType.AUDIO_START,
                            {"sample_rate": self.cfg.sample_rate, "channels": self.cfg.channels},
                            source="pi",
                        )
                    )
                )
            elif mtype == MessageType.STOP.value:
                self.capturing = False
                self.muted = True
                self.vad.reset()
                print("[MIC] Stopped/muted from HUD.")
            elif mtype == MessageType.TRANSCRIPT.value:
                print(f"[TRANSCRIPT] {msg.get('payload', {}).get('text', '')}")
            elif mtype == MessageType.ACTION_RESULT.value:
                print(f"[RESULT] {msg.get('payload', {}).get('message', '')}")

    async def _start_utterance(self, ws) -> None:
        self.capturing = True
        self.vad.reset()
        await ws.send(
            json.dumps(
                make_message(
                    MessageType.AUDIO_START,
                    {"sample_rate": self.cfg.sample_rate, "channels": self.cfg.channels},
                    source="pi",
                )
            )
        )
        # Send pre-roll so the first syllable is never cut off
        for old_pcm in list(self._preroll):
            pkt = self.packetizer.build_chunk(old_pcm)
            await ws.send(json.dumps(make_message(MessageType.AUDIO_CHUNK, pkt, source="pi", seq=pkt["seq"])))
        self._preroll.clear()

    async def _audio_loop(self, ws) -> None:
        import numpy as np

        while True:
            try:
                self.mic.start()
                # Sync actual opened sample rate (e.g. 48000 Hz on USB mics) to config & packetizer
                self.cfg.sample_rate = self.mic.sample_rate
                self.packetizer.sample_rate = self.mic.sample_rate
                break
            except Exception as exc:
                print(f"[MIC] Waiting for microphone ({exc})... plug in USB mic on Pi.")
                await asyncio.sleep(3.0)

        level_seq = 0
        speech_started_ts = 0.0
        print(
            f"[MIC] Active @ {self.cfg.sample_rate}Hz | "
            f"mode={'AUTO-VAD' if self.auto_vad else 'WAKE-WORD'} | "
            f"threshold={self.cfg.vad_threshold}"
        )
        try:
            while True:
                pcm = await asyncio.to_thread(self.mic.read_chunk, 0.25)
                if not pcm:
                    continue

                samples = np.frombuffer(pcm, dtype=np.int16)
                rms, peak = compute_rms_and_peak(samples)

                if self.capturing:
                    pkt = self.packetizer.build_chunk(pcm)
                    _, ended = self.vad.update(pkt["rms"])
                    await ws.send(json.dumps(make_message(MessageType.AUDIO_CHUNK, pkt, source="pi", seq=pkt["seq"])))
                    # Force flush if someone talks longer than 10s
                    if ended or (time.time() - speech_started_ts) > 10.0:
                        self.capturing = False
                        self.vad.reset()
                        await ws.send(json.dumps(make_message(MessageType.AUDIO_END, {}, source="pi")))
                        print("[MIC] Sent utterance to PC Hub.")
                else:
                    level_seq += 1
                    await ws.send(
                        json.dumps(
                            make_message(
                                MessageType.AUDIO_LEVEL,
                                {
                                    "rms": round(rms, 4),
                                    "peak": round(peak, 4),
                                    "is_speech": rms >= self.cfg.vad_threshold,
                                    "seq": level_seq,
                                },
                                source="pi",
                                seq=level_seq,
                            )
                        )
                    )
                    if self.muted:
                        continue
                    self._preroll.append(pcm)
                    if self.auto_vad and rms >= self.cfg.vad_threshold:
                        speech_started_ts = time.time()
                        self.vad.update(rms)
                        print(f"[MIC] Speech detected (rms={rms:.3f})...")
                        await self._start_utterance(ws)
                    elif self.wake.check(pcm):
                        speech_started_ts = time.time()
                        print("[MIC] Wake word detected!")
                        await self._start_utterance(ws)
        finally:
            self.mic.stop()

    async def run_forever(self) -> None:
        while True:
            try:
                print(f"Connecting to BUDDY PC Hub at {self.cfg.pc_ws_url}...")
                async with websockets.connect(self.cfg.pc_ws_url, ping_interval=20) as ws:
                    await ws.send(
                        json.dumps(
                            make_message(
                                MessageType.AUTH,
                                {
                                    "token": self.cfg.auth_token,
                                    "device_id": self.cfg.device_id,
                                    "device_type": "pi",
                                    "sample_rate": self.cfg.sample_rate,
                                    "channels": self.cfg.channels,
                                },
                                source="pi",
                            )
                        )
                    )
                    auth_resp = json.loads(await ws.recv())
                    if auth_resp.get("type") != MessageType.AUTH_OK.value:
                        print(f"Auth rejected: {auth_resp}")
                        await asyncio.sleep(self.cfg.reconnect_delay_sec)
                        continue

                    print("Authenticated with BUDDY PC Hub!")
                    loop = asyncio.get_running_loop()
                    buttons = None
                    try:
                        from pi.buttons import LCDButtonListener
                        _clock_on = [False]

                        def _k1_toggle_mute():
                            self.muted = not self.muted
                            print(f"[BTN K1] Mic {'MUTED' if self.muted else 'UNMUTED'}")

                        def _k2_toggle_clock():
                            _clock_on[0] = not _clock_on[0]
                            cmd = "clock mode" if _clock_on[0] else "normal mode"
                            asyncio.run_coroutine_threadsafe(
                                ws.send(json.dumps(make_message(MessageType.COMMAND, {"text": cmd}, source="pi"))),
                                loop,
                            )

                        def _k3_stop():
                            self.capturing = False
                            self.vad.reset()
                            asyncio.run_coroutine_threadsafe(
                                ws.send(json.dumps(make_message(MessageType.STOP, {}, source="pi"))),
                                loop,
                            )
                            print("[BTN K3] Emergency STOP sent!")

                        buttons = LCDButtonListener(_k1_toggle_mute, _k2_toggle_clock, _k3_stop)
                        if buttons.enabled:
                            print("[BTN] Physical K1/K2/K3 buttons active!")
                    except Exception:
                        buttons = None
                    try:
                        tasks = [
                            asyncio.create_task(self._heartbeat_loop(ws)),
                            asyncio.create_task(self._receiver_loop(ws)),
                            asyncio.create_task(self._audio_loop(ws)),
                        ]
                        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
                        for p in pending:
                            p.cancel()
                        for d in done:
                            if d.exception():
                                raise d.exception()
                    finally:
                        if buttons is not None:
                            buttons.close()
            except Exception as exc:
                print(f"Connection lost ({exc}). Reconnecting in {self.cfg.reconnect_delay_sec}s...")
                await asyncio.sleep(self.cfg.reconnect_delay_sec)


if __name__ == "__main__":
    asyncio.run(PiVoiceNode().run_forever())

"""SKYDIVE PC Hub — persistent aiohttp server for Windows 11 + Raspberry Pi 4."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import secrets
import shutil
import subprocess
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import WSMsgType, web
from pydantic import ValidationError

from pc.agents.browser_agent import BrowserAgent
from pc.agents.file_agent import FileAgent
from pc.agents.memory_agent import MemoryAgent
from pc.agents.system_agent import SystemAgent
from pc.ai.cloud_provider import OptionalCloudProvider
from pc.ai.local_provider import LocalAIProvider
from pc.auth import redact_secret, verify_token
from pc.automation.action_verifier import ActionVerifier
from pc.automation.browser_controller import BrowserController
from pc.automation.safety import SafetyGuard
from pc.automation.vision_grounding import VisionGrounder
from pc.automation.windows_controller import WindowsController
from pc.command_router import CommandRouter
from pc.config import CACHE_DIR, Settings, load_settings
from pc.memory.conversation_store import ConversationStore
from pc.memory.database import init_database
from pc.memory.preferences import PreferencesStore
from pc.telemetry import TelemetryCollector
from pc.websocket_manager import ConnectedDevice, WebSocketManager
from shared.protocol import CONNECTION_TIMEOUT_SEC, MessageType, SystemState
from shared.schemas import AudioChunkPayload, AudioLevelPayload, AuthPayload, Envelope, make_message

STATIC_DIR = Path(__file__).resolve().parent / "static"
MOBILE_DIR = Path(__file__).resolve().parent / "mobile"


class LocalTranscriber:
    """Lazy-loaded local STT using faster-whisper (tiny.en int8, cache redirected inside app folder)."""

    def __init__(self, model_name: str = "tiny.en") -> None:
        self.model_name = model_name
        self._model = None

    def transcribe_pcm(self, pcm_bytes: bytes, sample_rate: int = 16000) -> str:
        if not pcm_bytes or len(pcm_bytes) < int(sample_rate * 2 * 0.25):
            return ""
        # Check RMS energy to ignore silence/empty audio
        samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
        if rms < 0.008:
            return ""

        wav_path = CACHE_DIR / "temp" / "pi_utterance.wav"
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)

        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type="int8",
                download_root=str(CACHE_DIR / "hf"),
            )
        segments, _ = self._model.transcribe(str(wav_path), beam_size=1, vad_filter=True)
        return " ".join(s.text.strip() for s in segments).strip()

    def transcribe_media_bytes(self, media_bytes: bytes, suffix: str = ".webm", sample_rate: int = 16000) -> str:
        """Convert browser-recorded WebM/Ogg/WAV audio to 16 kHz mono PCM via ffmpeg and transcribe."""
        if not media_bytes:
            return ""
        ffmpeg = shutil.which("ffmpeg") or r"G:\shorts\tools\ffmpeg\bin\ffmpeg.exe"
        if not Path(ffmpeg).exists():
            raise RuntimeError("ffmpeg not found.")
        in_path = CACHE_DIR / "temp" / f"pc_mic_in{suffix}"
        wav_path = CACHE_DIR / "temp" / "pc_mic_16k.wav"
        in_path.parent.mkdir(parents=True, exist_ok=True)
        in_path.write_bytes(media_bytes)
        subprocess.run(
            [ffmpeg, "-y", "-i", str(in_path), "-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s16le", str(wav_path)],
            check=True,
            capture_output=True,
            creationflags=0x08000000,
        )
        with wave.open(str(wav_path), "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
        return self.transcribe_pcm(pcm, sample_rate=sample_rate)


class SkydiveHub:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self._setup_logging()

        self.conn = init_database(self.settings.db_path)
        self.store = ConversationStore(self.conn)
        self.prefs = PreferencesStore(self.conn)
        self.telemetry = TelemetryCollector()
        self.safety = SafetyGuard(
            approved_dirs=self.settings.approved_dirs,
            audit_log_path=self.settings.audit_log_path,
            secret_token=self.settings.auth_token,
        )
        self.win = WindowsController()
        self.vision = VisionGrounder(
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_vision_model,
            nvidia_api_key=self.settings.nvidia_api_key,
            nvidia_model=self.settings.nvidia_vision_model,
        )
        self.browser = BrowserController(self.win, self.vision)
        self.verifier = ActionVerifier(self.win)
        if (
            (self.settings.cloud_provider != "none" and self.settings.cloud_api_key)
            or self.settings.nvidia_api_key
            or self.settings.gemini_api_key
        ):
            self.ai = OptionalCloudProvider(
                provider=self.settings.cloud_provider,
                api_key=self.settings.cloud_api_key,
                model=self.settings.cloud_model,
                gemini_api_key=self.settings.gemini_api_key,
                nvidia_api_key=self.settings.nvidia_api_key,
                nvidia_model=self.settings.nvidia_chat_model,
            )
        else:
            self.ai = LocalAIProvider()
        from pc.ai.gemini_audio import GeminiAudioSTT
        self.gemini_stt = GeminiAudioSTT(self.settings.gemini_api_key, self.settings.gemini_vision_model)
        self._stt_cooldown: dict[str, float] = {}
        self._mobile_sessions: dict[str, float] = {}
        self._mobile_fail_log: dict[str, list[float]] = {}
        self._mobile_ws_by_sess: dict[str, set[web.WebSocketResponse]] = {}
        from pc.relay_client import CloudRelayClient
        self.relay = CloudRelayClient(
            relay_url=self.settings.relay_url,
            device_code=self.settings.device_code,
            pc_secret=self.settings.pc_secret,
            pin=self.settings.mobile_pin,
            device_name="",
            on_command=lambda txt: self.execute_command(txt, source="phone"),
            on_action=self._handle_gesture_action,
            on_click_norm=self._click_primary_norm,
            get_telemetry=lambda: self.telemetry.snapshot(
                pi_online=self.ws_mgr.pi_online,
                pi_device_id=self.ws_mgr.pi_device.device_id if self.ws_mgr.pi_device else None,
                pi_last_seen=self.ws_mgr.pi_device.last_heartbeat if self.ws_mgr.pi_device else None,
            ).model_dump(),
        )
        from pc.overlay import FloatingPillOverlay
        from pc.spotlight import ScreenSpotlightOverlay
        from pc.timers import TimerManager
        from pc.hotkey import GlobalHotkeyListener
        from pc.tts import BuddySpeaker
        from pc.workflows import WorkflowRecorder

        self.overlay = FloatingPillOverlay(on_close=self._cancel_voice_from_overlay)
        self.spotlight = ScreenSpotlightOverlay()
        self.workflows = WorkflowRecorder(self.conn)
        self._tts_mute_until: float = 0.0
        self.speaker = BuddySpeaker(
            cache_dir=self.settings.root_dir / "cache" / "temp",
            gemini_api_key=self.settings.gemini_api_key,
            on_speaking=self._on_tts_state_change,
        )
        self.timers = TimerManager(on_fire=self._on_timer_fired)
        self.hotkey = GlobalHotkeyListener(on_trigger=self._on_global_hotkey)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._hotkey_active = False
        self._hotkey_task: asyncio.Task | None = None
        self._airkeys_proc: Any = None
        import ssl
        import httpx
        import truststore
        self._stt_ssl = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._stt_http = httpx.Client(
            verify=self._stt_ssl,
            timeout=6.0,
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=6),
        )
        self.router = CommandRouter(
            ai=self.ai,
            safety=self.safety,
            store=self.store,
            system_agent=SystemAgent(self.win, self.verifier, self.telemetry),
            browser_agent=BrowserAgent(self.browser),
            file_agent=FileAgent(self.safety, self.win, self.settings.root_dir),
            memory_agent=MemoryAgent(self.store, self.ai),
            prefs=self.prefs,
            timers=self.timers,
            workflows=self.workflows,
            spotlight=self.spotlight,
        )
        self.ws_mgr = WebSocketManager()
        self.transcriber = LocalTranscriber(self.settings.whisper_model)
        self._groq_client = None
        self._audio_buffer = bytearray()
        self._audio_sample_rate = self.settings.sample_rate
        self._telemetry_task: asyncio.Task | None = None

    def _setup_logging(self) -> None:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[
                logging.FileHandler(str(self.settings.log_path), encoding="utf-8"),
                logging.StreamHandler(),
            ],
        )
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        self.log = logging.getLogger("skydive.hub")

    def _log_event(self, level: str, msg: str) -> dict[str, Any]:
        safe = redact_secret(msg, self.settings.auth_token)
        getattr(self.log, "warning" if level == "warn" else ("error" if level == "error" else "info"))(safe)
        return self.ws_mgr.add_log(level, safe)

    async def emit_log(self, level: str, msg: str) -> None:
        entry = self._log_event(level, msg)
        await self.ws_mgr.broadcast_hud(MessageType.LOG, entry)

    async def execute_command(self, text: str, source: str = "hud", confirmed: bool = False) -> dict[str, Any]:
        self.safety.clear_stop() if text.strip().lower() not in ("stop", "ruk", "ruk ja") else None
        self.ws_mgr.current_command = text

        # Multi-step agent loop ("Open YouTube, search lo-fi beats, play 2nd video and scroll down")
        from pc.command_router import split_multistep_command
        steps = split_multistep_command(text)

        # Autonomous AI Planner fallback for messy natural multi-action Hinglish/English goals!
        low_t = text.strip().lower()
        looks_compound = bool(
            len(steps) == 1
            and not re.match(r"^(?:what|who|where|when|why|how|which|define|explain|tell me about|type|write|dictate)\b", low_t)
            and re.search(r"\b(?:and|aur|then|uske\s+baad|ke\s+baad|after\s+that)\b|,", low_t)
        )
        if looks_compound and hasattr(self.router.ai, "plan_steps"):
            try:
                wins = self.router.agents["system_agent"].win.list_windows()
                o_titles = [w["title"] for w in wins[:8]]
                planned = await self.router.ai.plan_steps(
                    text,
                    active_window=o_titles[0] if o_titles else "",
                    open_windows=o_titles,
                )
            except Exception:
                planned = []
            if len(planned) > 1:
                await self.emit_log("info", f"[{source.upper()}] AI Plan ({len(planned)} steps): {text}")
                summaries: list[str] = []
                last_res: dict[str, Any] = {"ok": True}
                for idx, sc in enumerate(planned, 1):
                    if self.safety.stopped:
                        last_res = {"ok": True, "stopped": True, "message": "STOPPED mid-plan"}
                        break
                    check = self.safety.check_tool(sc.intent, {"app": sc.target, "path": sc.target}, confirmed=confirmed)
                    if not check.allowed:
                        last_res = {"ok": False, "message": check.reason, "requires_confirmation": check.requires_confirmation}
                        await self.emit_log("warn", f"[Plan {idx}/{len(planned)}] Blocked: {check.reason}")
                        break
                    await self.ws_mgr.set_state(SystemState.EXECUTING, f"Plan {idx}/{len(planned)}: {sc.intent} {sc.target}".strip())
                    from pc.command_router import INTENT_AGENT_MAP
                    ag = self.router.agents.get(INTENT_AGENT_MAP.get(sc.intent, sc.agent), self.router.agents["memory_agent"])
                    ok, msg = (await ag.execute(sc, pi_online=self.ws_mgr.pi_online)) if ag.name == "system_agent" else (await ag.execute(sc))
                    self.router._remember_step(text, sc.intent, sc.target, msg)
                    summaries.append(msg)
                    last_res = {"ok": ok, "agent": ag.name, "intent": sc.model_dump(), "message": msg, "expression": "HAPPY" if ok else "ERROR"}
                    await self.emit_log("info" if ok else "error", f"[Plan {idx}/{len(planned)}] {msg}")
                    if not ok:
                        break
                    await asyncio.sleep(0.25 if last_res.get("intent", {}).get("intent") not in ("open_url", "open_application", "compose_email") else 0.50)
                last_res["steps"] = summaries
                last_res["message"] = f"Done ({len(summaries)}/{len(planned)}): " + last_res.get("message", "")
                await self.ws_mgr.broadcast_hud(MessageType.ACTION_RESULT, last_res)
                await self.ws_mgr.set_state(SystemState.STANDBY if last_res.get("ok") else SystemState.ERROR, "Ready" if last_res.get("ok") else last_res.get("message", "Plan failed"))
                return last_res

        if len(steps) > 1:
            await self.emit_log("info", f"[{source.upper()}] Multi-step ({len(steps)} steps): {text}")
            summaries: list[str] = []
            last_res: dict[str, Any] = {"ok": True}
            for idx, step_text in enumerate(steps, 1):
                if self.safety.stopped:
                    summaries.append("STOPPED mid-sequence")
                    last_res = {"ok": True, "stopped": True, "message": "STOPPED mid-sequence"}
                    break
                await self.ws_mgr.set_state(SystemState.EXECUTING, f"Step {idx}/{len(steps)}: {step_text}")
                last_res = await self.router.route(
                    text=step_text,
                    source=source,
                    confirmed=confirmed,
                    pi_online=self.ws_mgr.pi_online,
                )
                summaries.append(last_res.get("message", step_text))
                await self.emit_log("info" if last_res.get("ok") else "error", f"[Step {idx}/{len(steps)}] {last_res.get('message', '')}")
                if not last_res.get("ok") or last_res.get("stopped"):
                    break
                await asyncio.sleep(0.25 if last_res.get("intent", {}).get("intent") not in ("open_url", "open_application", "compose_email") else 0.50)
            last_res["steps"] = summaries
            last_res["message"] = f"Done ({len(summaries)}/{len(steps)}): " + last_res.get("message", "")
            await self.ws_mgr.broadcast_hud(MessageType.ACTION_RESULT, last_res)
            if not last_res.get("hold_expression"):
                await self.ws_mgr.set_state(SystemState.STANDBY, "Ready")
            return last_res

        await self.ws_mgr.set_state(SystemState.PLANNING, f"Routing: {text}")
        await self.emit_log("info", f"[{source.upper()}] Command: {text}")

        await self.ws_mgr.set_state(SystemState.EXECUTING, text)
        t_cmd = time.perf_counter()
        result = await self.router.route(
            text=text,
            source=source,
            confirmed=confirmed,
            pi_online=self.ws_mgr.pi_online,
        )
        cmd_ms = int((time.perf_counter() - t_cmd) * 1000)
        level = "info" if result.get("ok") else "error"
        await self.emit_log(level, f"{result.get('message', 'Done.')} ({cmd_ms}ms)")
        answer_msg = str(result.get("message", "Done.")).strip()

        # Feature #4: Replay saved workflow steps sequentially with SafetyGuard STOP check
        wf_steps = result.get("workflow_steps")
        if isinstance(wf_steps, list) and wf_steps:
            wf_name = str(result.get("workflow_name", "workflow"))
            self.overlay.show(f"Workflow: {wf_name} ({len(wf_steps)} steps)", kind="thinking", duration_ms=0)
            await self.emit_log("info", f"[WORKFLOW] Replaying '{wf_name}' ({len(wf_steps)} steps)")
            ran = 0
            last_wf_res: dict[str, Any] = result
            for idx, st in enumerate(wf_steps, 1):
                if self.safety.stopped:
                    last_wf_res = {"ok": True, "stopped": True, "message": f"Workflow '{wf_name}' stopped at step {idx}."}
                    break
                cmd_s = str(st.get("cmd", "")).strip()
                if not cmd_s:
                    continue
                await self.ws_mgr.set_state(SystemState.EXECUTING, f"Workflow {wf_name} ({idx}/{len(wf_steps)}): {cmd_s}")
                self.overlay.show(f"{wf_name} {idx}/{len(wf_steps)}: {cmd_s}", kind="thinking", duration_ms=0)
                last_wf_res = await self.router.route(
                    text=cmd_s,
                    source="workflow",
                    confirmed=confirmed,
                    pi_online=self.ws_mgr.pi_online,
                )
                ran += 1
                await self.emit_log("info" if last_wf_res.get("ok") else "warn", f"[WF {idx}/{len(wf_steps)}] {last_wf_res.get('message', '')}")
                if not last_wf_res.get("ok") or last_wf_res.get("stopped"):
                    break
                await asyncio.sleep(0.45)
            self.workflows.bump_run_count(wf_name)
            answer_msg = f"Workflow '{wf_name}' done ({ran}/{len(wf_steps)} steps)."
            result = {**last_wf_res, "agent": "workflow_recorder", "message": answer_msg, "workflow_name": wf_name, "show_answer": True}

        # Feature #4: Auto-capture successful commands while a workflow recording is active
        elif self.workflows.is_recording and source != "workflow" and result.get("ok"):
            rec_intent = str((result.get("intent") or {}).get("intent", ""))
            rec_target = str((result.get("intent") or {}).get("target", ""))
            added, n_steps = self.workflows.record_step(text, intent=rec_intent, target=rec_target)
            if added:
                await self.emit_log("info", f"[REC {n_steps}] Added '{text}' to workflow '{self.workflows.recording_name}'")
                answer_msg = f"[REC {n_steps}] {answer_msg}"

        await self.ws_mgr.broadcast_hud(MessageType.ACTION_RESULT, result)
        self.overlay.show(
            answer_msg,
            kind="ok" if result.get("ok") else "error",
            duration_ms=2600 if self._hotkey_active else 3800,
            auto_hold=True,
        )
        # Read aloud the exact text displayed in the Dynamic Island (never on STOP)!
        if result.get("stopped"):
            self.speaker.stop()
        elif answer_msg and source != "phone":
            self.speaker.speak(answer_msg)

        if result.get("stopped"):
            await self.ws_mgr.set_state(SystemState.STANDBY, "STOP active")
        elif result.get("ok"):
            # Don't immediately stomp a rich expression or Q&A answer on the Pi visor HUD
            if result.get("hold_expression") or result.get("show_answer"):
                self.ws_mgr.state = SystemState.STANDBY
            else:
                await self.ws_mgr.set_state(SystemState.STANDBY, "Ready")
        else:
            await self.ws_mgr.set_state(SystemState.ERROR, result.get("message", "Action failed"))
        return result

    async def _telemetry_loop(self) -> None:
        while True:
            try:
                pi = self.ws_mgr.pi_device
                if pi and (time.time() - pi.last_heartbeat) > CONNECTION_TIMEOUT_SEC:
                    await self.emit_log("warn", f"Pi heartbeat timeout: {pi.device_id}")
                    await pi.ws.close()
                    self.ws_mgr.unregister_pi(pi.ws)

                snap = self.telemetry.snapshot(
                    pi_online=self.ws_mgr.pi_online,
                    pi_device_id=self.ws_mgr.pi_device.device_id if self.ws_mgr.pi_device else None,
                    pi_last_seen=self.ws_mgr.pi_device.last_heartbeat if self.ws_mgr.pi_device else None,
                )
                await self.ws_mgr.broadcast_hud(MessageType.TELEMETRY, snap.model_dump())
            except Exception as exc:
                self.log.error("Telemetry loop error: %s", exc)
            await asyncio.sleep(1.0)

    # ---- HTTP Handlers ----
    async def handle_index(self, _request: web.Request) -> web.FileResponse:
        resp = web.FileResponse(STATIC_DIR / "index.html")
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp

    async def handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "state": self.ws_mgr.state.value,
                "pi_online": self.ws_mgr.pi_online,
                "hud_clients": len(self.ws_mgr.hud_clients),
            }
        )

    async def handle_status(self, _request: web.Request) -> web.Response:
        snap = self.telemetry.snapshot(
            pi_online=self.ws_mgr.pi_online,
            pi_device_id=self.ws_mgr.pi_device.device_id if self.ws_mgr.pi_device else None,
            pi_last_seen=self.ws_mgr.pi_device.last_heartbeat if self.ws_mgr.pi_device else None,
        )
        return web.json_response(
            {
                "state": self.ws_mgr.state.value,
                "telemetry": snap.model_dump(),
                "current_command": self.ws_mgr.current_command,
                "last_transcript": self.ws_mgr.last_transcript,
                "cloud_stt_configured": bool(
                    (self.settings.cloud_provider == "groq" and self.settings.cloud_api_key)
                    or self.gemini_stt.configured
                ),
                "recording_workflow": self.workflows.recording_name,
                "workflows_count": len(self.workflows.list_workflows()),
                "logs": self.ws_mgr.activity_log[-30:],
            }
        )

    async def handle_command_http(self, request: web.Request) -> web.Response:
        body = await request.json()
        text = str(body.get("text", "")).strip()
        confirmed = bool(body.get("confirmed", False))
        res = await self.execute_command(text, source="hud", confirmed=confirmed)
        return web.json_response(res)

    async def handle_voice_http(self, request: web.Request) -> web.Response:
        """Accept browser-recorded PC microphone audio, transcribe (Groq Whisper fast-path -> local fallback), and execute."""
        reader = await request.multipart()
        audio_bytes = b""
        suffix = ".webm"
        async for part in reader:
            if part.name == "audio":
                audio_bytes = await part.read()
                suffix = Path(part.filename or "mic.webm").suffix or ".webm"
        if not audio_bytes:
            return web.json_response({"ok": False, "message": "No audio received."}, status=400)

        if audio_bytes and self._is_mic_muted_for_tts():
            return web.json_response({"ok": True, "transcript": "", "message": "Muted while speaking."})

        await self.ws_mgr.set_state(SystemState.PROCESSING, "Transcribing...")
        transcript = ""
        stt_done = False
        mime = "audio/webm" if suffix.lower() == ".webm" else ("audio/mpeg" if suffix.lower() == ".mp3" else "audio/wav")
        try:
            if (
                self.settings.cloud_provider == "groq"
                and self.settings.cloud_api_key
                and any(time.time() >= self._stt_cooldown.get(m, 0.0) for m in ("whisper-large-v3-turbo", "whisper-large-v3"))
            ):
                try:
                    transcript = await asyncio.to_thread(self._transcribe_groq_whisper, audio_bytes, suffix)
                    stt_done = True
                except Exception as exc:
                    await self.emit_log("warn", f"Groq STT unavailable ({exc}), trying Gemini audio...")

            if not stt_done and self.gemini_stt.configured:
                try:
                    transcript = await asyncio.to_thread(self.gemini_stt.transcribe_audio_bytes, audio_bytes, mime)
                    stt_done = True
                except Exception as gexc:
                    await self.emit_log("warn", f"Gemini STT fallback ({gexc}), trying local Whisper...")

            if not stt_done:
                transcript = await asyncio.to_thread(
                    self.transcriber.transcribe_media_bytes, audio_bytes, suffix, self.settings.sample_rate
                )
        except Exception as exc2:
            await self.emit_log("error", f"PC mic STT error: {exc2}")
            await self.ws_mgr.set_state(SystemState.ERROR, "STT error")
            return web.json_response({"ok": False, "message": f"STT error: {exc2}"}, status=500)

        if not self._is_mic_muted_for_tts() and not transcript:
            await self.ws_mgr.set_state(SystemState.LISTENING, "Listening...")
            return web.json_response({"ok": True, "transcript": "", "message": "No speech detected."})
        if self._is_probable_echo(transcript):
            await self.emit_log("warn", f"Ignored speaker echo: '{transcript[:48]}'")
            return web.json_response({"ok": True, "transcript": "", "message": "Ignored speaker echo."})

        self.ws_mgr.last_transcript = transcript
        await self.ws_mgr.broadcast_hud(MessageType.TRANSCRIPT, {"text": transcript, "source": "pc_mic"})
        res = await self.execute_command(transcript, source="pc_mic")
        return web.json_response({"transcript": transcript, **res})

    def _get_groq_client(self):
        if self._groq_client is None:
            import ssl
            import httpx
            import truststore
            from groq import Groq

            ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self._groq_client = Groq(
                api_key=self.settings.cloud_api_key,
                http_client=httpx.Client(verify=ctx, timeout=15.0),
                max_retries=1,
            )
        return self._groq_client

    def _transcribe_groq_whisper(self, audio_bytes: bytes, suffix: str = ".webm") -> str:
        """Direct httpx multipart POST to Groq whisper-large-v3-turbo using persistent keep-alive TLS pool."""
        if not audio_bytes or len(audio_bytes) < 1200:
            return ""
        audio_bytes = bytes(audio_bytes)

        mime = "audio/webm" if suffix.lower() == ".webm" else ("audio/mpeg" if suffix.lower() == ".mp3" else "audio/wav")
        upload_name = f"mic{suffix}"
        learned_terms: list[str] = []
        try:
            raw_v = self.prefs.get("learned_vocab", "")
            if raw_v:
                for item in json.loads(raw_v):
                    if isinstance(item, str) and item.strip() and item.strip() not in learned_terms:
                        learned_terms.append(item.strip())
        except Exception:
            pass
        vocab_str = ", ".join(learned_terms[-20:])
        prompt_hint = (
            f"Buddy, HackLab, {vocab_str + ', ' if vocab_str else ''}Antigravity, ChatGPT, chatgpt.com, "
            "YouTube, GitHub, Instagram, WhatsApp, group, open chat, bhej de, message likhna hai, Spotify, Gmail, inbox, compose email, draft reply, "
            "polish clipboard, fix grammar, explain error, read my screen, developer mode, focus mode, recording mode, "
            "screenshot, minimize, maximize, close tab, new tab, reopen tab, next tab, previous tab, "
            "scroll down, scroll up, pause video, volume up, volume down, mute, no, cancel."
        )
        txt = ""
        last_err = ""
        for model_name in ("whisper-large-v3-turbo", "whisper-large-v3"):
            if time.time() < self._stt_cooldown.get(model_name, 0.0):
                last_err = f"{model_name} on cooldown"
                continue
            try:
                t_stt = time.perf_counter()
                resp = self._stt_http.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {self.settings.cloud_api_key}"},
                    files={"file": (upload_name, audio_bytes, mime)},
                    data={"model": model_name, "language": "en", "temperature": "0", "prompt": prompt_hint},
                )
                stt_ms = int((time.perf_counter() - t_stt) * 1000)
                if resp.status_code == 200:
                    txt = (resp.json().get("text") or "").strip()
                    if txt:
                        self.log.info("STT %s ok in %dms: %r", model_name, stt_ms, txt[:60])
                    last_err = ""
                    break
                if resp.status_code == 429:
                    low = resp.text.lower()
                    secs = 900.0 if ("per day" in low or "rpd" in low or "quota" in low) else 120.0
                    self._stt_cooldown[model_name] = time.time() + secs
                    self.log.warning("Groq STT %s cooled down %.0fs (429).", model_name, secs)
                last_err = f"HTTP {resp.status_code}: {resp.text[:160]}"
            except Exception as exc:
                last_err = str(exc)
                # Retry once on transient DNS blip ([Errno 11001] getaddrinfo failed)
                if "11001" in last_err or "getaddrinfo" in last_err.lower():
                    time.sleep(0.45)
                    try:
                        resp = self._stt_http.post(
                            "https://api.groq.com/openai/v1/audio/transcriptions",
                            headers={"Authorization": f"Bearer {self.settings.cloud_api_key}"},
                            files={"file": (upload_name, audio_bytes, mime)},
                            data={"model": model_name, "language": "en", "temperature": "0", "prompt": prompt_hint},
                        )
                        if resp.status_code == 200:
                            txt = (resp.json().get("text") or "").strip()
                            last_err = ""
                            break
                    except Exception as exc2:
                        last_err = str(exc2)
                self.log.warning("Direct Groq STT %s failed: %s", model_name, last_err)

        if last_err:
            raise RuntimeError(last_err)

        if not re.search(r"[a-zA-Z0-9]", txt):
            return ""
        if any(ord(ch) in range(0x0400, 0x0500) for ch in txt):
            return ""
        if txt.lower().strip(" .,!") in (
            "thank you",
            "thanks for watching",
            "you",
            "bye",
            "okay",
            "ok",
            "so",
            "um",
            "uh",
            "hmm",
            "ah",
            "a",
            "the",
            "subtitles by",
            "thank you for watching",
        ):
            return ""
        return txt

    async def handle_memory_get(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "messages": self.store.recent_messages(30),
                "actions": self.store.recent_actions(20),
                "notes": self.store.search_notes(limit=20),
                "preferences": self.prefs.all(),
            }
        )

    async def handle_memory_note_add(self, request: web.Request) -> web.Response:
        body = await request.json()
        project = str(body.get("project", "general")).strip()
        note = str(body.get("note", "")).strip()
        if not note:
            raise web.HTTPBadRequest(text="Note text required")
        nid = self.store.add_note(project, note)
        return web.json_response({"ok": True, "id": nid})

    async def handle_memory_note_delete(self, request: web.Request) -> web.Response:
        nid = int(request.match_info["note_id"])
        ok = self.store.delete_note(nid)
        return web.json_response({"ok": ok})

    # ---- Authenticated Raspberry Pi WebSocket (/ws/pi) ----
    async def handle_ws_pi(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)

        # Authenticate via first message (or Authorization header)
        header_auth = request.headers.get("Authorization", "")
        authenticated = False
        device_id = "pi-4"
        sample_rate = self.settings.sample_rate
        channels = self.settings.channels

        if header_auth.startswith("Bearer "):
            tok = header_auth[7:].strip()
            if verify_token(tok, self.settings.auth_token):
                authenticated = True

        if not authenticated:
            try:
                raw_msg = await asyncio.wait_for(ws.receive_json(), timeout=10.0)
                env = Envelope.model_validate(raw_msg)
                if env.type != MessageType.AUTH:
                    await ws.send_json(make_message(MessageType.AUTH_ERROR, {"reason": "First message must be auth."}))
                    await ws.close(code=4001, message=b"Auth required")
                    return ws
                auth_data = AuthPayload.model_validate(env.payload)
                if not verify_token(auth_data.token, self.settings.auth_token):
                    await self.emit_log("warn", f"Rejected invalid Pi auth from {request.remote}")
                    await ws.send_json(make_message(MessageType.AUTH_ERROR, {"reason": "Invalid token."}))
                    await ws.close(code=4003, message=b"Invalid token")
                    return ws
                authenticated = True
                device_id = auth_data.device_id
                sample_rate = auth_data.sample_rate
                channels = auth_data.channels
            except (asyncio.TimeoutError, ValidationError, ValueError, json.JSONDecodeError):
                await ws.send_json(make_message(MessageType.AUTH_ERROR, {"reason": "Auth failed or timed out."}))
                await ws.close(code=4001, message=b"Auth failed")
                return ws

        dev = ConnectedDevice(
            device_id=device_id,
            device_type="pi",
            ws=ws,
            sample_rate=sample_rate,
            channels=channels,
        )
        self.ws_mgr.register_pi(dev)
        await ws.send_json(make_message(MessageType.AUTH_OK, {"device_id": device_id, "state": self.ws_mgr.state.value}))
        await self.ws_mgr.broadcast_hud(MessageType.DEVICE_STATUS, {"pi_online": True, "device_id": device_id})

        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    env = Envelope.model_validate_json(msg.data)
                except (ValidationError, ValueError) as exc:
                    await ws.send_json(make_message(MessageType.ERROR, {"reason": f"Invalid message: {exc}"}))
                    continue

                if env.type == MessageType.HEARTBEAT:
                    self.ws_mgr.touch_pi_heartbeat()
                    await ws.send_json(make_message(MessageType.HEARTBEAT_ACK, {"ts": time.time()}))

                elif env.type == MessageType.AUDIO_LEVEL:
                    try:
                        lvl = AudioLevelPayload.model_validate(env.payload)
                        self.ws_mgr.last_mic_rms = lvl.rms
                        await self.ws_mgr.broadcast_hud(MessageType.AUDIO_LEVEL, lvl.model_dump())
                    except ValidationError:
                        continue

                elif env.type == MessageType.AUDIO_START:
                    self._audio_buffer.clear()
                    self._audio_sample_rate = int(env.payload.get("sample_rate", self.settings.sample_rate))
                    await self.ws_mgr.set_state(SystemState.LISTENING, "Capturing voice from Pi...")
                    await self.emit_log("info", "Pi started audio capture.")

                elif env.type == MessageType.AUDIO_CHUNK:
                    try:
                        chunk = AudioChunkPayload.model_validate(env.payload)
                        pcm = base64.b64decode(chunk.pcm_b64)
                        self._audio_buffer.extend(pcm)
                        self.ws_mgr.last_mic_rms = chunk.rms
                        await self.ws_mgr.broadcast_hud(
                            MessageType.AUDIO_LEVEL,
                            {"rms": chunk.rms, "peak": chunk.rms, "is_speech": chunk.rms > 0.02, "seq": chunk.seq},
                        )
                    except Exception:
                        continue

                elif env.type == MessageType.AUDIO_END:
                    await self.ws_mgr.set_state(SystemState.PROCESSING, "Transcribing audio...")
                    pcm_bytes = bytes(self._audio_buffer)
                    self._audio_buffer.clear()
                    try:
                        import io, wave
                        buf = io.BytesIO()
                        with wave.open(buf, "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(self._audio_sample_rate)
                            wf.writeframes(pcm_bytes)
                        wav_bytes = buf.getvalue()
                        transcript = ""
                        stt_done = False

                        # 1) Fast path: Groq Whisper (skipped instantly if on 429 cooldown!)
                        if (
                            self.settings.cloud_provider == "groq"
                            and self.settings.cloud_api_key
                            and any(time.time() >= self._stt_cooldown.get(m, 0.0) for m in ("whisper-large-v3-turbo", "whisper-large-v3"))
                        ):
                            try:
                                transcript = await asyncio.to_thread(
                                    self._transcribe_groq_whisper, wav_bytes, ".wav"
                                )
                                stt_done = True
                            except Exception as gexc:
                                await self.emit_log("warn", f"Groq STT unavailable ({gexc}), trying Gemini audio...")

                        # 2) High-accuracy free fallback: Gemini Flash native audio (great on Indian English/Hinglish!)
                        if not stt_done and self.gemini_stt.configured:
                            try:
                                transcript = await asyncio.to_thread(
                                    self.gemini_stt.transcribe_audio_bytes, wav_bytes, "audio/wav"
                                )
                                stt_done = True
                            except Exception as gmexc:
                                await self.emit_log("warn", f"Gemini STT fallback ({gmexc}), trying local Whisper...")

                        # 3) Final offline fallback: local CPU faster-whisper
                        if not stt_done:
                            transcript = await asyncio.to_thread(
                                self.transcriber.transcribe_pcm, pcm_bytes, self._audio_sample_rate
                            )
                    except Exception as exc:
                        await self.emit_log("error", f"STT error: {exc}")
                        await self.ws_mgr.set_state(SystemState.ERROR, "STT error")
                        continue

                    if not transcript:
                        await self.emit_log("info", "Audio was empty or silence — ignored.")
                        await self.ws_mgr.set_state(SystemState.STANDBY, "No speech detected")
                        continue

                    self.ws_mgr.last_transcript = transcript
                    await self.ws_mgr.broadcast_hud(MessageType.TRANSCRIPT, {"text": transcript, "source": "pi"})
                    await ws.send_json(make_message(MessageType.TRANSCRIPT, {"text": transcript}))
                    res = await self.execute_command(transcript, source="pi")
                    await ws.send_json(make_message(MessageType.ACTION_RESULT, res))

                elif env.type == MessageType.COMMAND:
                    cmd_text = str(env.payload.get("text", "")).strip()
                    res = await self.execute_command(cmd_text, source="pi")
                    await ws.send_json(make_message(MessageType.ACTION_RESULT, res))

                elif env.type == MessageType.STOP:
                    self.safety.trigger_stop()
                    self._audio_buffer.clear()
                    await self.ws_mgr.set_state(SystemState.STANDBY, "STOP triggered from Pi")
                    await self.emit_log("warn", "Emergency STOP received from Pi.")
        finally:
            self.ws_mgr.unregister_pi(ws)
            await self.ws_mgr.broadcast_hud(MessageType.DEVICE_STATUS, {"pi_online": False, "device_id": device_id})

        return ws

    # ---- HUD WebSocket (/ws/hud) ----
    async def handle_ws_hud(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.ws_mgr.register_hud(ws)

        # Send initial snapshot
        snap = self.telemetry.snapshot(
            pi_online=self.ws_mgr.pi_online,
            pi_device_id=self.ws_mgr.pi_device.device_id if self.ws_mgr.pi_device else None,
            pi_last_seen=self.ws_mgr.pi_device.last_heartbeat if self.ws_mgr.pi_device else None,
        )
        await ws.send_json(make_message(MessageType.TELEMETRY, snap.model_dump()))
        await ws.send_json(
            make_message(
                MessageType.STATE_CHANGE,
                {"state": self.ws_mgr.state.value, "command": self.ws_mgr.current_command},
            )
        )

        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    env = Envelope.model_validate_json(msg.data)
                except (ValidationError, ValueError):
                    continue

                if env.type == MessageType.START_LISTENING:
                    self.safety.clear_stop()
                    sent = await self.ws_mgr.send_to_pi(MessageType.START_LISTENING, {})
                    if sent:
                        await self.ws_mgr.set_state(SystemState.LISTENING, "Listening on Pi mic...")
                        await self.emit_log("info", "START LISTENING sent to Pi.")
                    else:
                        await self.emit_log("warn", "Pi is offline — cannot start Pi microphone.")

                elif env.type == MessageType.STOP:
                    self.safety.trigger_stop()
                    self._audio_buffer.clear()
                    self.spotlight.hide()
                    await self.ws_mgr.send_to_pi(MessageType.STOP, {})
                    await self.ws_mgr.set_state(SystemState.STANDBY, "STOP active")
                    await self.emit_log("warn", "STOP activated from HUD.")

                elif env.type == MessageType.LIVE_CAPTION:
                    if not self._is_mic_muted_for_tts():
                        cap_text = str(env.payload.get("text", "")).strip()
                        if cap_text:
                            self.overlay.show_caption(cap_text)
                            await self.ws_mgr.broadcast_hud(
                                MessageType.TRANSCRIPT,
                                {"text": cap_text, "final": bool(env.payload.get("final", False)), "source": "live_caption"},
                            )

                elif env.type == MessageType.REQUEST_STATUS:
                    await self.execute_command("system status", source="hud")

                elif env.type == MessageType.CLEAR_LOGS:
                    self.ws_mgr.clear_logs()
                    await self.ws_mgr.broadcast_hud(MessageType.CLEAR_LOGS, {})

                elif env.type == MessageType.GESTURE_ACTION:
                    await self._handle_gesture_action(env.payload)

                elif env.type == MessageType.COMMAND:
                    text = str(env.payload.get("text", "")).strip()
                    if text:
                        await self.execute_command(text, source="hud")
        finally:
            self.ws_mgr.unregister_hud(ws)
        return ws

    async def _handle_gesture_action(self, payload: dict[str, Any]) -> None:
        """Execute ONLY strictly whitelisted gesture actions (never arbitrary shell/text)."""
        action = str(payload.get("action", "")).strip().lower()
        target = str(payload.get("target", "pc")).strip().lower()
        if target not in ("pc", "pi"):
            target = "pc"

        # Fixed whitelist of PC command strings
        pc_cmd_whitelist = {
            "open_chrome": "open chrome",
            "open_youtube": "open youtube",
            "dev_mode": "developer mode",
            "focus_mode": "focus mode",
            "recording_mode": "recording mode",
            "normal_mode": "normal mode",
            "screenshot": "take screenshot",
            "analyze_screen": "what is on my screen",
            "system_status": "system status",
            "close_tab": "close tab",
            "scroll_down": "scroll down",
            "scroll_up": "scroll up",
            "play_pause": "pause video",
            "mute": "mute",
        }
        # Fixed whitelist of Pi visor expression/mode actions
        pi_expr_whitelist = {
            "pi_happy": ("HAPPY", "Yay! Happy mode!", False),
            "pi_angry": ("ANGRY", "Grr! Angry mode!", False),
            "pi_love": ("LOVE", "Sending love!", False),
            "pi_cool": ("COOL", "Too cool!", False),
            "pi_sad": ("SAD", "Aww... feeling sad.", False),
            "pi_wink": ("WINK", "Got you!", False),
            "pi_sleepy": ("SLEEPY", "Zzz... sleepy.", False),
            "pi_clock": ("CLOCK", "Desk Clock ON", True),
            "pi_normal": ("STANDBY", "Normal Buddy Mode ON", False),
        }

        if action == "clear_logs":
            self.ws_mgr.clear_logs()
            await self.ws_mgr.broadcast_hud(MessageType.CLEAR_LOGS, {})
            return

        if action == "airkeys_toggle":
            import subprocess
            import sys
            proc = self._airkeys_proc
            if proc is not None and proc.poll() is None:
                try:
                    # Tree-kill on Windows so venv wrapper + child Python process both release webcam!
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3.0,
                    )
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                self._airkeys_proc = None
                await self.emit_log("info", "[AIRKEYS] Stopped.")
                await self.ws_mgr.broadcast_hud(
                    MessageType.ACTION_RESULT,
                    {"ok": True, "agent": "airkeys", "airkeys_running": False, "message": "AirKeys stopped."},
                )
                return

            ak_py = self.settings.root_dir / ".venv_airkeys" / "Scripts" / "python.exe"
            py_exe = str(ak_py) if ak_py.exists() else sys.executable
            env = dict(__import__("os").environ)
            env["PYTHONPATH"] = str(self.settings.root_dir)
            env["TEMP"] = str(self.settings.root_dir / "cache" / "temp")
            env["TMP"] = str(self.settings.root_dir / "cache" / "temp")
            try:
                self._airkeys_proc = subprocess.Popen(
                    [py_exe, "-m", "pc.airkeys.airkeys_engine", "--grid"],
                    cwd=str(self.settings.root_dir),
                    env=env,
                )
                await self.emit_log("info", "[AIRKEYS] Launched (typing OFF by default; press F8/T to type, F9 to stop).")
                await self.ws_mgr.broadcast_hud(
                    MessageType.ACTION_RESULT,
                    {"ok": True, "agent": "airkeys", "airkeys_running": True, "message": "AirKeys ON (F8/T type, C calibrate, G grid)."},
                )
            except Exception as exc:
                await self.emit_log("error", f"[AIRKEYS] Launch failed: {exc}")
                await self.ws_mgr.broadcast_hud(
                    MessageType.ACTION_RESULT,
                    {"ok": False, "agent": "airkeys", "airkeys_running": False, "message": f"AirKeys failed: {exc}"},
                )
            return

        if action == "start_listening":
            self.safety.clear_stop()
            if target == "pi":
                if not self.ws_mgr.pi_online:
                    await self._reject_pi_offline("Pi is offline — cannot start Pi microphone.")
                    return
                await self.ws_mgr.send_to_pi(MessageType.START_LISTENING, {})
                await self.ws_mgr.set_state(SystemState.LISTENING, "Listening on Pi mic...")
                await self.emit_log("info", "[GESTURE] START LISTENING -> Pi.")
            else:
                await self.ws_mgr.set_state(SystemState.LISTENING, "Listening on PC mic...")
                await self.emit_log("info", "[GESTURE] START LISTENING -> PC.")
            return

        if action == "stop":
            self.safety.trigger_stop()
            self._audio_buffer.clear()
            if self.ws_mgr.pi_online:
                await self.ws_mgr.send_to_pi(MessageType.STOP, {})
            await self.ws_mgr.set_state(SystemState.STANDBY, "STOP active")
            await self.emit_log("warn", "[GESTURE] STOP activated.")
            return

        if action == "set_volume":
            # Only accepts bounded step count delta (-5..+5) -> safe media key steps
            try:
                delta = max(-5, min(5, int(payload.get("delta", 0))))
                level = max(0, min(100, int(payload.get("value", 50))))
            except (TypeError, ValueError):
                return
            if delta == 0:
                return
            key = "volume_up" if delta > 0 else "volume_down"
            ok, _ = self.win.press_media_key(key)
            if ok:
                await self.emit_log("info", f"[GESTURE] Volume -> {level}%")
                await self.ws_mgr.broadcast_hud(
                    MessageType.ACTION_RESULT,
                    {"ok": True, "agent": "gesture_dial", "message": f"Volume {level}%"},
                )
            return

        if action == "set_brightness":
            try:
                level = max(0, min(100, int(payload.get("value", 50))))
            except (TypeError, ValueError):
                return
            ok, msg = await asyncio.to_thread(self.win.set_brightness, level)
            await self.emit_log("info" if ok else "warn", f"[GESTURE] {msg}")
            await self.ws_mgr.broadcast_hud(
                MessageType.ACTION_RESULT,
                {"ok": ok, "agent": "gesture_dial", "message": msg},
            )
            return

        if action in pi_expr_whitelist:
            if not self.ws_mgr.pi_online:
                await self._reject_pi_offline("Pi is offline — connect Raspberry Pi to control visor.")
                return
            expr, msg, is_clock = pi_expr_whitelist[action]
            res = {
                "ok": True,
                "agent": "buddy_face",
                "message": msg,
                "expression": expr,
                "hold_expression": True,
            }
            if is_clock:
                res["mode"] = "clock"
            elif action == "pi_normal":
                res["mode"] = "normal"
            await self.emit_log("info", f"[GESTURE→PI] {msg}")
            await self.ws_mgr.broadcast_hud(MessageType.ACTION_RESULT, res)
            return

        # Strict check: if user explicitly toggled target=pi and hits a PC action, report clearly if Pi is offline
        if target == "pi" and not self.ws_mgr.pi_online:
            await self._reject_pi_offline("Pi is offline — switch target to PC or reconnect Pi.")
            return

        if action == "lock_pc":
            ok, msg = self.win.lock_pc()
            await self.emit_log("warn" if ok else "error", f"[MOBILE] {msg}")
            await self.ws_mgr.broadcast_hud(MessageType.ACTION_RESULT, {"ok": ok, "agent": "system_agent", "message": msg})
            return

        if action in pc_cmd_whitelist:
            await self.execute_command(pc_cmd_whitelist[action], source="hud")
            return

        await self.emit_log("warn", f"[GESTURE] Ignored non-whitelisted action: {action!r}")

    async def _reject_pi_offline(self, reason: str) -> None:
        await self.emit_log("warn", reason)
        await self.ws_mgr.broadcast_hud(
            MessageType.ACTION_RESULT,
            {"ok": False, "agent": "routing", "message": reason},
        )

    async def _on_timer_fired(self, timer: Any) -> None:
        msg = f"Timer done: {timer.label}!"
        await self.emit_log("warn", msg)
        self.overlay.show(msg, kind="timer", duration_ms=5200)
        await self.ws_mgr.broadcast_hud(
            MessageType.ACTION_RESULT,
            {"ok": True, "agent": "timer", "message": msg, "expression": "SURPRISED", "show_answer": True},
        )

    def _on_tts_state_change(self, active: bool) -> None:
        """Keep Dynamic Island & browser HUD Auto-VAD cleanly muted while BUDDY speaks (+1.5s tail!)."""
        self.overlay.set_speaking(active)
        if active:
            self._tts_mute_until = time.monotonic() + 45.0
        else:
            self._tts_mute_until = time.monotonic() + 1.5
        if self._loop:
            try:
                asyncio.run_coroutine_threadsafe(
                    self.ws_mgr.broadcast_hud(
                        MessageType.TTS_STATE,
                        {"speaking": bool(active), "cooldown_ms": 1500},
                    ),
                    self._loop,
                )
            except Exception:
                pass

    def _is_mic_muted_for_tts(self) -> bool:
        return bool(self.speaker.is_speaking or time.monotonic() < self._tts_mute_until)

    def _is_probable_echo(self, transcript: str) -> bool:
        """Drop transcripts that mirror BUDDY's own spoken reply (bulletproof acoustic echo guard)."""
        tr = re.sub(r"[^a-z0-9\s]", "", (transcript or "").lower()).strip()
        if not tr or len(tr) < 8:
            return False
        spoken = re.sub(r"[^a-z0-9\s]", "", (self.speaker.last_spoken_text or "").lower()).strip()
        if not spoken:
            return False
        recently = self.speaker.is_speaking or (time.monotonic() - self.speaker.last_spoken_end) < 14.0
        if not recently:
            return False
        if tr in spoken:
            return True
        t_toks = set(tr.split())
        s_toks = set(spoken.split())
        if len(t_toks) >= 2 and len(t_toks & s_toks) / len(t_toks) >= 0.60:
            return True
        return False

    def _cancel_voice_from_overlay(self) -> None:
        """Triggered when user clicks the tiny × button on the Dynamic Island."""
        self._hotkey_active = False
        self.speaker.stop()
        self.safety.trigger_stop()
        if self._loop:
            asyncio.run_coroutine_threadsafe(self.ws_mgr.set_state(SystemState.STANDBY, "Ready"), self._loop)

    def _on_global_hotkey(self) -> None:
        """Toggle continuous always-on Dynamic Island listening ON/OFF via Hold Caps Lock (0.3s)."""
        if not self._loop:
            return
        if self._hotkey_active:
            self._hotkey_active = False
            self.speaker.stop()
            self.overlay.show("Stopped", kind="idle", duration_ms=1300)
            asyncio.run_coroutine_threadsafe(self.ws_mgr.set_state(SystemState.STANDBY, "Ready"), self._loop)
            return
        self.speaker.stop()
        self._hotkey_active = True
        self._hotkey_task = asyncio.run_coroutine_threadsafe(self._run_continuous_voice(), self._loop)  # type: ignore[assignment]

    async def _run_continuous_voice(self) -> None:
        """Stays continuously listening inside the top-center Dynamic Island until cancelled ('stop' or hold Caps Lock)."""
        from pc.hotkey import record_one_shot_wav
        try:
            while self._hotkey_active:
                if self._is_mic_muted_for_tts():
                    await asyncio.sleep(0.12)
                    continue
                self.overlay.show("Listening...", kind="listening", duration_ms=0)  # stays pinned!
                await self.ws_mgr.set_state(SystemState.LISTENING, "Always-on listening (say 'stop' or hold Caps)")
                wav_bytes = await asyncio.to_thread(
                    record_one_shot_wav,
                    7.0,
                    0.62,
                    0.013,
                    self.overlay.set_audio_level,
                    lambda: not self._hotkey_active,
                    self._is_mic_muted_for_tts,
                )
                if not self._hotkey_active:
                    break
                if not wav_bytes:
                    # Stay alive silently — keep waiting for speech until user cancels!
                    continue
                self.overlay.show("Thinking...", kind="thinking", duration_ms=0)
                transcript = ""
                try:
                    transcript = await asyncio.to_thread(self._transcribe_groq_whisper, wav_bytes, ".wav")
                except Exception as exc:
                    self.log.warning("Hotkey Groq STT unavailable (%s), trying Gemini audio...", exc)
                    if self.gemini_stt.configured:
                        try:
                            transcript = await asyncio.to_thread(self.gemini_stt.transcribe_audio_bytes, wav_bytes, "audio/wav")
                        except Exception as gexc:
                            self.log.warning("Hotkey Gemini STT failed: %s", gexc)
                    if not transcript:
                        continue
                if not self._hotkey_active:
                    break
                if not transcript:
                    continue
                if self._is_probable_echo(transcript):
                    self.log.info("Ignored speaker echo: %s", transcript[:50])
                    continue
                await self.ws_mgr.broadcast_hud(MessageType.TRANSCRIPT, {"text": transcript, "final": True, "source": "hotkey"})
                low_tr = transcript.lower().strip(" .,!?;:")
                if low_tr in ("stop", "ruk", "ruk ja", "stop listening", "cancel listening", "go to sleep", "bye buddy", "exit"):
                    self._hotkey_active = False
                    self.overlay.show("Stopped listening", kind="idle", duration_ms=1500)
                    await self.ws_mgr.set_state(SystemState.STANDBY, "Ready")
                    break
                self.overlay.show(transcript, kind="thinking", duration_ms=0)
                res = await self.execute_command(transcript, source="hotkey")
                if res.get("stopped"):
                    self._hotkey_active = False
                    self.speaker.stop()
                    self.overlay.show("Stopped", kind="idle", duration_ms=1400)
                    break
                # Wait cleanly until BUDDY finishes reading + 1.35s room-reverb tail guard!
                await asyncio.sleep(0.20)
                if self.speaker.is_speaking:
                    await asyncio.to_thread(
                        self.speaker.wait_until_done,
                        25.0,
                        lambda: not self._hotkey_active,
                    )
                await asyncio.sleep(1.35)
        except Exception as exc:
            self.log.warning("Continuous voice error: %s", exc)
            self.overlay.show(f"Mic error: {exc}", kind="error", duration_ms=2600)
        finally:
            self._hotkey_active = False
            self.overlay.set_audio_level(0.0)

    async def on_startup(self, _app: web.Application) -> None:
        self._loop = asyncio.get_running_loop()
        self.overlay.start()
        self.spotlight.start()
        self.speaker.warm()
        self.hotkey.start()
        self._telemetry_task = asyncio.create_task(self._telemetry_loop())
        self.relay.start()
        self._log_event("info", f"BUDDY by HackLab started on http://{self.settings.pc_ip}:{self.settings.port} (Hold Caps Lock 0.3s to talk)")

    async def on_cleanup(self, _app: web.Application) -> None:
        self._hotkey_active = False
        if self._airkeys_proc is not None and self._airkeys_proc.poll() is None:
            try:
                self._airkeys_proc.terminate()
            except Exception:
                pass
        self.speaker.stop()
        self.relay.stop()
        self.hotkey.stop()
        self.spotlight.stop()
        self.overlay.stop()
        self.timers.cancel_all()
        if self._telemetry_task:
            self._telemetry_task.cancel()
        try:
            self._stt_http.close()
        except Exception:
            pass
        self.conn.close()

    async def handle_pi_hud(self, _request: web.Request) -> web.FileResponse:
        pi_hud = Path(self.settings.root_dir) / "pi" / "hud" / "index.html"
        resp = web.FileResponse(pi_hud)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp

    async def handle_pi_hud_asset(self, request: web.Request) -> web.FileResponse:
        fname = request.match_info.get("name", "")
        if "/" in fname or "\\" in fname or ".." in fname:
            raise web.HTTPForbidden()
        target = Path(self.settings.root_dir) / "pi" / "hud" / fname
        if not target.is_file():
            raise web.HTTPNotFound()
        resp = web.FileResponse(target)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp

    async def handle_pi_debug(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            data = {}
        self.log.info("PI_DEBUG viewport: %s", json.dumps(data))
        return web.json_response({"ok": True})

    async def handle_pi_fb(self, request: web.Request) -> web.Response:
        raw = await request.read()
        out_raw = Path(self.settings.root_dir) / "cache" / "temp" / "pi_fb1.raw"
        out_raw.parent.mkdir(parents=True, exist_ok=True)
        out_raw.write_bytes(raw)
        # Convert 320x240 RGB565 -> PNG for instant visual inspection
        if len(raw) >= 320 * 240 * 2:
            import numpy as np
            from PIL import Image
            arr = np.frombuffer(raw[: 320 * 240 * 2], dtype=np.uint16).reshape((240, 320))
            r = ((arr >> 11) & 0x1F) * 255 // 31
            g = ((arr >> 5) & 0x3F) * 255 // 63
            b = (arr & 0x1F) * 255 // 31
            rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
            Image.fromarray(rgb, "RGB").save(str(out_raw.with_suffix(".png")))
        self.log.info("Saved /dev/fb1 capture: %d bytes", len(raw))
        return web.json_response({"ok": True, "bytes": len(raw)})

    async def handle_favicon(self, _request: web.Request) -> web.Response:
        return web.Response(status=204)

    async def handle_showcase_redirect(self, _request: web.Request) -> web.Response:
        raise web.HTTPFound("/showcase/")

    async def handle_showcase_index(self, _request: web.Request) -> web.FileResponse:
        showcase_index = Path(self.settings.root_dir) / "showcase" / "index.html"
        resp = web.FileResponse(showcase_index)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp

    # ---- Secure Mobile PWA & Remote API (/mobile/, /api/mobile/*, /ws/mobile) ----
    def _client_ip(self, request: web.Request) -> str:
        cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
        if cf_ip:
            return cf_ip
        xff = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        if xff:
            return xff
        return request.remote or "unknown"

    def _mobile_session_id(self, request: web.Request) -> str | None:
        # 1) Check opaque HttpOnly session cookie
        sid = request.cookies.get("buddy_msess", "").strip()
        if sid:
            exp = self._mobile_sessions.get(sid)
            if exp and time.time() < exp:
                return sid
            self._mobile_sessions.pop(sid, None)
        # 2) Check Bearer mobile token
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            tok = auth[7:].strip()
            if verify_token(tok, self.settings.mobile_token):
                return "bearer"
        return None

    def _require_mobile_auth(self, request: web.Request) -> str | None:
        return self._mobile_session_id(request)

    def _is_true_loopback(self, request: web.Request) -> bool:
        if any(request.headers.get(h) for h in ("CF-Connecting-IP", "X-Forwarded-For", "X-Real-IP")):
            return False
        return (request.remote or "") in ("127.0.0.1", "::1")

    async def handle_mobile_redirect(self, _request: web.Request) -> web.Response:
        raise web.HTTPFound("/mobile/")

    async def handle_mobile_index(self, _request: web.Request) -> web.FileResponse:
        resp = web.FileResponse(MOBILE_DIR / "index.html")
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp

    async def handle_mobile_sw(self, _request: web.Request) -> web.FileResponse:
        resp = web.FileResponse(MOBILE_DIR / "sw.js")
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Service-Worker-Allowed"] = "/mobile/"
        return resp

    def _click_primary_norm(self, nx: float, ny: float) -> tuple[bool, str]:
        """Remote tap-to-click from paired phone using normalized [0..1] screen coords."""
        from PIL import ImageGrab
        try:
            sw, sh = ImageGrab.grab().size
        except Exception as exc:
            return False, f"Screen size check failed: {exc}"
        px = int(max(0, min(sw - 1, nx * sw)))
        py = int(max(0, min(sh - 1, ny * sh)))
        ok = self.win.smooth_click(px, py, duration=0.14)
        return (True, f"Clicked ({px}, {py}).") if ok else (False, "Click aborted — mouse moved locally.")

    async def handle_phone_pair_info(self, request: web.Request) -> web.Response:
        """Loopback-only JSON backing the PC HUD 'Connect Phone' modal."""
        if not self._is_true_loopback(request):
            return web.json_response({"ok": False, "message": "Forbidden"}, status=403)
        st = self.relay.status_dict()
        return web.json_response({
            "ok": True,
            "device_code": self.settings.device_code,
            "pin": self.settings.mobile_pin,
            "phone_url": "https://buddy-by-hacklab.tanmaytulivlogs.workers.dev/phone/",
            "lan_url": f"http://{self.settings.pc_ip}:{self.settings.port}/mobile/",
            "relay_connected": st["connected"],
            "phones_connected": st["phones_connected"],
            "last_error": st["last_error"],
        })

    async def handle_phone_pair_reset(self, request: web.Request) -> web.Response:
        """Rotate pairing PIN from PC HUD and immediately revoke all active phone sessions."""
        if not self._is_true_loopback(request):
            return web.json_response({"ok": False, "message": "Forbidden"}, status=403)
        new_pin = f"{secrets.randbelow(900000) + 100000}"
        self.settings.mobile_pin = new_pin
        env_path = Path(self.settings.root_dir) / ".env"
        if env_path.exists():
            lines = env_path.read_text(encoding="utf-8").splitlines()
            updated = False
            for i, line in enumerate(lines):
                if line.strip().startswith("BUDDY_MOBILE_PIN="):
                    lines[i] = f"BUDDY_MOBILE_PIN={new_pin}"
                    updated = True
                    break
            if not updated:
                lines.append(f"BUDDY_MOBILE_PIN={new_pin}")
            env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self._mobile_sessions.clear()
        await self.relay.update_pin(new_pin)
        await self.emit_log("warn", "Phone pairing PIN rotated — previous phones revoked.")
        return await self.handle_phone_pair_info(request)

    async def handle_mobile_pair(self, request: web.Request) -> web.Response:
        """Loopback-ONLY pairing card displayed on your own PC (never reachable over LAN or tunnels)."""
        if not self._is_true_loopback(request):
            return web.Response(text="403 Forbidden — open /mobile/pair directly on your PC (127.0.0.1).", status=403)
        pin = self.settings.mobile_pin
        lan_url = f"http://{self.settings.pc_ip}:{self.settings.port}/mobile/"
        html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Pair BUDDY Mobile</title>"
            "<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
            "background:#050505;color:#fafafa;font-family:'Segoe UI',system-ui,sans-serif;}"
            ".card{background:#111113;border:1px solid rgba(255,255,255,.14);border-radius:18px;padding:30px 34px;max-width:460px;text-align:center;}"
            ".pin{font-size:40px;font-weight:800;letter-spacing:10px;margin:18px 0;padding:12px;border-radius:12px;background:#050505;border:1px solid rgba(255,255,255,.22);}"
            ".url{display:inline-block;margin:6px 0 14px;padding:8px 14px;border-radius:10px;background:#050505;border:1px solid rgba(255,255,255,.12);font-family:Consolas,monospace;font-size:14px;}"
            ".note{font-size:12px;color:#9ca3af;line-height:1.5;margin-top:10px;}</style></head><body><div class='card'>"
            "<div style='letter-spacing:4px;font-weight:700;font-size:13px;color:#a1a1aa;'>BUDDY MOBILE PAIRING</div>"
            f"<div class='pin'>{pin}</div>"
            f"<div class='url'>{lan_url}</div>"
            "<div class='note'>1. Home Wi-Fi: open the link above on your phone Chrome, enter the PIN, then tap <b>Add to Home screen</b>.<br/>"
            "2. Outside the house: install <b>Tailscale</b> (free) on PC &amp; phone, then open <code>http://&lt;your-pc-tailscale-ip&gt;:9000/mobile/</code>.<br/>"
            "Keep this PIN private. This page only works from localhost (127.0.0.1).</div></div></body></html>"
        )
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def handle_mobile_auth(self, request: web.Request) -> web.Response:
        ip = self._client_ip(request)
        now = time.time()
        fails = [t for t in self._mobile_fail_log.get(ip, []) if now - t < 120.0]
        self._mobile_fail_log[ip] = fails
        if len(fails) >= 5:
            return web.json_response({"ok": False, "message": "Too many attempts. Wait 2 minutes."}, status=429)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON."}, status=400)
        secret = str(body.get("secret", "")).strip()
        ok = verify_token(secret, self.settings.mobile_pin) or verify_token(secret, self.settings.mobile_token)
        if not ok:
            fails.append(now)
            self._mobile_fail_log[ip] = fails
            await self.emit_log("warn", f"Rejected mobile auth attempt from {ip}")
            return web.json_response({"ok": False, "message": "Wrong PIN or token."}, status=401)

        self._mobile_fail_log.pop(ip, None)
        sid = secrets.token_urlsafe(32)
        self._mobile_sessions[sid] = now + (30 * 86400)
        is_https = request.secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https"
        resp = web.json_response({"ok": True})
        resp.set_cookie(
            "buddy_msess",
            sid,
            max_age=30 * 86400,
            httponly=True,
            samesite="Lax",
            secure=is_https,
            path="/",
        )
        await self.emit_log("info", f"BUDDY Mobile paired session opened from {ip}")
        return resp

    async def handle_mobile_logout(self, request: web.Request) -> web.Response:
        sid = request.cookies.get("buddy_msess", "").strip()
        if sid:
            self._mobile_sessions.pop(sid, None)
            for ws in list(self._mobile_ws_by_sess.pop(sid, set())):
                try:
                    await ws.close(code=4001, message=b"Logged out")
                except Exception:
                    pass
        resp = web.json_response({"ok": True})
        resp.del_cookie("buddy_msess", path="/")
        return resp

    async def handle_mobile_status(self, request: web.Request) -> web.Response:
        if not self._require_mobile_auth(request):
            return web.json_response({"ok": False, "message": "Unauthorized"}, status=401)
        return await self.handle_status(request)

    async def handle_mobile_command(self, request: web.Request) -> web.Response:
        if not self._require_mobile_auth(request):
            return web.json_response({"ok": False, "message": "Unauthorized"}, status=401)
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON"}, status=400)
        text = str(body.get("text", "")).strip()
        confirmed = bool(body.get("confirmed", False))
        if not text:
            return web.json_response({"ok": False, "message": "Empty command."}, status=400)
        res = await self.execute_command(text, source="mobile", confirmed=confirmed)
        return web.json_response(res)

    async def handle_mobile_action(self, request: web.Request) -> web.Response:
        if not self._require_mobile_auth(request):
            return web.json_response({"ok": False, "message": "Unauthorized"}, status=401)
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON"}, status=400)
        action = str(body.get("action", "")).strip().lower()
        if action.startswith("pi_") and not self.ws_mgr.pi_online:
            return web.json_response({"ok": False, "message": "Raspberry Pi is offline."}, status=409)
        await self._handle_gesture_action(body)
        return web.json_response({"ok": True, "message": f"Done: {action.replace('_', ' ')}"})

    async def handle_mobile_voice(self, request: web.Request) -> web.Response:
        if not self._require_mobile_auth(request):
            return web.json_response({"ok": False, "message": "Unauthorized"}, status=401)
        return await self.handle_voice_http(request)

    async def handle_mobile_screen(self, request: web.Request) -> web.Response:
        if not self._require_mobile_auth(request):
            return web.json_response({"ok": False, "message": "Unauthorized"}, status=401)

        def _snap_jpeg() -> bytes:
            import io
            from PIL import Image, ImageGrab
            img = ImageGrab.grab()
            w, h = img.size
            if w > 960:
                img = img.resize((960, int(h * (960 / float(w)))), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=62, optimize=False)
            return buf.getvalue()

        try:
            jpg = await asyncio.to_thread(_snap_jpeg)
        except Exception as exc:
            return web.json_response({"ok": False, "message": f"Screen capture failed: {exc}"}, status=500)
        return web.Response(body=jpg, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def handle_ws_mobile(self, request: web.Request) -> web.WebSocketResponse:
        sid = self._require_mobile_auth(request)
        if not sid:
            ws_err = web.WebSocketResponse()
            await ws_err.prepare(request)
            await ws_err.close(code=4001, message=b"Unauthorized")
            return ws_err
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.ws_mgr.register_hud(ws)
        if sid != "bearer":
            self._mobile_ws_by_sess.setdefault(sid, set()).add(ws)
        snap = self.telemetry.snapshot(
            pi_online=self.ws_mgr.pi_online,
            pi_device_id=self.ws_mgr.pi_device.device_id if self.ws_mgr.pi_device else None,
            pi_last_seen=self.ws_mgr.pi_device.last_heartbeat if self.ws_mgr.pi_device else None,
        )
        await ws.send_json(make_message(MessageType.TELEMETRY, snap.model_dump()))
        await ws.send_json(make_message(MessageType.STATE_CHANGE, {"state": self.ws_mgr.state.value}))
        try:
            async for _ in ws:
                pass
        finally:
            self.ws_mgr.unregister_hud(ws)
            if sid != "bearer":
                self._mobile_ws_by_sess.get(sid, set()).discard(ws)
        return ws

    async def handle_workflows_get(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": True,
                "recording": self.workflows.recording_name,
                "workflows": self.workflows.list_workflows(),
            }
        )

    async def handle_workflow_delete(self, request: web.Request) -> web.Response:
        wname = request.match_info.get("name", "")
        ok = self.workflows.delete_workflow(wname)
        return web.json_response({"ok": ok}, status=200 if ok else 404)

    def build_app(self) -> web.Application:
        app = web.Application(client_max_size=10 * 1024 * 1024)
        app.on_startup.append(self.on_startup)
        app.on_cleanup.append(self.on_cleanup)
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/mobile", self.handle_mobile_redirect)
        app.router.add_get("/mobile/", self.handle_mobile_index)
        app.router.add_get("/mobile/sw.js", self.handle_mobile_sw)
        app.router.add_get("/mobile/pair", self.handle_mobile_pair)
        app.router.add_get("/api/phone_pair", self.handle_phone_pair_info)
        app.router.add_post("/api/phone_pair/reset", self.handle_phone_pair_reset)
        app.router.add_static("/mobile", str(MOBILE_DIR))
        app.router.add_post("/api/mobile/auth", self.handle_mobile_auth)
        app.router.add_post("/api/mobile/logout", self.handle_mobile_logout)
        app.router.add_get("/api/mobile/status", self.handle_mobile_status)
        app.router.add_post("/api/mobile/command", self.handle_mobile_command)
        app.router.add_post("/api/mobile/action", self.handle_mobile_action)
        app.router.add_post("/api/mobile/voice", self.handle_mobile_voice)
        app.router.add_get("/api/mobile/screen", self.handle_mobile_screen)
        app.router.add_get("/ws/mobile", self.handle_ws_mobile)
        app.router.add_get("/showcase", self.handle_showcase_redirect)
        app.router.add_get("/showcase/", self.handle_showcase_index)
        app.router.add_static("/showcase", str(Path(self.settings.root_dir) / "showcase"))
        app.router.add_get("/health", self.handle_health)
        app.router.add_get("/api/status", self.handle_status)
        app.router.add_post("/api/command", self.handle_command_http)
        app.router.add_post("/api/voice", self.handle_voice_http)
        app.router.add_get("/api/memory", self.handle_memory_get)
        app.router.add_get("/api/workflows", self.handle_workflows_get)
        app.router.add_delete("/api/workflows/{name}", self.handle_workflow_delete)
        app.router.add_post("/api/memory/notes", self.handle_memory_note_add)
        app.router.add_delete("/api/memory/notes/{note_id}", self.handle_memory_note_delete)
        app.router.add_get("/ws/pi", self.handle_ws_pi)
        app.router.add_get("/ws/hud", self.handle_ws_hud)
        app.router.add_get("/pi", self.handle_pi_hud)
        app.router.add_get("/pi/", self.handle_pi_hud)
        app.router.add_get("/pi/{name}", self.handle_pi_hud_asset)
        app.router.add_post("/api/pi_debug", self.handle_pi_debug)
        app.router.add_post("/api/pi_fb", self.handle_pi_fb)
        app.router.add_get("/favicon.ico", self.handle_favicon)
        app.router.add_static("/static", str(STATIC_DIR))
        return app


def main() -> None:
    hub = SkydiveHub()
    web.run_app(hub.build_app(), host=hub.settings.host, port=hub.settings.port)


if __name__ == "__main__":
    main()

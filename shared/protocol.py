"""Shared SKYDIVE protocol constants, event types, and operating states."""

from __future__ import annotations

from enum import Enum

PROTOCOL_VERSION = "1.0"
DEFAULT_PORT = 9000
DEFAULT_SAMPLE_RATE = 16000
DEFAULT_CHANNELS = 1
HEARTBEAT_INTERVAL_SEC = 5
CONNECTION_TIMEOUT_SEC = 20


class SystemState(str, Enum):
    STANDBY = "STANDBY"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    PLANNING = "PLANNING"
    EXECUTING = "EXECUTING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"


class MessageType(str, Enum):
    # Auth & lifecycle
    AUTH = "auth"
    AUTH_OK = "auth_ok"
    AUTH_ERROR = "auth_error"
    HEARTBEAT = "heartbeat"
    HEARTBEAT_ACK = "heartbeat_ack"
    DEVICE_STATUS = "device_status"

    # Telemetry & HUD state
    TELEMETRY = "telemetry"
    STATE_CHANGE = "state_change"
    LOG = "log"

    # Audio & voice pipeline (Phase 2)
    AUDIO_LEVEL = "audio_level"
    AUDIO_START = "audio_start"
    AUDIO_CHUNK = "audio_chunk"
    AUDIO_END = "audio_end"
    TRANSCRIPT = "transcript"
    LIVE_CAPTION = "live_caption"
    TTS_STATE = "tts_state"

    # Commands & agents
    COMMAND = "command"
    ACTION_RESULT = "action_result"
    CONFIRM_REQUEST = "confirm_request"
    CONFIRM_RESPONSE = "confirm_response"

    # Controls
    STOP = "stop"
    START_LISTENING = "start_listening"
    STOP_LISTENING = "stop_listening"
    REQUEST_STATUS = "request_status"
    CLEAR_LOGS = "clear_logs"
    GESTURE_ACTION = "gesture_action"
    ERROR = "error"

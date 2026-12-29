"""Configuration loader for SKYDIVE PC Hub — keeps all paths & caches inside the app folder."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(os.getenv("SKYDIVE_ROOT") or Path(__file__).resolve().parent.parent).resolve()
ENV_PATH = ROOT_DIR / ".env"

# Redirect caches & temp strictly away from C:
CACHE_DIR = ROOT_DIR / "cache"
LOGS_DIR = ROOT_DIR / "logs"
DATA_DIR = ROOT_DIR / "data"
MODELS_DIR = ROOT_DIR / "models"

for _d in (ROOT_DIR, CACHE_DIR, CACHE_DIR / "temp", CACHE_DIR / "hf", CACHE_DIR / "xdg", LOGS_DIR, DATA_DIR, MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

os.environ.setdefault("TEMP", str(CACHE_DIR / "temp"))
os.environ.setdefault("TMP", str(CACHE_DIR / "temp"))
os.environ.setdefault("HF_HOME", str(CACHE_DIR / "hf"))
os.environ.setdefault("XDG_CACHE_HOME", str(CACHE_DIR / "xdg"))


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        values[k.strip()] = v.strip()
    return values


def _ensure_env_secret(path: Path, key: str, value_fn) -> str:
    env_vals = _read_env_file(path)
    existing = os.getenv(key, "").strip() or env_vals.get(key, "").strip()
    if existing:
        return existing

    val = value_fn()
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
        replaced = False
        for i, line in enumerate(lines):
            if line.strip().startswith(f"{key}="):
                lines[i] = f"{key}={val}"
                replaced = True
                break
        if not replaced:
            lines.append(f"{key}={val}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    else:
        path.write_text(f"{key}={val}\n", encoding="utf-8")
    return val


def _ensure_token_in_env(path: Path) -> str:
    return _ensure_env_secret(path, "SKYDIVE_AUTH_TOKEN", lambda: secrets.token_urlsafe(32))


def _generate_device_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # Unambiguous chars (no 0/O/1/I)
    p1 = "".join(secrets.choice(alphabet) for _ in range(4))
    p2 = "".join(secrets.choice(alphabet) for _ in range(4))
    return f"BDY-{p1}-{p2}"


def _ensure_mobile_credentials(path: Path) -> tuple[str, str, str, str]:
    tok = _ensure_env_secret(path, "BUDDY_MOBILE_TOKEN", lambda: secrets.token_urlsafe(32))
    pin = _ensure_env_secret(path, "BUDDY_MOBILE_PIN", lambda: f"{secrets.randbelow(900000) + 100000}")
    code = _ensure_env_secret(path, "BUDDY_DEVICE_CODE", _generate_device_code)
    pc_secret = _ensure_env_secret(path, "BUDDY_PC_SECRET", lambda: secrets.token_urlsafe(32))
    return tok, pin, code, pc_secret


@dataclass
class Settings:
    root_dir: Path = ROOT_DIR
    host: str = "0.0.0.0"
    port: int = 9000
    pc_ip: str = "127.0.0.1"
    user_name: str = "friend"
    auth_token: str = ""
    mobile_token: str = ""
    mobile_pin: str = ""
    device_code: str = ""
    pc_secret: str = ""
    relay_url: str = "wss://buddy-by-hacklab.tanmaytulivlogs.workers.dev"
    approved_dirs: list[Path] = field(default_factory=list)
    stt_engine: str = "faster_whisper_tiny"
    whisper_model: str = "tiny.en"
    sample_rate: int = 16000
    channels: int = 1
    db_path: Path = DATA_DIR / "skydive.db"
    log_path: Path = LOGS_DIR / "skydive.log"
    audit_log_path: Path = LOGS_DIR / "audit.jsonl"
    cloud_provider: str = "none"
    cloud_api_key: str = ""
    cloud_model: str = ""
    gemini_api_key: str = ""
    gemini_vision_model: str = "gemini-flash-lite-latest"
    nvidia_api_key: str = ""
    nvidia_chat_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    nvidia_vision_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"


def load_settings() -> Settings:
    env_vals = _read_env_file(ENV_PATH)

    def get(key: str, default: str = "") -> str:
        return os.getenv(key, env_vals.get(key, default)).strip()

    token = _ensure_token_in_env(ENV_PATH)
    mobile_token, mobile_pin, device_code, pc_secret = _ensure_mobile_credentials(ENV_PATH)
    raw_dirs = get("SKYDIVE_APPROVED_DIRS", str(ROOT_DIR))
    approved = [Path(d.strip()).resolve() for d in raw_dirs.split(";") if d.strip()]

    return Settings(
        root_dir=ROOT_DIR,
        host=get("SKYDIVE_HOST", "0.0.0.0"),
        port=int(get("SKYDIVE_PORT", "9000")),
        pc_ip=get("SKYDIVE_PC_IP", "127.0.0.1"),
        user_name=get("BUDDY_USER_NAME", "friend"),
        auth_token=token,
        mobile_token=mobile_token,
        mobile_pin=mobile_pin,
        device_code=device_code,
        pc_secret=pc_secret,
        relay_url=get("BUDDY_RELAY_URL", "wss://buddy-by-hacklab.tanmaytulivlogs.workers.dev"),
        approved_dirs=approved,
        stt_engine=get("SKYDIVE_STT_ENGINE", "faster_whisper_tiny"),
        whisper_model=get("SKYDIVE_WHISPER_MODEL", "tiny.en"),
        sample_rate=int(get("SKYDIVE_SAMPLE_RATE", "16000")),
        channels=int(get("SKYDIVE_CHANNELS", "1")),
        cloud_provider=get("SKYDIVE_CLOUD_PROVIDER", "none"),
        cloud_api_key=get("SKYDIVE_CLOUD_API_KEY", ""),
        cloud_model=get("SKYDIVE_CLOUD_MODEL", ""),
        gemini_api_key=get("SKYDIVE_GEMINI_API_KEY", ""),
        gemini_vision_model=get("SKYDIVE_GEMINI_VISION_MODEL", "gemini-flash-lite-latest"),
        nvidia_api_key=get("SKYDIVE_NVIDIA_API_KEY", ""),
        nvidia_chat_model=get("SKYDIVE_NVIDIA_CHAT_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"),
        nvidia_vision_model=get("SKYDIVE_NVIDIA_VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    )

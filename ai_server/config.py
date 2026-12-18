from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv_file(env_path: Path) -> None:
    """Minimal .env loader (no external dependency required)."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _as_bool(val: str, default: bool) -> bool:
    if not val:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    project_root: Path
    gemini_api_key: str
    gemini_model: str
    driver: str
    upper_body_only: bool
    speed_scale: float
    uart_port: str
    uart_baud: int
    tts_voice: str
    tts_pitch: str
    studio_host: str
    studio_port: int
    studio_auth_enabled: bool = True
    studio_password_hash: str = ""
    studio_admin_password: str = ""
    studio_session_secret: str = ""
    wake_word: str = "小飛俠"
    wake_window_sec: float = 20.0
    bridge_url: str = ""

    @classmethod
    def load(cls, project_root: Path) -> "Settings":
        load_dotenv_file(project_root / ".env")
        return cls(
            project_root=project_root,
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
            driver=os.getenv("ATOM_DRIVER", "mock").strip().lower() or "mock",
            upper_body_only=_as_bool(os.getenv("ATOM_UPPER_BODY_ONLY", "true"), True),
            speed_scale=float(os.getenv("ATOM_SPEED_SCALE", "0.5")),
            uart_port=os.getenv("ATOM_UART_PORT", "/dev/ttyAMA0"),
            uart_baud=int(os.getenv("ATOM_UART_BAUD", "115200")),
            tts_voice=os.getenv("ATOM_TTS_VOICE", "zh-HK-HiuGaaiNeural"),
            tts_pitch=os.getenv("ATOM_TTS_PITCH", "+22Hz"),
            studio_host=os.getenv("STUDIO_HOST", "127.0.0.1"),
            studio_port=int(os.getenv("STUDIO_PORT", "8080")),
            studio_auth_enabled=_as_bool(os.getenv("STUDIO_AUTH_ENABLED", "true"), True),
            studio_password_hash=os.getenv("STUDIO_PASSWORD_HASH", "").strip(),
            studio_admin_password=os.getenv("STUDIO_ADMIN_PASSWORD", "").strip(),
            studio_session_secret=os.getenv("STUDIO_SESSION_SECRET", "").strip(),
            wake_word=os.getenv("ATOM_WAKE_WORD", "小飛俠").strip() or "小飛俠",
            wake_window_sec=float(os.getenv("ATOM_WAKE_WINDOW_SEC", "20")),
            bridge_url=os.getenv("ATOM_BRIDGE_URL", "").strip().rstrip("/"),
        )

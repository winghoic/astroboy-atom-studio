from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests
from PIL import Image, ImageDraw, ImageFont

from ai_server.gemini_agent import GEMINI_API_BASE
from robot.motion_player import MotionPlayer


class CameraSurveillanceService:
    """
    Home surveillance service for Kodansha ATOM's head camera (/dev/video0 V4L2).
    - Supports 'mock' simulator feed (pans dynamically with ATOM's head_yaw / head_pitch!)
      and 'v4l2' / 'remote_mjpeg' live hardware camera feeds when ATOM is online.
    - Supports Arm/Disarm, manual or motion-triggered snapshot saving, head pan-tilt
      patrol (upper-body safe), and Cantonese Gemini Vision scene analysis.
    """

    def __init__(
        self,
        motion_player: MotionPlayer,
        snapshots_dir: Path,
        source: str = "mock",
        device_index: int = 0,
        remote_snapshot_url: str = "",
    ) -> None:
        self.motion_player = motion_player
        self.snapshots_dir = snapshots_dir
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.events_file = self.snapshots_dir / "events.json"

        self.source = source  # "mock", "v4l2", or "remote_http"
        self.device_index = device_index
        self.remote_snapshot_url = remote_snapshot_url

        self.armed: bool = False
        self.patrol_active: bool = False
        self.privacy_shutter: bool = False
        self._patrol_task: Optional[asyncio.Task] = None
        self._mock_intruder_until: float = 0.0
        self._last_motion_ts: float = 0.0
        self._frame_seq: int = 0
        self._events: List[Dict[str, Any]] = self._load_events()

    def _load_events(self) -> List[Dict[str, Any]]:
        if not self.events_file.exists():
            return []
        try:
            return json.loads(self.events_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save_events(self) -> None:
        self._events = self._events[-50:]
        self.events_file.write_text(
            json.dumps(self._events, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def status(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "armed": self.armed,
            "patrol_active": self.patrol_active,
            "privacy_shutter": self.privacy_shutter,
            "remote_snapshot_url": self.remote_snapshot_url,
            "snapshot_count": len(self._events),
            "last_motion_ts": self._last_motion_ts,
        }

    def list_events(self) -> List[Dict[str, Any]]:
        return list(reversed(self._events))

    async def set_config(
        self,
        armed: Optional[bool] = None,
        privacy_shutter: Optional[bool] = None,
        source: Optional[str] = None,
        remote_snapshot_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        if armed is not None:
            self.armed = bool(armed)
        if privacy_shutter is not None:
            self.privacy_shutter = bool(privacy_shutter)
        if source is not None and source in ("mock", "v4l2", "remote_http"):
            self.source = source
        if remote_snapshot_url is not None:
            self.remote_snapshot_url = remote_snapshot_url.strip()
        await self.motion_player.broadcast("surveillance", {"surveillance": self.status()})
        return self.status()

    def _render_mock_frame(self) -> bytes:
        """Generates a crisp 640x360 live simulated room view that pans with ATOM's head."""
        self._frame_seq += 1
        w, h = 640, 360
        pose = self.motion_player.driver.get_pose()
        yaw = float(pose.get("head_yaw", 0.0))
        pitch = float(pose.get("head_pitch", 0.0))

        img = Image.new("RGB", (w, h), (12, 18, 30))
        draw = ImageDraw.Draw(img)

        if self.privacy_shutter:
            draw.rectangle([0, 0, w, h], fill=(10, 14, 24))
            draw.text((210, 160), "PRIVACY SHUTTER ENABLED", fill=(148, 163, 184))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return buf.getvalue()

        # Room perspective shifts opposite to head yaw/pitch
        pan_x = int(-yaw * 3.0)
        pan_y = int(pitch * 2.5)

        # Back wall & floor
        horizon = 230 + pan_y
        draw.rectangle([0, 0, w, horizon], fill=(22, 32, 50))
        draw.rectangle([0, horizon, w, h], fill=(30, 41, 59))
        draw.line([(0, horizon), (w, horizon)], fill=(71, 85, 105), width=2)

        # Window on left wall (visible when looking left/center)
        wx = 110 + pan_x
        wy = 60 + pan_y
        draw.rectangle([wx, wy, wx + 130, wy + 110], fill=(15, 40, 75), outline=(100, 116, 139), width=3)
        draw.line([(wx + 65, wy), (wx + 65, wy + 110)], fill=(100, 116, 139), width=2)
        draw.line([(wx, wy + 55), (wx + 130, wy + 55)], fill=(100, 116, 139), width=2)

        # Doorway on right wall (visible when looking right/center)
        dx = 430 + pan_x
        dy = 72 + pan_y
        draw.rectangle([dx, dy, dx + 100, horizon], fill=(51, 65, 85), outline=(148, 163, 184), width=3)
        draw.ellipse([dx + 14, dy + 82, dx + 22, dy + 90], fill=(250, 204, 21))

        # Desk & lamp in center
        tx = 250 + pan_x
        ty = 185 + pan_y
        draw.rectangle([tx, ty, tx + 140, ty + 16], fill=(120, 80, 50), outline=(160, 110, 70), width=2)
        draw.rectangle([tx + 12, ty + 16, tx + 22, horizon + 18], fill=(90, 60, 40))
        draw.rectangle([tx + 118, ty + 16, tx + 128, horizon + 18], fill=(90, 60, 40))

        # Simulated moving visitor when test-motion is triggered
        now = time.time()
        motion_now = now < self._mock_intruder_until
        if motion_now:
            t = (self._mock_intruder_until - now)
            vx = int(320 + pan_x + math.sin(t * 2.5) * 90)
            vy = horizon - 90
            draw.ellipse([vx - 18, vy, vx + 18, vy + 36], fill=(248, 113, 113), outline=(254, 202, 202), width=2)
            draw.rounded_rectangle([vx - 26, vy + 38, vx + 26, horizon + 8], radius=10, fill=(239, 68, 68))
            draw.rectangle([vx - 34, vy - 8, vx + 34, horizon + 14], outline=(250, 204, 21), width=2)
            draw.text((vx - 32, vy - 22), "MOTION!", fill=(250, 204, 21))

        # Security HUD overlay
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        draw.rectangle([0, 0, w, 28], fill=(8, 12, 22))
        badge_col = (239, 68, 68) if self.armed else (56, 189, 248)
        draw.ellipse([10, 8, 22, 20], fill=badge_col)
        mode_txt = "REC / ARMED" if self.armed else "LIVE PREVIEW"
        draw.text((30, 8), f"ATOM HEAD CAM [SIM]  |  {mode_txt}  |  YAW {yaw:+.0f}  PITCH {pitch:+.0f}", fill=(226, 232, 240))
        draw.text((485, 8), ts, fill=(148, 163, 184))

        # Crosshair reticle
        cx, cy = w // 2, h // 2
        draw.line([(cx - 12, cy), (cx + 12, cy)], fill=(56, 189, 248), width=1)
        draw.line([(cx, cy - 12), (cx, cy + 12)], fill=(56, 189, 248), width=1)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=78)
        return buf.getvalue()

    def capture_jpeg_sync(self) -> bytes:
        if self.privacy_shutter or self.source == "mock":
            return self._render_mock_frame()

        if self.source == "remote_http" and self.remote_snapshot_url:
            try:
                r = requests.get(self.remote_snapshot_url, timeout=3)
                if r.status_code == 200 and r.content:
                    return r.content
            except Exception:
                pass
            return self._render_mock_frame()

        if self.source == "v4l2":
            try:
                import cv2  # type: ignore

                cap = cv2.VideoCapture(self.device_index)
                ok, frame = cap.read()
                cap.release()
                if ok:
                    ok2, enc = cv2.imencode(".jpg", frame)
                    if ok2:
                        return enc.tobytes()
            except Exception:
                pass
            return self._render_mock_frame()

        return self._render_mock_frame()

    async def capture_jpeg(self) -> bytes:
        return await asyncio.to_thread(self.capture_jpeg_sync)

    async def save_snapshot(self, reason: str = "manual", summary_yue: str = "") -> Dict[str, Any]:
        jpeg = await self.capture_jpeg()
        now = datetime.now()
        fname = f"snap_{now.strftime('%Y%m%d_%H%M%S_%f')[:19]}.jpg"
        out = self.snapshots_dir / fname
        out.write_bytes(jpeg)
        ev = {
            "id": fname[:-4],
            "filename": fname,
            "url": f"/api/camera/snapshots/{fname}",
            "timestamp": now.isoformat(timespec="seconds"),
            "reason": reason,
            "summary_yue": summary_yue,
            "pose": {
                "head_yaw": self.motion_player.driver.get_pose().get("head_yaw", 0.0),
                "head_pitch": self.motion_player.driver.get_pose().get("head_pitch", 0.0),
            },
        }
        self._events.append(ev)
        self._save_events()
        if reason == "motion":
            self._last_motion_ts = time.time()
        await self.motion_player.broadcast("surveillance_event", {"event": ev, "surveillance": self.status()})
        return ev

    async def simulate_motion_event(self) -> Dict[str, Any]:
        """Triggers a 6-second simulated motion event for testing surveillance alerts offline."""
        self._mock_intruder_until = time.time() + 6.0
        return await self.save_snapshot(
            reason="motion",
            summary_yue="偵測到畫面有移動！已自動影低相片存檔。",
        )

    async def analyze_scene_gemini(
        self,
        api_key: str,
        model: str,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        jpeg = await self.capture_jpeg()
        if not api_key:
            ev = await self.save_snapshot(
                reason="ai_check",
                summary_yue="未設定 GEMINI_API_KEY，已儲存即時畫面截圖。",
            )
            return {"ok": True, "summary_yue": ev["summary_yue"], "event": ev, "mode": "offline"}

        post_fn = http_post or requests.post
        url = f"{GEMINI_API_BASE}/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "image/jpeg",
                                "data": base64.b64encode(jpeg).decode("ascii"),
                            }
                        },
                        {
                            "text": (
                                "你係阿童木家居監控機械人。請用自然香港廣東話（1至2句）簡短匯報"
                                "而家鏡頭見到咩情況，有冇人或者異常情況。"
                            )
                        },
                    ],
                }
            ],
            "generationConfig": {"temperature": 0.3},
        }

        def _call() -> str:
            resp = post_fn(url, json=payload, timeout=25)
            if resp.status_code >= 400:
                raise RuntimeError(f"Gemini Vision error ({resp.status_code}): {resp.text[:240]}")
            data = resp.json()
            cands = data.get("candidates") or []
            if not cands:
                return "鏡頭畫面睇唔清楚，請再試一次。"
            parts = (cands[0].get("content") or {}).get("parts") or []
            return "".join(p.get("text", "") for p in parts).strip() or "畫面正常，未見異常。"

        summary = await asyncio.to_thread(_call)
        ev = await self.save_snapshot(reason="ai_check", summary_yue=summary)
        return {"ok": True, "summary_yue": summary, "event": ev, "mode": "gemini"}

    async def start_patrol(self) -> Dict[str, Any]:
        if self.patrol_active:
            return self.status()
        self.patrol_active = True
        await self.motion_player.broadcast("surveillance", {"surveillance": self.status()})

        async def _patrol_loop() -> None:
            # Sweeps all 4 corners of the room + center within safe head limits (-60..+60, -30..+35)
            waypoints = [
                {"head_yaw": -55.0, "head_pitch": 20.0},   # Top-Left corner
                {"head_yaw": 0.0,   "head_pitch": 15.0},   # Upper Center
                {"head_yaw": 55.0,  "head_pitch": 20.0},   # Top-Right corner
                {"head_yaw": 55.0,  "head_pitch": -18.0},  # Bottom-Right corner
                {"head_yaw": 0.0,   "head_pitch": -15.0},  # Lower Center
                {"head_yaw": -55.0, "head_pitch": -18.0},  # Bottom-Left corner
                {"head_yaw": 0.0,   "head_pitch": 0.0},    # Center
            ]
            idx = 0
            try:
                while self.patrol_active and not self.motion_player.safety.estop_active:
                    wp = waypoints[idx % len(waypoints)]
                    await self.motion_player.interpolate_to(wp, duration_ms=1100, easing="ease_in_out")
                    await asyncio.sleep(1.5)
                    idx += 1
            except asyncio.CancelledError:
                pass
            finally:
                self.patrol_active = False
                await self.motion_player.broadcast("surveillance", {"surveillance": self.status()})

        self._patrol_task = asyncio.create_task(_patrol_loop())
        return self.status()

    async def stop_patrol(self) -> Dict[str, Any]:
        self.patrol_active = False
        if self._patrol_task and not self._patrol_task.done():
            self._patrol_task.cancel()
        await self.motion_player.broadcast("surveillance", {"surveillance": self.status()})
        return self.status()

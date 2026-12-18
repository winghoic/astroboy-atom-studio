from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional

from robot.models import MotionAction, validate_safe_id
from robot.safety import SafetyError, SafetyGuard
from robot.servo_interface import JointCatalog, ServoDriver


EventCallback = Callable[[Dict[str, object]], Awaitable[None]]


def _ease(t: float, mode: str) -> float:
    t = max(0.0, min(1.0, t))
    if mode == "ease_in_out":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    return t


class MotionPlayer:
    """Manages saved motions and streams smooth 50 Hz interpolated poses to the driver."""

    TICK_HZ = 50.0

    def __init__(
        self,
        catalog: JointCatalog,
        driver: ServoDriver,
        safety: SafetyGuard,
        motions_dir: Path,
    ) -> None:
        self.catalog = catalog
        self.driver = driver
        self.safety = safety
        self.motions_dir = motions_dir
        self.motions_dir.mkdir(parents=True, exist_ok=True)

        self._listeners: List[EventCallback] = []
        self._play_lock = asyncio.Lock()
        self._active_task: Optional[asyncio.Task] = None
        self._current_motion_id: Optional[str] = None
        self._expression: str = "neutral"
        self._speech_caption: str = ""

    def add_listener(self, cb: EventCallback) -> None:
        if cb not in self._listeners:
            self._listeners.append(cb)

    def remove_listener(self, cb: EventCallback) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    async def broadcast(self, event_type: str = "state", extra: Optional[Dict[str, object]] = None) -> None:
        payload: Dict[str, object] = {
            "type": event_type,
            "pose": self.driver.get_pose(),
            "safety": self.safety.status(),
            "driver": self.driver.status(),
            "playing_motion": self._current_motion_id,
            "expression": self._expression,
            "speech_caption": self._speech_caption,
        }
        if extra:
            payload.update(extra)
        for cb in list(self._listeners):
            try:
                await cb(payload)
            except Exception:
                pass

    async def set_expression(self, expression: str, caption: Optional[str] = None) -> None:
        self._expression = expression
        if caption is not None:
            self._speech_caption = caption
        await self.broadcast("display")

    # ---- Motion Library CRUD ----

    def list_motions(self) -> List[MotionAction]:
        items: List[MotionAction] = []
        for path in sorted(self.motions_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append(MotionAction(**data))
            except Exception:
                continue
        return items

    def get_motion(self, motion_id: str) -> Optional[MotionAction]:
        safe_id = validate_safe_id(motion_id)
        path = self.motions_dir / f"{safe_id}.json"
        if not path.exists():
            return None
        return MotionAction(**json.loads(path.read_text(encoding="utf-8")))

    def save_motion(self, motion: MotionAction) -> MotionAction:
        path = self.motions_dir / f"{motion.id}.json"
        path.write_text(
            json.dumps(motion.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return motion

    def delete_motion(self, motion_id: str) -> bool:
        safe_id = validate_safe_id(motion_id)
        path = self.motions_dir / f"{safe_id}.json"
        if path.exists():
            path.unlink()
            return True
        return False

    # ---- Direct Jogging & Playback ----

    async def set_pose_immediate(self, requested_joints: Dict[str, float]) -> Dict[str, object]:
        current = self.driver.get_pose()
        sanitized, warnings = self.safety.sanitize_pose(requested_joints, current)
        if sanitized:
            self.driver.set_pose(sanitized)
        await self.broadcast("pose", {"warnings": warnings})
        return {"pose": self.driver.get_pose(), "warnings": warnings}

    async def return_to_seated(self, duration_ms: int = 700) -> Dict[str, object]:
        target = {
            name: self.catalog.by_name[name].seated_deg
            for name in self.catalog.upper_names
        }
        return await self.interpolate_to(target, duration_ms=duration_ms, easing="ease_in_out")

    async def interpolate_to(
        self,
        target_joints: Dict[str, float],
        duration_ms: int = 600,
        easing: str = "ease_in_out",
    ) -> Dict[str, object]:
        start_pose = self.driver.get_pose()
        sanitized, warnings = self.safety.sanitize_pose(target_joints, start_pose)
        if not sanitized:
            return {"pose": self.driver.get_pose(), "warnings": warnings}

        safe_ms = self.safety.safe_duration_ms(start_pose, sanitized, duration_ms)
        steps = max(1, int(round((safe_ms / 1000.0) * self.TICK_HZ)))
        dt = (safe_ms / 1000.0) / steps

        for i in range(1, steps + 1):
            if self.safety.estop_active:
                raise SafetyError("Motion halted by Emergency Stop.")
            alpha = _ease(i / steps, easing)
            frame: Dict[str, float] = {}
            for name, end_val in sanitized.items():
                s_val = start_pose.get(name, end_val)
                frame[name] = round(s_val + (end_val - s_val) * alpha, 2)
            self.driver.set_pose(frame)
            await self.broadcast("pose")
            await asyncio.sleep(dt)

        return {"pose": self.driver.get_pose(), "warnings": warnings, "duration_ms": safe_ms}

    async def play_motion(self, motion: MotionAction) -> Dict[str, object]:
        if self.safety.estop_active:
            raise SafetyError("Emergency Stop is active. Reset E-Stop before playing motions.")

        all_warnings: List[str] = []
        async with self._play_lock:
            self._current_motion_id = motion.id
            await self.broadcast("motion_start", {"motion_id": motion.id})
            try:
                for kf in motion.keyframes:
                    if self.safety.estop_active:
                        raise SafetyError("Motion interrupted by Emergency Stop.")
                    res = await self.interpolate_to(
                        kf.joints,
                        duration_ms=kf.duration_ms,
                        easing=kf.easing,
                    )
                    all_warnings.extend(res.get("warnings", []))
            finally:
                self._current_motion_id = None
                await self.broadcast("motion_end", {"motion_id": motion.id})

        return {
            "motion_id": motion.id,
            "pose": self.driver.get_pose(),
            "warnings": all_warnings,
        }

    async def play_motion_by_id(self, motion_id: str) -> Dict[str, object]:
        motion = self.get_motion(motion_id)
        if motion is None:
            raise KeyError(f"Motion '{motion_id}' not found.")
        return await self.play_motion(motion)

    async def emergency_stop(self) -> Dict[str, object]:
        self.safety.trigger_estop()
        self.driver.emergency_stop()
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
        self._current_motion_id = None
        await self.broadcast("estop")
        return self.safety.status()

    async def clear_estop(self) -> Dict[str, object]:
        self.safety.clear_estop()
        self.driver.set_torque(True)
        await self.broadcast("estop_cleared")
        return self.safety.status()

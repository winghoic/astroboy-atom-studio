from __future__ import annotations

from typing import Dict, List, Tuple

from robot.servo_interface import JointCatalog


class SafetyError(RuntimeError):
    """Raised when a motion is blocked by E-Stop or safety policy."""


class SafetyGuard:
    """Enforces joint limits, angular velocity caps, upper-body-only lock, and E-Stop."""

    def __init__(
        self,
        catalog: JointCatalog,
        upper_body_only: bool = True,
        speed_scale: float = 0.5,
    ) -> None:
        self.catalog = catalog
        self.upper_body_only = upper_body_only
        self.speed_scale = max(0.1, min(1.0, float(speed_scale)))
        self.estop_active = False

    def trigger_estop(self) -> None:
        self.estop_active = True

    def clear_estop(self) -> None:
        self.estop_active = False

    def set_upper_body_only(self, enabled: bool) -> None:
        self.upper_body_only = bool(enabled)

    def set_speed_scale(self, scale: float) -> float:
        self.speed_scale = max(0.1, min(1.0, float(scale)))
        return self.speed_scale

    def sanitize_pose(
        self,
        requested: Dict[str, float],
        current_pose: Dict[str, float],
    ) -> Tuple[Dict[str, float], List[str]]:
        if self.estop_active:
            raise SafetyError("Emergency Stop is active. Reset E-Stop before moving servos.")

        sanitized: Dict[str, float] = {}
        warnings: List[str] = []

        for name, raw_val in requested.items():
            spec = self.catalog.by_name.get(name)
            if spec is None:
                warnings.append(f"Ignored unknown joint '{name}'.")
                continue

            if self.upper_body_only and spec.region == "lower":
                warnings.append(
                    f"Locked lower-body joint '{name}' (Upper-Body-Only safety mode is ON)."
                )
                continue

            val = float(raw_val)
            clamped = max(spec.min_deg, min(spec.max_deg, val))
            if clamped != val:
                warnings.append(
                    f"Clamped '{name}' from {val:.1f}deg to {clamped:.1f}deg "
                    f"(limits {spec.min_deg:.0f}..{spec.max_deg:.0f})."
                )
            sanitized[name] = round(clamped, 2)

        return sanitized, warnings

    def safe_duration_ms(
        self,
        from_pose: Dict[str, float],
        to_pose: Dict[str, float],
        requested_ms: int,
    ) -> int:
        """Ensure no joint exceeds its safe angular velocity * speed_scale."""
        min_required_ms = max(50, int(requested_ms / self.speed_scale))
        for name, target in to_pose.items():
            spec = self.catalog.by_name.get(name)
            if spec is None:
                continue
            start = from_pose.get(name, spec.seated_deg)
            delta = abs(target - start)
            max_vel = max(10.0, spec.max_deg_per_sec * self.speed_scale)
            needed_ms = int((delta / max_vel) * 1000.0)
            if needed_ms > min_required_ms:
                min_required_ms = needed_ms
        return min_required_ms

    def status(self) -> Dict[str, object]:
        return {
            "estop_active": self.estop_active,
            "upper_body_only": self.upper_body_only,
            "speed_scale": self.speed_scale,
        }

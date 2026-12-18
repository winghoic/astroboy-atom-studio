from __future__ import annotations

from typing import Dict, List, Optional

from robot.servo_interface import JointCatalog, ServoDriver


class MockServoDriver(ServoDriver):
    """Offline simulator driver for designing and testing ATOM actions on Windows/Linux."""

    def __init__(self, catalog: JointCatalog) -> None:
        super().__init__(catalog)
        self._connected = False
        self._pose: Dict[str, float] = catalog.seated_pose()
        self._torque: Dict[str, bool] = {j.name: True for j in catalog.joints}

    @property
    def driver_name(self) -> str:
        return "mock"

    @property
    def supports_readback(self) -> bool:
        return True

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def set_pose(self, joints: Dict[str, float]) -> None:
        if not self._connected:
            self.connect()
        for name, deg in joints.items():
            if name in self._pose:
                self._pose[name] = round(float(deg), 2)

    def get_pose(self) -> Dict[str, float]:
        return dict(self._pose)

    def set_torque(self, enabled: bool, joint_names: Optional[List[str]] = None) -> None:
        targets = joint_names if joint_names is not None else list(self._torque.keys())
        for name in targets:
            if name in self._torque:
                self._torque[name] = bool(enabled)

    def emergency_stop(self) -> None:
        for name in self._torque:
            self._torque[name] = False

    def status(self) -> Dict[str, object]:
        return {
            "driver": self.driver_name,
            "connected": self._connected,
            "supports_readback": self.supports_readback,
            "torque_enabled_count": sum(1 for v in self._torque.values() if v),
            "total_joints": len(self._pose),
        }

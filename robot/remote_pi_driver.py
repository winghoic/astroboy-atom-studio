from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

import requests

from robot.servo_interface import JointCatalog, ServoDriver


class RemotePiServoDriver(ServoDriver):
    """
    Controls real Kodansha ATOM hardware over Wi-Fi via pi_agent/atom_pi_bridge.py
    running on ATOM's Raspberry Pi 3 (e.g., http://192.168.1.29:8081).
    Rate-limits high-frequency 50 Hz studio ticks down to ~10 Hz smooth commands
    so ATOM's ActuatorTool/XMOS USB bus glides smoothly without queuing lag.
    """

    def __init__(self, catalog: JointCatalog, bridge_url: str) -> None:
        super().__init__(catalog)
        self.bridge_url = bridge_url.rstrip("/")
        self._connected = False
        self._pose: Dict[str, float] = catalog.seated_pose()
        self._last_sent_ts: float = 0.0
        self._last_sent_servos: Dict[int, float] = {}
        self._lock = threading.Lock()

    @property
    def driver_name(self) -> str:
        return "remote_pi"

    @property
    def supports_readback(self) -> bool:
        return True

    def connect(self) -> None:
        try:
            r = requests.get(f"{self.bridge_url}/health", timeout=2.5)
            self._connected = r.status_code == 200
        except Exception:
            self._connected = False

    def disconnect(self) -> None:
        self._connected = False

    def _to_robot_angle(self, name: str, ui_deg: float) -> float:
        """
        Maps ATOM Studio's friendly upper-body UI degrees into ATOM's calibrated
        0-point servo angle space (based on verified ServoBasicTable.def):
        - head_yaw (ID 3): -60..+60 directly
        - head_pitch (ID 2): -30..+12 directly
        - shoulder pitch (IDs 4, 7): UI 0..150 (raise arm up) -> robot 0..-150
        - shoulder roll (ID 5 right: 0..-95, ID 8 left: 0..+95)
        - elbow pitch (ID 6 right: 0..+95, ID 9 left: 0..-95)
        """
        if name == "head_pitch":
            return -float(ui_deg)
        if name == "r_shoulder_pitch":
            return -float(ui_deg)
        if name == "l_shoulder_pitch":
            return -float(ui_deg)
        if name == "r_shoulder_roll":
            return -float(ui_deg)
        if name == "l_shoulder_roll":
            return float(ui_deg)
        if name == "r_elbow_pitch":
            return float(ui_deg)
        if name == "l_elbow_pitch":
            return -float(ui_deg)
        return float(ui_deg)

    def set_pose(self, joints: Dict[str, float]) -> None:
        for name, deg in joints.items():
            if name in self._pose:
                self._pose[name] = round(float(deg), 2)

        now = time.time()
        with self._lock:
            # Rate limit to ~10 Hz (100ms) for smooth ActuatorTool motion
            if now - self._last_sent_ts < 0.11:
                return
            servos_to_send: Dict[str, float] = {}
            for name, deg in joints.items():
                spec = self.catalog.by_name.get(name)
                if not spec or spec.region != "upper":
                    continue
                robot_deg = round(self._to_robot_angle(name, deg), 1)
                prev = self._last_sent_servos.get(spec.servo_id)
                if prev is None or abs(robot_deg - prev) >= 1.5:
                    servos_to_send[str(spec.servo_id)] = robot_deg
                    self._last_sent_servos[spec.servo_id] = robot_deg
            if not servos_to_send:
                return
            self._last_sent_ts = now

        def _post() -> None:
            try:
                requests.post(
                    f"{self.bridge_url}/servo/pose",
                    json={"servos": servos_to_send, "duration_ms": 180},
                    timeout=2.5,
                )
            except Exception:
                pass

        threading.Thread(target=_post, daemon=True).start()

    def get_pose(self) -> Dict[str, float]:
        return dict(self._pose)

    def set_torque(self, enabled: bool, joint_names: Optional[List[str]] = None) -> None:
        ids = None
        if joint_names:
            ids = [self.catalog.by_name[n].servo_id for n in joint_names if n in self.catalog.by_name]
        try:
            requests.post(
                f"{self.bridge_url}/servo/torque",
                json={"enabled": bool(enabled), "ids": ids},
                timeout=3,
            )
        except Exception:
            pass

    def emergency_stop(self) -> None:
        try:
            requests.post(f"{self.bridge_url}/estop", timeout=3)
        except Exception:
            pass

    def status(self) -> Dict[str, object]:
        return {
            "driver": self.driver_name,
            "bridge_url": self.bridge_url,
            "connected": self._connected,
            "supports_readback": self.supports_readback,
        }

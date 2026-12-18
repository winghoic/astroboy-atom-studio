from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from robot.mock_driver import MockServoDriver
from robot.models import Keyframe, MotionAction
from robot.motion_player import MotionPlayer
from robot.safety import SafetyError, SafetyGuard
from robot.servo_interface import JointCatalog


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestSafetyAndMotion(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = JointCatalog.from_file(PROJECT_ROOT / "config" / "joints.json")
        self.driver = MockServoDriver(self.catalog)
        self.driver.connect()
        self.safety = SafetyGuard(self.catalog, upper_body_only=True, speed_scale=1.0)
        self.tmp = tempfile.TemporaryDirectory()
        self.player = MotionPlayer(
            self.catalog,
            self.driver,
            self.safety,
            motions_dir=Path(self.tmp.name),
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_upper_body_lock_blocks_legs_and_clamps_angles(self) -> None:
        res = asyncio.run(
            self.player.set_pose_immediate(
                {
                    "head_yaw": 120.0,       # exceeds +60 -> should clamp
                    "r_hip_pitch": 10.0,     # lower body -> should be locked
                    "r_shoulder_pitch": 45.0,
                }
            )
        )
        pose = res["pose"]
        self.assertEqual(pose["head_yaw"], 60.0)
        self.assertEqual(pose["r_shoulder_pitch"], 45.0)
        # r_hip_pitch must stay at seated_deg (85.0)
        self.assertEqual(pose["r_hip_pitch"], 85.0)
        self.assertTrue(any("Locked lower-body" in w for w in res["warnings"]))
        self.assertTrue(any("Clamped" in w for w in res["warnings"]))

    def test_estop_blocks_and_recovers(self) -> None:
        asyncio.run(self.player.emergency_stop())
        self.assertTrue(self.safety.estop_active)
        with self.assertRaises(SafetyError):
            asyncio.run(self.player.set_pose_immediate({"head_yaw": 10.0}))

        asyncio.run(self.player.clear_estop())
        self.assertFalse(self.safety.estop_active)
        res = asyncio.run(self.player.set_pose_immediate({"head_yaw": 10.0}))
        self.assertEqual(res["pose"]["head_yaw"], 10.0)

    def test_save_and_play_motion(self) -> None:
        action = MotionAction(
            id="salute_test",
            name="Salute Test",
            name_yue="敬禮測試",
            keyframes=[
                Keyframe(duration_ms=80, joints={"r_shoulder_pitch": 100.0, "r_elbow_pitch": 90.0}),
                Keyframe(duration_ms=80, joints={"r_shoulder_pitch": 0.0, "r_elbow_pitch": 15.0}),
            ],
        )
        self.player.save_motion(action)
        loaded = self.player.get_motion("salute_test")
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.name_yue, "敬禮測試")

        res = asyncio.run(self.player.play_motion_by_id("salute_test"))
        self.assertEqual(res["motion_id"], "salute_test")
        self.assertEqual(res["pose"]["r_shoulder_pitch"], 0.0)


if __name__ == "__main__":
    unittest.main()

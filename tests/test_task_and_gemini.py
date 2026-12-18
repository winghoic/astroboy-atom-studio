from __future__ import annotations

import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

from ai_server.cantonese_tts import CantoneseTTS
from ai_server.gemini_agent import GeminiCantoneseAgent
from ai_server.wake_word import WakeWordDetector
from robot.mock_driver import MockServoDriver
from robot.motion_player import MotionPlayer
from robot.safety import SafetyGuard
from robot.servo_interface import JointCatalog
from robot.task_runner import TaskRunner


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class _FakeHTTPResponse:
    def __init__(self, payload: Dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self) -> Dict[str, Any]:
        return self._payload


class TestTaskAndGemini(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        tmp_root = Path(self.tmp.name)
        shutil.copytree(PROJECT_ROOT / "data" / "motions", tmp_root / "motions")
        shutil.copytree(PROJECT_ROOT / "data" / "tasks", tmp_root / "tasks")

        self.catalog = JointCatalog.from_file(PROJECT_ROOT / "config" / "joints.json")
        self.driver = MockServoDriver(self.catalog)
        self.driver.connect()
        self.safety = SafetyGuard(self.catalog, upper_body_only=True, speed_scale=1.0)
        self.player = MotionPlayer(self.catalog, self.driver, self.safety, tmp_root / "motions")
        self.tts = CantoneseTTS(cache_dir=tmp_root / "audio", enable_http_tts=False)
        self.runner = TaskRunner(self.player, tmp_root / "tasks", speak_hook=self.tts.synthesize)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_offline_cantonese_trigger_runs_greeting_task(self) -> None:
        agent = GeminiCantoneseAgent(self.player, self.runner, self.tts, api_key="")
        res = asyncio.run(agent.handle_turn(text="阿童木，揮下手打招呼"))
        self.assertEqual(res["mode"], "offline_trigger_match")
        self.assertEqual(res["tool_events"][0]["task_id"], "cantonese_greeting")
        self.assertIn("阿童木", res["reply_yue"])

    def test_gemini_tool_call_teaches_new_motion_and_accepts_cantonese_audio(self) -> None:
        calls: List[Dict[str, Any]] = []
        responses = [
            _FakeHTTPResponse(
                {
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "teach_new_motion",
                                            "args": {
                                                "id": "salute",
                                                "name": "Salute",
                                                "name_yue": "敬禮",
                                                "description": "Right hand salute",
                                                "keyframes": [
                                                    {
                                                        "duration_ms": 80,
                                                        "joints": {
                                                            "r_shoulder_pitch": 120,
                                                            "r_elbow_pitch": 95,
                                                        },
                                                        "note": "Salute",
                                                    },
                                                    {
                                                        "duration_ms": 80,
                                                        "joints": {
                                                            "r_shoulder_pitch": 0,
                                                            "r_elbow_pitch": 15,
                                                        },
                                                        "note": "Relax",
                                                    },
                                                ],
                                            },
                                        }
                                    }
                                ],
                            }
                        }
                    ]
                }
            ),
            _FakeHTTPResponse(
                {
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {"text": "收到！我已經學識咗「敬禮」動作，仲即刻做咗一次畀你睇啦！"}
                                ],
                            }
                        }
                    ]
                }
            ),
        ]

        def fake_post(url: str, json: Dict[str, Any], timeout: int = 30) -> _FakeHTTPResponse:
            import copy
            calls.append({"url": url, "json": copy.deepcopy(json)})
            return responses.pop(0)

        agent = GeminiCantoneseAgent(
            self.player,
            self.runner,
            self.tts,
            api_key="test-fake-key",
            model="gemini-3.5-flash-lite",
            http_post=fake_post,
        )
        res = asyncio.run(
            agent.handle_turn(audio_bytes=b"FAKE_WEBM_CANTONESE_AUDIO", audio_mime="audio/webm")
        )
        self.assertEqual(res["mode"], "gemini")
        self.assertIn("敬禮", res["reply_yue"])
        self.assertEqual(len(calls), 2)
        # First call must include inlineData Cantonese audio
        first_parts = calls[0]["json"]["contents"][-1]["parts"]
        self.assertEqual(first_parts[0]["inlineData"]["mimeType"], "audio/webm")
        # Newly taught motion must be persisted to disk
        saved = self.player.get_motion("salute")
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertEqual(saved.name_yue, "敬禮")

    def test_cantonese_wake_word_siu_fei_hap(self) -> None:
        wk = WakeWordDetector(wake_word="小飛俠", awake_window_sec=15.0, require_wake_word=True)

        # 1. Background chatter without wake word -> ignored
        r0 = wk.process_utterance("今日天氣幾好喎", enforce_wake=True)
        self.assertEqual(r0["action"], "ignored")
        self.assertFalse(wk.is_awake)

        # 2. Saying "小飛俠" alone -> wakes up and opens awake window
        r1 = wk.process_utterance("小飛俠", enforce_wake=True)
        self.assertEqual(r1["action"], "woke_only")
        self.assertTrue(wk.is_awake)

        # 3. Follow-up command inside awake window runs without repeating wake word
        r2 = wk.process_utterance("揮下手打招呼", enforce_wake=True)
        self.assertEqual(r2["action"], "command")
        self.assertEqual(r2["command"], "揮下手打招呼")

        # 4. Sleep phrase puts robot back into standby
        r3 = wk.process_utterance("返去休息", enforce_wake=True)
        self.assertEqual(r3["action"], "sleep")
        self.assertFalse(wk.is_awake)

        # 5. One-shot "小飛俠，幫我打氣" wakes & strips wake word cleanly
        r4 = wk.process_utterance("小飛俠，幫我打氣", enforce_wake=True)
        self.assertEqual(r4["action"], "command")
        self.assertEqual(r4["command"], "幫我打氣")
        self.assertTrue(wk.is_awake)

    def test_classic_cantonese_time_and_dance(self) -> None:
        agent = GeminiCantoneseAgent(self.player, self.runner, self.tts, api_key="")
        res_time = asyncio.run(agent.handle_turn(text="而家幾點呀？"))
        self.assertEqual(res_time["mode"], "offline_time")
        self.assertIn("而家係", res_time["reply_yue"])
        self.assertIn("星期", res_time["reply_yue"])

        res_dance = asyncio.run(agent.handle_turn(text="跳隻舞畀我睇"))
        self.assertEqual(res_dance["mode"], "offline_trigger_match")
        self.assertEqual(res_dance["tool_events"][0]["task_id"], "dance_show")


if __name__ == "__main__":
    unittest.main()

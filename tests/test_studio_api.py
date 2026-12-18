from __future__ import annotations

import socket
import threading
import time
import unittest
from pathlib import Path

import requests
import uvicorn

from ai_server.config import Settings
from studio.app import create_app


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestStudioLiveAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.port = _free_port()
        settings = Settings(
            project_root=PROJECT_ROOT,
            gemini_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            driver="mock",
            upper_body_only=True,
            speed_scale=1.0,
            uart_port="/dev/ttyAMA0",
            uart_baud=115200,
            tts_voice="zh-HK-WanLungNeural",
            tts_pitch="+8Hz",
            studio_host="127.0.0.1",
            studio_port=self.port,
            studio_auth_enabled=True,
            studio_admin_password="test-admin-pw",
        )
        app = create_app(project_root=PROJECT_ROOT, settings=settings)
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"
        for _ in range(40):
            try:
                r = requests.get(f"{self.base}/api/auth/status", timeout=0.5)
                if r.status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)

    def tearDown(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=3)

    def test_studio_endpoints(self) -> None:
        # 1. Serve Studio HTML & block unauthenticated API calls with 401
        home = requests.get(f"{self.base}/", timeout=3)
        self.assertEqual(home.status_code, 200)
        self.assertIn("ATOM Studio", home.text)

        unauth = requests.get(f"{self.base}/api/state", timeout=3)
        self.assertEqual(unauth.status_code, 401)

        # Login with wrong password -> 401; correct password -> 200 + session cookie
        sess = requests.Session()
        bad = sess.post(f"{self.base}/api/auth/login", json={"password": "wrong"}, timeout=3)
        self.assertEqual(bad.status_code, 401)
        ok = sess.post(f"{self.base}/api/auth/login", json={"password": "test-admin-pw"}, timeout=3)
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.json()["authenticated"])

        # 2. Check state (authenticated)
        st = sess.get(f"{self.base}/api/state", timeout=3).json()
        self.assertEqual(len(st["joints"]), 18)
        self.assertTrue(st["safety"]["upper_body_only"])
        self.assertGreaterEqual(len(st["motions"]), 5)
        self.assertGreaterEqual(len(st["tasks"]), 3)

        # 3. Jog upper body + ensure legs remain locked
        jog = sess.post(
            f"{self.base}/api/pose",
            json={"joints": {"head_yaw": 25, "r_hip_pitch": 0}},
            timeout=3,
        ).json()
        self.assertEqual(jog["pose"]["head_yaw"], 25.0)
        self.assertEqual(jog["pose"]["r_hip_pitch"], 85.0)

        # 4. Run a Cantonese task via offline AI endpoint
        chat = sess.post(
            f"{self.base}/api/ai/chat",
            json={"text": "阿童木加油打氣"},
            timeout=10,
        ).json()
        self.assertEqual(chat["mode"], "offline_trigger_match")
        self.assertEqual(chat["tool_events"][0]["task_id"], "cheer_up")

        # 5. E-Stop blocks movement and clears cleanly
        es = sess.post(f"{self.base}/api/estop", timeout=3).json()
        self.assertTrue(es["estop_active"])
        blocked = sess.post(f"{self.base}/api/pose", json={"joints": {"head_yaw": 0}}, timeout=3)
        self.assertEqual(blocked.status_code, 409)
        cleared = sess.post(f"{self.base}/api/estop/clear", timeout=3).json()
        self.assertFalse(cleared["estop_active"])

        # 5b. Chest Display page & Home Surveillance endpoints
        chest = requests.get(f"{self.base}/chest", timeout=3)
        self.assertEqual(chest.status_code, 200)
        self.assertIn("ATOM CHEST OS", chest.text)

        frame = sess.get(f"{self.base}/api/camera/frame.jpg", timeout=5)
        self.assertEqual(frame.status_code, 200)
        self.assertEqual(frame.content[:2], b"\xff\xd8")  # Valid JPEG

        arm = sess.post(f"{self.base}/api/camera/config", json={"armed": True}, timeout=3).json()
        self.assertTrue(arm["armed"])
        snap = sess.post(f"{self.base}/api/camera/snapshot", json={"reason": "test"}, timeout=5)
        self.assertEqual(snap.status_code, 201)
        snap_data = snap.json()
        img_check = sess.get(f"{self.base}{snap_data['url']}", timeout=5)
        self.assertEqual(img_check.status_code, 200)

        # 6. Logout revokes access
        sess.post(f"{self.base}/api/auth/logout", timeout=3)
        after_out = sess.get(f"{self.base}/api/state", timeout=3)
        self.assertEqual(after_out.status_code, 401)


if __name__ == "__main__":
    unittest.main()

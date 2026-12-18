from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from ai_server.auth import SESSION_COOKIE_NAME, SESSION_TTL_SECONDS, StudioAuthManager
from ai_server.cantonese_tts import CantoneseTTS
from ai_server.config import Settings
from ai_server.gemini_agent import GeminiCantoneseAgent
from ai_server.wake_word import WakeWordDetector
from robot.camera_service import CameraSurveillanceService
from robot.mock_driver import MockServoDriver
from robot.models import MotionAction, TaskDefinition
from robot.motion_player import MotionPlayer
from robot.remote_pi_driver import RemotePiServoDriver
from robot.safety import SafetyError, SafetyGuard
from robot.servo_interface import JointCatalog, ServoDriver
from robot.task_runner import TaskRunner
from robot.vaio_driver import VaioSerialDriver


class StudioContext:
    def __init__(self, project_root: Path, settings: Optional[Settings] = None) -> None:
        self.project_root = project_root
        self.settings = settings or Settings.load(project_root)
        self.catalog = JointCatalog.from_file(project_root / "config" / "joints.json")

        if self.settings.driver == "remote_pi" and self.settings.bridge_url:
            self.driver: ServoDriver = RemotePiServoDriver(
                self.catalog,
                bridge_url=self.settings.bridge_url,
            )
        elif self.settings.driver == "vaio":
            self.driver = VaioSerialDriver(
                self.catalog,
                port=self.settings.uart_port,
                baudrate=self.settings.uart_baud,
            )
        else:
            self.driver = MockServoDriver(self.catalog)
        self.driver.connect()

        self.safety = SafetyGuard(
            self.catalog,
            upper_body_only=self.settings.upper_body_only,
            speed_scale=self.settings.speed_scale,
        )
        self.motion_player = MotionPlayer(
            catalog=self.catalog,
            driver=self.driver,
            safety=self.safety,
            motions_dir=project_root / "data" / "motions",
        )
        self.tts = CantoneseTTS(
            cache_dir=project_root / "data" / "audio_cache",
            voice=self.settings.tts_voice,
            pitch=self.settings.tts_pitch,
        )
        self.task_runner = TaskRunner(
            motion_player=self.motion_player,
            tasks_dir=project_root / "data" / "tasks",
            speak_hook=self.tts.synthesize,
        )
        self.ai_agent = GeminiCantoneseAgent(
            motion_player=self.motion_player,
            task_runner=self.task_runner,
            tts=self.tts,
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_model,
        )
        self.wake = WakeWordDetector(
            wake_word=self.settings.wake_word,
            awake_window_sec=self.settings.wake_window_sec,
            require_wake_word=True,
        )
        self.auth = StudioAuthManager(
            enabled=self.settings.studio_auth_enabled,
            password_hash=self.settings.studio_password_hash,
            plain_password=self.settings.studio_admin_password,
            session_secret=self.settings.studio_session_secret,
        )
        self.camera = CameraSurveillanceService(
            motion_player=self.motion_player,
            snapshots_dir=project_root / "data" / "surveillance",
            source="remote_http" if self.settings.bridge_url else "mock",
            remote_snapshot_url=f"{self.settings.bridge_url}/frame.jpg" if self.settings.bridge_url else "",
        )
        self.sockets: Set[WebSocket] = set()
        self.chest_sockets: Set[WebSocket] = set()
        self.motion_player.add_listener(self._broadcast_ws)

    def _play_on_robot_speaker_bg(self, audio_meta: Optional[Dict[str, object]]) -> None:
        if not self.settings.bridge_url or not isinstance(audio_meta, dict):
            return
        url = str(audio_meta.get("url", ""))
        if not url.startswith("/api/audio/"):
            return
        fname = url.rsplit("/", 1)[-1]
        mp3_path = self.tts.cache_dir / fname
        if not mp3_path.exists():
            return
        style = str(audio_meta.get("preset") or self.tts.preset or "boy_robot")

        import threading, requests as _req

        def _send() -> None:
            try:
                _req.post(
                    f"{self.settings.bridge_url}/speak_mp3",
                    params={"style": style},
                    data=mp3_path.read_bytes(),
                    timeout=20,
                )
            except Exception:
                pass

        threading.Thread(target=_send, daemon=True).start()

    async def _broadcast_ws(self, payload: Dict[str, object]) -> None:
        if payload.get("type") == "speak":
            self._play_on_robot_speaker_bg(payload.get("audio"))  # type: ignore[arg-type]
        dead: List[WebSocket] = []
        text = json.dumps(payload, ensure_ascii=False)
        for ws in list(self.sockets):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.sockets.discard(ws)

        # Read-only chest display feed (never exposes credentials or control commands)
        chest_payload = {
            "type": payload.get("type"),
            "expression": payload.get("expression"),
            "speech_caption": payload.get("speech_caption"),
            "text": payload.get("text"),
            "role": payload.get("role"),
            "prefix": payload.get("prefix"),
            "motion_id": payload.get("motion_id"),
            "task_name": payload.get("task_name"),
            "surveillance": self.camera.status(),
            "wake": self.wake.status(),
            "event": payload.get("event"),
        }
        chest_text = json.dumps(chest_payload, ensure_ascii=False)
        dead_chest: List[WebSocket] = []
        for ws in list(self.chest_sockets):
            try:
                await ws.send_text(chest_text)
            except Exception:
                dead_chest.append(ws)
        for ws in dead_chest:
            self.chest_sockets.discard(ws)

    def save_env_values(self, updates: Dict[str, str]) -> None:
        env_path = self.project_root / ".env"
        lines: List[str] = []
        if env_path.exists():
            lines = env_path.read_text(encoding="utf-8").splitlines()

        seen: Set[str] = set()
        new_lines: List[str] = []
        for line in lines:
            stripped = line.strip()
            if "=" in stripped and not stripped.startswith("#"):
                k = stripped.split("=", 1)[0].strip()
                if k in updates:
                    new_lines.append(f"{k}={updates[k]}")
                    seen.add(k)
                    continue
            new_lines.append(line)
        for k, v in updates.items():
            if k not in seen:
                new_lines.append(f"{k}={v}")
        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    def save_env_key(self, api_key: Optional[str], model: Optional[str]) -> None:
        updates: Dict[str, str] = {}
        if api_key is not None:
            updates["GEMINI_API_KEY"] = api_key.strip()
        if model is not None and model.strip():
            updates["GEMINI_MODEL"] = model.strip()
        if updates:
            self.save_env_values(updates)


def create_app(
    project_root: Optional[Path] = None,
    settings: Optional[Settings] = None,
) -> Starlette:
    root = project_root or Path(__file__).resolve().parent.parent
    ctx = StudioContext(root, settings=settings)
    static_dir = Path(__file__).resolve().parent / "static"

    async def index(_request: Request) -> Response:
        return FileResponse(static_dir / "index.html")

    async def chest_page(_request: Request) -> Response:
        return FileResponse(static_dir / "chest.html")

    # ---- Auth Endpoints ----

    def _set_session_cookie(resp: JSONResponse, token: str) -> JSONResponse:
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
        )
        return resp

    async def auth_status(request: Request) -> JSONResponse:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        return JSONResponse(ctx.auth.status(token))

    async def auth_setup(request: Request) -> JSONResponse:
        body = await request.json()
        password = str(body.get("password", ""))
        try:
            pw_hash = ctx.auth.setup_initial_password(password)
        except (ValueError, PermissionError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        ctx.save_env_values(
            {
                "STUDIO_PASSWORD_HASH": pw_hash,
                "STUDIO_SESSION_SECRET": ctx.auth.session_secret_hex,
            }
        )
        token = ctx.auth.create_session_token()
        return _set_session_cookie(JSONResponse(ctx.auth.status(token)), token)

    async def auth_login(request: Request) -> JSONResponse:
        body = await request.json()
        password = str(body.get("password", ""))
        if not ctx.auth.authenticate(password):
            return JSONResponse({"error": "Incorrect password."}, status_code=401)
        token = ctx.auth.create_session_token()
        return _set_session_cookie(JSONResponse(ctx.auth.status(token)), token)

    async def auth_logout(_request: Request) -> JSONResponse:
        resp = JSONResponse({"authenticated": False})
        resp.delete_cookie(SESSION_COOKIE_NAME)
        return resp

    async def auth_change_password(request: Request) -> JSONResponse:
        body = await request.json()
        current_pw = str(body.get("current_password", ""))
        new_pw = str(body.get("new_password", ""))
        try:
            pw_hash = ctx.auth.change_password(current_pw, new_pw)
        except (ValueError, PermissionError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        ctx.save_env_values(
            {
                "STUDIO_PASSWORD_HASH": pw_hash,
                "STUDIO_SESSION_SECRET": ctx.auth.session_secret_hex,
            }
        )
        token = ctx.auth.create_session_token()
        return _set_session_cookie(JSONResponse({"ok": True, **ctx.auth.status(token)}), token)

    async def get_state(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "joints": [j.model_dump() for j in ctx.catalog.joints],
                "pose": ctx.driver.get_pose(),
                "safety": ctx.safety.status(),
                "driver": ctx.driver.status(),
                "ai": ctx.ai_agent.status(),
                "tts": ctx.tts.status(),
                "wake": ctx.wake.status(),
                "surveillance": ctx.camera.status(),
                "expression": ctx.motion_player._expression,
                "speech_caption": ctx.motion_player._speech_caption,
                "motions": [m.model_dump() for m in ctx.motion_player.list_motions()],
                "tasks": [t.model_dump() for t in ctx.task_runner.list_tasks()],
            }
        )

    async def set_pose(request: Request) -> JSONResponse:
        body = await request.json()
        joints = body.get("joints") or {}
        try:
            res = await ctx.motion_player.set_pose_immediate(joints)
            return JSONResponse(res)
        except SafetyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)

    async def go_seated(request: Request) -> JSONResponse:
        duration_ms = 650
        try:
            body = await request.json()
            duration_ms = int(body.get("duration_ms", 650))
        except Exception:
            pass
        try:
            res = await ctx.motion_player.return_to_seated(duration_ms=duration_ms)
            return JSONResponse(res)
        except SafetyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)

    async def update_safety(request: Request) -> JSONResponse:
        body = await request.json()
        if "upper_body_only" in body:
            ctx.safety.set_upper_body_only(bool(body["upper_body_only"]))
        if "speed_scale" in body:
            ctx.safety.set_speed_scale(float(body["speed_scale"]))
        await ctx.motion_player.broadcast("safety")
        return JSONResponse(ctx.safety.status())

    async def estop(_request: Request) -> JSONResponse:
        status = await ctx.motion_player.emergency_stop()
        return JSONResponse(status)

    async def estop_clear(_request: Request) -> JSONResponse:
        status = await ctx.motion_player.clear_estop()
        return JSONResponse(status)

    # ---- Motions CRUD & Playback ----

    async def list_motions(_request: Request) -> JSONResponse:
        return JSONResponse({"motions": [m.model_dump() for m in ctx.motion_player.list_motions()]})

    async def save_motion(request: Request) -> JSONResponse:
        body = await request.json()
        try:
            motion = MotionAction(**body)
        except ValidationError as exc:
            return JSONResponse({"error": exc.errors()}, status_code=400)
        saved = ctx.motion_player.save_motion(motion)
        return JSONResponse(saved.model_dump(), status_code=201)

    async def delete_motion(request: Request) -> JSONResponse:
        motion_id = request.path_params["motion_id"]
        try:
            ok = ctx.motion_player.delete_motion(motion_id)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if not ok:
            return JSONResponse({"error": "Motion not found"}, status_code=404)
        return JSONResponse({"deleted": motion_id})

    async def play_motion(request: Request) -> JSONResponse:
        motion_id = request.path_params["motion_id"]
        try:
            res = await ctx.motion_player.play_motion_by_id(motion_id)
            return JSONResponse(res)
        except KeyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except SafetyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # ---- Tasks CRUD & Execution ----

    async def list_tasks(_request: Request) -> JSONResponse:
        return JSONResponse({"tasks": [t.model_dump() for t in ctx.task_runner.list_tasks()]})

    async def save_task(request: Request) -> JSONResponse:
        body = await request.json()
        try:
            task = TaskDefinition(**body)
        except ValidationError as exc:
            return JSONResponse({"error": exc.errors()}, status_code=400)
        saved = ctx.task_runner.save_task(task)
        return JSONResponse(saved.model_dump(), status_code=201)

    async def delete_task(request: Request) -> JSONResponse:
        task_id = request.path_params["task_id"]
        try:
            ok = ctx.task_runner.delete_task(task_id)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if not ok:
            return JSONResponse({"error": "Task not found"}, status_code=404)
        return JSONResponse({"deleted": task_id})

    async def run_task(request: Request) -> JSONResponse:
        task_id = request.path_params["task_id"]
        try:
            res = await ctx.task_runner.run_task_by_id(task_id)
            return JSONResponse(res)
        except KeyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except SafetyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # ---- Gemini Cantonese AI Server ----

    async def ai_config(request: Request) -> JSONResponse:
        body = await request.json()
        api_key = body.get("api_key")
        model = body.get("model")
        persist = bool(body.get("persist", False))
        status = ctx.ai_agent.configure(api_key=api_key, model=model)
        if persist:
            ctx.save_env_key(api_key=api_key, model=model)
        return JSONResponse(status)

    async def ai_chat(request: Request) -> JSONResponse:
        body = await request.json()
        text = str(body.get("text", "")).strip()
        enforce_wake = bool(body.get("enforce_wake", False))
        if not text:
            return JSONResponse({"error": "Empty text"}, status_code=400)

        wake_decision = ctx.wake.process_utterance(text, enforce_wake=enforce_wake)
        action = wake_decision["action"]

        if action == "ignored":
            return JSONResponse(
                {
                    "action": "ignored",
                    "reply_yue": "",
                    "wake": ctx.wake.status(),
                }
            )

        if action == "woke_only":
            reply = f"喺度！{ctx.wake.wake_word}準備好啦，請問有咩吩咐呀？"
            tts_meta = await ctx.tts.synthesize(reply)
            await ctx.motion_player.set_expression("listening", caption=reply)
            await ctx.motion_player.broadcast(
                "terminal_log",
                {"role": "user", "prefix": "WAKE >", "text": text, "wake": ctx.wake.status()},
            )
            await ctx.motion_player.broadcast(
                "speak",
                {"text": reply, "lang": "zh-HK", "audio": tts_meta, "wake": ctx.wake.status()},
            )
            if not ctx.safety.estop_active and ctx.motion_player.get_motion("nod_yes"):
                try:
                    await ctx.motion_player.play_motion_by_id("nod_yes")
                except Exception:
                    pass
            return JSONResponse(
                {
                    "action": "woke_only",
                    "reply_yue": reply,
                    "mode": "wake_word",
                    "tool_events": [{"tool": "wake_word", "matched": wake_decision["matched"]}],
                    "tts": tts_meta,
                    "wake": ctx.wake.status(),
                }
            )

        if action == "sleep":
            reply = f"好呀！{ctx.wake.wake_word}返去待機時鐘先，叫「{ctx.wake.wake_word}」隨時再搵我啦！"
            tts_meta = await ctx.tts.synthesize(reply)
            await ctx.motion_player.set_expression("sleepy", caption=reply)
            await ctx.motion_player.broadcast(
                "speak",
                {"text": reply, "lang": "zh-HK", "audio": tts_meta, "wake": ctx.wake.status()},
            )
            await ctx.motion_player.broadcast("sleep_clock", {"wake": ctx.wake.status()})
            return JSONResponse(
                {
                    "action": "sleep",
                    "reply_yue": reply,
                    "mode": "wake_sleep",
                    "tool_events": [],
                    "tts": tts_meta,
                    "wake": ctx.wake.status(),
                }
            )

        clean_cmd = str(wake_decision["command"] or text)
        try:
            res = await ctx.ai_agent.handle_turn(text=clean_cmd)
            res["action"] = "command"
            res["wake"] = ctx.wake.status()
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    async def wake_config(request: Request) -> JSONResponse:
        body = await request.json()
        st = ctx.wake.configure(
            wake_word=body.get("wake_word"),
            require_wake_word=body.get("require_wake_word"),
            awake_window_sec=body.get("awake_window_sec"),
        )
        await ctx.motion_player.broadcast("wake", {"wake": st})
        return JSONResponse(st)

    async def wake_sleep(_request: Request) -> JSONResponse:
        ctx.wake.sleep()
        st = ctx.wake.status()
        await ctx.motion_player.broadcast("sleep_clock", {"wake": st})
        return JSONResponse(st)

    async def ai_voice(request: Request) -> JSONResponse:
        audio_bytes = await request.body()
        if not audio_bytes:
            return JSONResponse({"error": "Empty audio payload"}, status_code=400)
        mime = request.headers.get("content-type", "audio/webm").split(";")[0].strip()
        hint_text = request.query_params.get("hint", "")
        try:
            res = await ctx.ai_agent.handle_turn(
                text=hint_text or None,
                audio_bytes=audio_bytes,
                audio_mime=mime or "audio/webm",
            )
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    async def ai_reset(_request: Request) -> JSONResponse:
        ctx.ai_agent.clear_history()
        return JSONResponse(ctx.ai_agent.status())

    async def tts_config(request: Request) -> JSONResponse:
        body = await request.json()
        preset = str(body.get("preset", "boy_robot")).strip()
        try:
            return JSONResponse(ctx.tts.set_preset(preset))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def tts_speak(request: Request) -> JSONResponse:
        body = await request.json()
        text = str(body.get("text", "")).strip()
        if "preset" in body and body["preset"]:
            try:
                ctx.tts.set_preset(str(body["preset"]))
            except ValueError:
                pass
        if not text:
            return JSONResponse({"error": "Empty text"}, status_code=400)
        meta = await ctx.tts.synthesize(text)
        ctx._play_on_robot_speaker_bg(meta)
        return JSONResponse({"text": text, "tts": meta})

    async def serve_audio(request: Request) -> Response:
        filename = request.path_params["filename"]
        if "/" in filename or "\\" in filename or ".." in filename:
            return JSONResponse({"error": "Invalid filename"}, status_code=400)
        path = ctx.tts.cache_dir / filename
        if not path.exists():
            return JSONResponse({"error": "Audio not found"}, status_code=404)
        return FileResponse(path, media_type="audio/mpeg")

    # ---- Home Surveillance & Camera Endpoints ----

    async def camera_stream(_request: Request) -> Response:
        import asyncio

        async def _gen():
            try:
                while True:
                    jpg = await ctx.camera.capture_jpeg()
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(jpg)).encode("ascii") + b"\r\n\r\n"
                        + jpg
                        + b"\r\n"
                    )
                    await asyncio.sleep(0.2)  # 5 fps smooth low-CPU stream for Pi 3
            except asyncio.CancelledError:
                return

        return StreamingResponse(_gen(), media_type="multipart/x-mixed-replace; boundary=frame")

    async def camera_frame(_request: Request) -> Response:
        jpg = await ctx.camera.capture_jpeg()
        return Response(jpg, media_type="image/jpeg")

    async def camera_config(request: Request) -> JSONResponse:
        body = await request.json()
        st = await ctx.camera.set_config(
            armed=body.get("armed"),
            privacy_shutter=body.get("privacy_shutter"),
            source=body.get("source"),
            remote_snapshot_url=body.get("remote_snapshot_url"),
        )
        return JSONResponse(st)

    async def camera_snapshot(request: Request) -> JSONResponse:
        reason = "manual"
        try:
            body = await request.json()
            reason = str(body.get("reason", "manual"))
        except Exception:
            pass
        ev = await ctx.camera.save_snapshot(reason=reason)
        return JSONResponse(ev, status_code=201)

    async def camera_simulate_motion(_request: Request) -> JSONResponse:
        ev = await ctx.camera.simulate_motion_event()
        return JSONResponse(ev, status_code=201)

    async def camera_analyze(_request: Request) -> JSONResponse:
        try:
            res = await ctx.camera.analyze_scene_gemini(
                api_key=ctx.ai_agent.api_key,
                model=ctx.ai_agent.model,
            )
            if res.get("summary_yue"):
                tts_meta = await ctx.tts.synthesize(res["summary_yue"])
                res["tts"] = tts_meta
                await ctx.motion_player.set_expression("listening", caption=res["summary_yue"])
                await ctx.motion_player.broadcast(
                    "speak", {"text": res["summary_yue"], "lang": "zh-HK", "audio": tts_meta}
                )
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    async def camera_events(_request: Request) -> JSONResponse:
        return JSONResponse({"events": ctx.camera.list_events(), "status": ctx.camera.status()})

    async def camera_snapshot_file(request: Request) -> Response:
        filename = request.path_params["filename"]
        if "/" in filename or "\\" in filename or ".." in filename:
            return JSONResponse({"error": "Invalid filename"}, status_code=400)
        path = ctx.camera.snapshots_dir / filename
        if not path.exists():
            return JSONResponse({"error": "Snapshot not found"}, status_code=404)
        return FileResponse(path, media_type="image/jpeg")

    async def camera_patrol_start(_request: Request) -> JSONResponse:
        return JSONResponse(await ctx.camera.start_patrol())

    async def camera_patrol_stop(_request: Request) -> JSONResponse:
        return JSONResponse(await ctx.camera.stop_patrol())

    async def ws_chest_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        ctx.chest_sockets.add(websocket)
        try:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "init",
                        "expression": ctx.motion_player._expression,
                        "speech_caption": ctx.motion_player._speech_caption,
                        "surveillance": ctx.camera.status(),
                    },
                    ensure_ascii=False,
                )
            )
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ctx.chest_sockets.discard(websocket)
        except Exception:
            ctx.chest_sockets.discard(websocket)

    async def ws_endpoint(websocket: WebSocket) -> None:
        token = websocket.cookies.get(SESSION_COOKIE_NAME)
        if not ctx.auth.verify_session_token(token):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        ctx.sockets.add(websocket)
        try:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "init",
                        "pose": ctx.driver.get_pose(),
                        "safety": ctx.safety.status(),
                        "driver": ctx.driver.status(),
                        "expression": ctx.motion_player._expression,
                        "speech_caption": ctx.motion_player._speech_caption,
                    },
                    ensure_ascii=False,
                )
            )
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ctx.sockets.discard(websocket)
        except Exception:
            ctx.sockets.discard(websocket)

    PUBLIC_API_PATHS = {
        "/api/auth/status",
        "/api/auth/setup",
        "/api/auth/login",
        "/api/auth/logout",
    }

    class AuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            path = request.url.path
            if ctx.auth.enabled and path.startswith("/api/") and path not in PUBLIC_API_PATHS:
                token = request.cookies.get(SESSION_COOKIE_NAME)
                if not ctx.auth.verify_session_token(token):
                    return JSONResponse({"error": "Authentication required"}, status_code=401)
            return await call_next(request)

    routes = [
        Route("/", index),
        Route("/chest", chest_page),
        Route("/api/auth/status", auth_status, methods=["GET"]),
        Route("/api/auth/setup", auth_setup, methods=["POST"]),
        Route("/api/auth/login", auth_login, methods=["POST"]),
        Route("/api/auth/logout", auth_logout, methods=["POST"]),
        Route("/api/auth/change-password", auth_change_password, methods=["POST"]),
        Route("/api/state", get_state, methods=["GET"]),
        Route("/api/pose", set_pose, methods=["POST"]),
        Route("/api/pose/seated", go_seated, methods=["POST"]),
        Route("/api/safety", update_safety, methods=["POST"]),
        Route("/api/estop", estop, methods=["POST"]),
        Route("/api/estop/clear", estop_clear, methods=["POST"]),
        Route("/api/motions", list_motions, methods=["GET"]),
        Route("/api/motions", save_motion, methods=["POST"]),
        Route("/api/motions/{motion_id}", delete_motion, methods=["DELETE"]),
        Route("/api/motions/{motion_id}/play", play_motion, methods=["POST"]),
        Route("/api/tasks", list_tasks, methods=["GET"]),
        Route("/api/tasks", save_task, methods=["POST"]),
        Route("/api/tasks/{task_id}", delete_task, methods=["DELETE"]),
        Route("/api/tasks/{task_id}/run", run_task, methods=["POST"]),
        Route("/api/ai/config", ai_config, methods=["POST"]),
        Route("/api/ai/chat", ai_chat, methods=["POST"]),
        Route("/api/ai/voice", ai_voice, methods=["POST"]),
        Route("/api/ai/reset", ai_reset, methods=["POST"]),
        Route("/api/wake/config", wake_config, methods=["POST"]),
        Route("/api/wake/sleep", wake_sleep, methods=["POST"]),
        Route("/api/tts/config", tts_config, methods=["POST"]),
        Route("/api/tts/speak", tts_speak, methods=["POST"]),
        Route("/api/audio/{filename}", serve_audio, methods=["GET"]),
        Route("/api/camera/stream", camera_stream, methods=["GET"]),
        Route("/api/camera/frame.jpg", camera_frame, methods=["GET"]),
        Route("/api/camera/config", camera_config, methods=["POST"]),
        Route("/api/camera/snapshot", camera_snapshot, methods=["POST"]),
        Route("/api/camera/simulate-motion", camera_simulate_motion, methods=["POST"]),
        Route("/api/camera/analyze", camera_analyze, methods=["POST"]),
        Route("/api/camera/events", camera_events, methods=["GET"]),
        Route("/api/camera/snapshots/{filename}", camera_snapshot_file, methods=["GET"]),
        Route("/api/camera/patrol/start", camera_patrol_start, methods=["POST"]),
        Route("/api/camera/patrol/stop", camera_patrol_stop, methods=["POST"]),
        WebSocketRoute("/ws", ws_endpoint),
        WebSocketRoute("/ws/chest", ws_chest_endpoint),
        Mount("/static", app=StaticFiles(directory=str(static_dir)), name="static"),
    ]

    app = Starlette(
        debug=False,
        routes=routes,
        middleware=[Middleware(AuthMiddleware)],
    )
    app.state.ctx = ctx
    return app

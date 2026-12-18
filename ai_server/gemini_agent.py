from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

import requests

from ai_server.cantonese_tts import CantoneseTTS
from robot.models import Keyframe, MotionAction, TaskDefinition, TaskStep
from robot.motion_player import MotionPlayer
from robot.task_runner import TaskRunner


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

_WEEKDAYS_YUE = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
_TIME_TRIGGERS_YUE = ("幾點", "幾時", "時間", "幾號", "星期幾", "禮拜幾", "今日幾月", "what time")


def format_cantonese_time(now: Optional[datetime] = None) -> Dict[str, Any]:
    dt = now or datetime.now()
    h, m = dt.hour, dt.minute
    if 0 <= h < 6:
        period = "凌晨"
    elif 6 <= h < 12:
        period = "朝早"
    elif 12 <= h < 14:
        period = "中午"
    elif 14 <= h < 18:
        period = "下晝"
    else:
        period = "夜晚"
    h12 = h % 12 or 12
    min_str = "正" if m == 0 else (f"零{m}分" if m < 10 else f"{m}分")
    weekday = _WEEKDAYS_YUE[dt.weekday()]
    spoken = f"而家係{period}{h12}點{min_str}，今日係{dt.year}年{dt.month}月{dt.day}號{weekday}！"
    return {
        "iso": dt.isoformat(timespec="seconds"),
        "time_24h": dt.strftime("%H:%M"),
        "weekday_yue": weekday,
        "spoken_yue": spoken,
    }


class GeminiCantoneseAgent:
    """
    Gemini API Cantonese AI Server for Kodansha ATOM (Astro Boy).
    Supports:
    - Natural Hong Kong Cantonese (廣東話) text & native audio input
    - Dynamic tool calling for playing learned motions and running tasks
    - Teaching new upper-body motions & Cantonese tasks conversationally
    """

    def __init__(
        self,
        motion_player: MotionPlayer,
        task_runner: TaskRunner,
        tts: CantoneseTTS,
        api_key: str = "",
        model: str = "gemini-3.5-flash-lite",
        http_post: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.motion_player = motion_player
        self.task_runner = task_runner
        self.tts = tts
        self.api_key = api_key.strip()
        self.model = model.strip() or "gemini-3.5-flash-lite"
        self._http_post = http_post or requests.post
        self._history: List[Dict[str, Any]] = []

    def configure(self, api_key: Optional[str] = None, model: Optional[str] = None) -> Dict[str, object]:
        if api_key is not None:
            self.api_key = api_key.strip()
        if model is not None and model.strip():
            self.model = model.strip()
        return self.status()

    def clear_history(self) -> None:
        self._history.clear()

    def status(self) -> Dict[str, object]:
        return {
            "provider": "gemini",
            "model": self.model,
            "configured": bool(self.api_key),
            "language": "yue-Hant-HK (Cantonese)",
            "history_turns": len(self._history),
        }

    def _build_system_instruction(self) -> str:
        motions = self.motion_player.list_motions()
        tasks = self.task_runner.list_tasks()
        motion_lines = "\n".join(
            f"- `{m.id}` ({m.name_yue or m.name}): {m.description}" for m in motions
        )
        task_lines = "\n".join(
            f"- `{t.id}` ({t.name_yue or t.name}, triggers: {', '.join(t.triggers_yue)}): {t.description}"
            for t in tasks
        )
        upper_specs = "\n".join(
            f"- `{j.name}` ({j.label_yue}): {j.min_deg}..{j.max_deg} deg (neutral {j.seated_deg})"
            for j in self.motion_player.catalog.joints
            if j.region == "upper"
        )
        return (
            "你係講談社嘅「小飛俠」(阿童木 / ATOM / Astro Boy) 機械人，而家裝咗全新嘅 Gemini AI 系統。\n"
            "喚醒詞與語言規則：\n"
            "- 用戶會用廣東話叫你做「小飛俠」（已取代舊日文喚醒詞）。當用戶叫「小飛俠」或者畀指令時，用親切有活力嘅香港廣東話口語（粵語）回應，簡短清晰（1-3句，方便機械人朗讀），唔好用普通話或生硬書面語。\n"
            "- 目前處於「上半身安全模式（坐定）」：只能控制頭部同雙手 8 個關節，雙腳已鎖定確保安全。\n\n"
            "你可以使用工具控制自己嘅身體動作同執行已學任務（包括傳統阿童木經典互動：報時 `get_current_time`、跳舞 `dance_show`、早操 `radio_taiso`、唱歌 `sing_song`、自我介紹 `self_intro`、打招呼、打氣、講笑話同猜謎）。"
            "問時間或日期時一定要先呼叫 `get_current_time` 攞準確時間；如果用戶想教你一個新動作或新任務，主動用 "
            "`teach_new_motion` 或 `teach_new_task` 幫佢建立並儲存！\n\n"
            f"可用上半身關節：\n{upper_specs}\n\n"
            f"已學動作 (motions)：\n{motion_lines or '(未有)'}\n\n"
            f"已學任務 (tasks)：\n{task_lines or '(未有)'}\n"
        )

    def _tool_declarations(self) -> List[Dict[str, Any]]:
        return [
            {
                "functionDeclarations": [
                    {
                        "name": "play_motion",
                        "description": "Play one of Astro Boy's saved upper-body motions by motion_id.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "motion_id": {
                                    "type": "STRING",
                                    "description": "ID of the saved motion (e.g. wave_hello, nod_yes, celebrate).",
                                },
                                "expression": {
                                    "type": "STRING",
                                    "description": "Optional chest expression: neutral, happy, excited, thinking, listening.",
                                },
                            },
                            "required": ["motion_id"],
                        },
                    },
                    {
                        "name": "run_task",
                        "description": "Run one of Astro Boy's saved multi-step tasks by task_id.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "task_id": {
                                    "type": "STRING",
                                    "description": "ID of the saved task (e.g. cantonese_greeting, break_reminder, cheer_up).",
                                }
                            },
                            "required": ["task_id"],
                        },
                    },
                    {
                        "name": "get_current_time",
                        "description": "Get the exact current local date, time, and Cantonese weekday. Always call this when asked what time or date it is.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {},
                        },
                    },
                    {
                        "name": "aim_head_camera",
                        "description": "Aim Astro Boy's head camera smoothly to inspect any corner of the room (yaw -60..+60 left/right, pitch -30..+35 down/up).",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "head_yaw": {"type": "NUMBER", "description": "Horizontal angle in degrees (-60 far left to +60 far right)"},
                                "head_pitch": {"type": "NUMBER", "description": "Vertical angle in degrees (-30 look down to +35 look up)"},
                            },
                            "required": ["head_yaw", "head_pitch"],
                        },
                    },
                    {
                        "name": "teach_new_motion",
                        "description": "Create and save a brand new upper-body motion for Astro Boy using the 8 upper-body joints.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "id": {"type": "STRING", "description": "Lowercase slug ID like salute or bow_head"},
                                "name": {"type": "STRING", "description": "Short English name"},
                                "name_yue": {"type": "STRING", "description": "Short Cantonese name"},
                                "description": {"type": "STRING", "description": "What this action looks like"},
                                "keyframes": {
                                    "type": "ARRAY",
                                    "description": "Ordered keyframes; end by returning smoothly to neutral.",
                                    "items": {
                                        "type": "OBJECT",
                                        "properties": {
                                            "duration_ms": {"type": "INTEGER"},
                                            "joints": {
                                                "type": "OBJECT",
                                                "description": "Map of upper-body joint name to angle in degrees.",
                                            },
                                            "note": {"type": "STRING"},
                                        },
                                        "required": ["duration_ms", "joints"],
                                    },
                                },
                            },
                            "required": ["id", "name", "name_yue", "keyframes"],
                        },
                    },
                    {
                        "name": "teach_new_task",
                        "description": "Create and save a new multi-step Cantonese task combining speech, motions, and chest expressions.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "id": {"type": "STRING", "description": "Lowercase slug ID"},
                                "name": {"type": "STRING", "description": "English name"},
                                "name_yue": {"type": "STRING", "description": "Cantonese name"},
                                "description": {"type": "STRING"},
                                "triggers_yue": {
                                    "type": "ARRAY",
                                    "items": {"type": "STRING"},
                                    "description": "Cantonese trigger phrases",
                                },
                                "steps": {
                                    "type": "ARRAY",
                                    "items": {
                                        "type": "OBJECT",
                                        "properties": {
                                            "type": {"type": "STRING", "description": "speak, motion, display, or wait"},
                                            "text": {"type": "STRING"},
                                            "motion_id": {"type": "STRING"},
                                            "expression": {"type": "STRING"},
                                            "duration_ms": {"type": "INTEGER"},
                                        },
                                        "required": ["type"],
                                    },
                                },
                            },
                            "required": ["id", "name", "name_yue", "steps"],
                        },
                    },
                ]
            }
        ]

    async def _execute_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "play_motion":
            motion_id = str(args.get("motion_id", "")).strip()
            expr = args.get("expression")
            if expr:
                await self.motion_player.set_expression(str(expr))
            res = await self.motion_player.play_motion_by_id(motion_id)
            return {"ok": True, "action": "play_motion", "result": res}

        if name == "run_task":
            task_id = str(args.get("task_id", "")).strip()
            res = await self.task_runner.run_task_by_id(task_id)
            return {"ok": True, "action": "run_task", "result": res}

        if name == "get_current_time":
            info = format_cantonese_time()
            if not self.motion_player.safety.estop_active and self.motion_player.get_motion("nod_yes"):
                try:
                    await self.motion_player.play_motion_by_id("nod_yes")
                except Exception:
                    pass
            return {"ok": True, "action": "get_current_time", **info}

        if name == "aim_head_camera":
            yaw = float(args.get("head_yaw", 0.0))
            pitch = float(args.get("head_pitch", 0.0))
            res = await self.motion_player.interpolate_to(
                {"head_yaw": yaw, "head_pitch": pitch},
                duration_ms=700,
                easing="ease_in_out",
            )
            return {"ok": True, "action": "aim_head_camera", "result": res}

        if name == "teach_new_motion":
            raw_kfs = args.get("keyframes") or []
            keyframes = [
                Keyframe(
                    duration_ms=int(kf.get("duration_ms", 500)),
                    easing="ease_in_out",
                    joints={k: float(v) for k, v in (kf.get("joints") or {}).items()},
                    note=str(kf.get("note", "")),
                )
                for kf in raw_kfs
            ]
            motion = MotionAction(
                id=str(args["id"]),
                name=str(args.get("name", args["id"])),
                name_yue=str(args.get("name_yue", "")),
                description=str(args.get("description", "")),
                upper_body_only=True,
                keyframes=keyframes,
            )
            saved = self.motion_player.save_motion(motion)
            play_res = await self.motion_player.play_motion(saved)
            return {"ok": True, "action": "teach_new_motion", "motion_id": saved.id, "play": play_res}

        if name == "teach_new_task":
            raw_steps = args.get("steps") or []
            steps = [TaskStep(**s) for s in raw_steps]
            task = TaskDefinition(
                id=str(args["id"]),
                name=str(args.get("name", args["id"])),
                name_yue=str(args.get("name_yue", "")),
                description=str(args.get("description", "")),
                triggers_yue=[str(x) for x in (args.get("triggers_yue") or [])],
                steps=steps,
            )
            saved = self.task_runner.save_task(task)
            return {"ok": True, "action": "teach_new_task", "task_id": saved.id}

        return {"ok": False, "error": f"Unknown tool: {name}"}

    def _call_gemini_sync(self, contents: List[Dict[str, Any]]) -> Dict[str, Any]:
        url = f"{GEMINI_API_BASE}/{self.model}:generateContent?key={self.api_key}"
        payload = {
            "systemInstruction": {
                "parts": [{"text": self._build_system_instruction()}]
            },
            "contents": contents,
            "tools": self._tool_declarations(),
            "generationConfig": {
                "temperature": 0.6,
            },
        }
        resp = self._http_post(url, json=payload, timeout=30)
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")
        return resp.json()

    async def _offline_cantonese_fallback(self, user_text: str) -> Dict[str, Any]:
        """Lets the user test classic Cantonese commands (time, dance, tasks) even without GEMINI_API_KEY."""
        lower = user_text.strip().lower()
        if any(k in lower for k in _TIME_TRIGGERS_YUE):
            info = format_cantonese_time()
            reply = info["spoken_yue"]
            tts_meta = await self.tts.synthesize(reply)
            await self.motion_player.set_expression("happy", caption=reply)
            await self.motion_player.broadcast("speak", {"text": reply, "lang": "zh-HK", "audio": tts_meta})
            if not self.motion_player.safety.estop_active and self.motion_player.get_motion("nod_yes"):
                try:
                    await self.motion_player.play_motion_by_id("nod_yes")
                except Exception:
                    pass
            return {
                "reply_yue": reply,
                "mode": "offline_time",
                "tool_events": [{"tool": "get_current_time", "time": info["time_24h"]}],
                "tts": tts_meta,
            }

        for task in self.task_runner.list_tasks():
            for trigger in task.triggers_yue:
                if trigger and trigger.lower() in lower:
                    res = await self.task_runner.run_task(task)
                    reply = (
                        res["spoken_lines"][0]
                        if res.get("spoken_lines")
                        else f"收到！已執行任務「{task.name_yue or task.name}」！"
                    )
                    tts_meta = await self.tts.synthesize(reply)
                    return {
                        "reply_yue": reply,
                        "mode": "offline_trigger_match",
                        "tool_events": [{"tool": "run_task", "task_id": task.id}],
                        "tts": tts_meta,
                    }

        for motion in self.motion_player.list_motions():
            if motion.id in lower or (motion.name_yue and motion.name_yue in user_text):
                await self.motion_player.play_motion(motion)
                reply = f"好呀！做咗「{motion.name_yue or motion.name}」畀你睇！"
                tts_meta = await self.tts.synthesize(reply)
                return {
                    "reply_yue": reply,
                    "mode": "offline_motion_match",
                    "tool_events": [{"tool": "play_motion", "motion_id": motion.id}],
                    "tts": tts_meta,
                }

        reply = (
            "未設定 GEMINI_API_KEY 喎！你可以喺右上角填入 Gemini API Key，或者直接講已學觸發詞"
            "（例如「打招呼」、「休息」、「加油」）試玩住先！"
        )
        tts_meta = await self.tts.synthesize(reply)
        return {
            "reply_yue": reply,
            "mode": "api_key_missing",
            "tool_events": [],
            "tts": tts_meta,
        }

    async def handle_turn(
        self,
        text: Optional[str] = None,
        audio_bytes: Optional[bytes] = None,
        audio_mime: str = "audio/webm",
    ) -> Dict[str, Any]:
        if not self.api_key:
            return await self._offline_cantonese_fallback(text or "")

        user_parts: List[Dict[str, Any]] = []
        if audio_bytes:
            user_parts.append(
                {
                    "inlineData": {
                        "mimeType": audio_mime,
                        "data": base64.b64encode(audio_bytes).decode("ascii"),
                    }
                }
            )
            user_parts.append(
                {
                    "text": (
                        text.strip()
                        if text and text.strip()
                        else "請聽上面段廣東話語音。用戶會用「小飛俠」喚醒你並下達指令。請用自然香港廣東話簡短回應，並按需要呼叫合適動作或任務工具。"
                    )
                }
            )
        else:
            user_parts.append({"text": (text or "").strip() or "哈囉"})

        await self.motion_player.set_expression("thinking")
        await self.motion_player.broadcast(
            "terminal_log",
            {
                "role": "user",
                "prefix": "YOU >",
                "text": text.strip() if text and text.strip() else "🎙️ [廣東話語音]",
            },
        )
        turn_contents = list(self._history[-10:]) + [{"role": "user", "parts": user_parts}]
        tool_events: List[Dict[str, Any]] = []
        reply_text = ""

        # Allow up to 3 tool-call rounds
        for _ in range(3):
            data = await asyncio.to_thread(self._call_gemini_sync, turn_contents)
            candidates = data.get("candidates") or []
            if not candidates:
                break
            model_content = candidates[0].get("content") or {"role": "model", "parts": []}
            parts = model_content.get("parts") or []
            turn_contents.append(model_content)

            fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
            text_parts = [p["text"] for p in parts if "text" in p]
            if text_parts:
                reply_text = "\n".join(text_parts).strip()

            if not fn_calls:
                break

            fn_response_parts: List[Dict[str, Any]] = []
            for call in fn_calls:
                fn_name = call["name"]
                fn_args = call.get("args") or {}
                try:
                    result = await self._execute_tool(fn_name, fn_args)
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
                tool_events.append({"tool": fn_name, "args": fn_args, "result": result})
                await self.motion_player.broadcast(
                    "terminal_log",
                    {"role": "exec", "prefix": "[TOOL]", "text": f"{fn_name}({json.dumps(fn_args, ensure_ascii=False)[:80]})"},
                )
                fn_response_parts.append(
                    {
                        "functionResponse": {
                            "name": fn_name,
                            "response": result,
                        }
                    }
                )
            turn_contents.append({"role": "user", "parts": fn_response_parts})

        # Save lightweight text history (avoid keeping raw audio blobs in memory)
        user_summary = text.strip() if text and text.strip() else "[廣東話語音訊息]"
        self._history.append({"role": "user", "parts": [{"text": user_summary}]})
        if reply_text:
            self._history.append({"role": "model", "parts": [{"text": reply_text}]})
        self._history = self._history[-16:]

        final_reply = reply_text or "收到！已經幫你做好啦！"
        tts_meta = await self.tts.synthesize(final_reply)
        await self.motion_player.set_expression("happy", caption=final_reply)
        await self.motion_player.broadcast(
            "speak",
            {"text": final_reply, "lang": "zh-HK", "audio": tts_meta},
        )
        return {
            "reply_yue": final_reply,
            "mode": "gemini",
            "model": self.model,
            "tool_events": tool_events,
            "tts": tts_meta,
        }

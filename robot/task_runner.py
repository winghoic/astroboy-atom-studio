from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional

from robot.models import TaskDefinition, validate_safe_id
from robot.motion_player import MotionPlayer
from robot.safety import SafetyError


SpeakHook = Callable[[str], Awaitable[Optional[Dict[str, object]]]]


class TaskRunner:
    """Stores and runs multi-step ATOM tasks (Cantonese speech + motions + chest display)."""

    def __init__(
        self,
        motion_player: MotionPlayer,
        tasks_dir: Path,
        speak_hook: Optional[SpeakHook] = None,
    ) -> None:
        self.motion_player = motion_player
        self.tasks_dir = tasks_dir
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        self.speak_hook = speak_hook
        self._active_task_id: Optional[str] = None

    def list_tasks(self) -> List[TaskDefinition]:
        items: List[TaskDefinition] = []
        for path in sorted(self.tasks_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append(TaskDefinition(**data))
            except Exception:
                continue
        return items

    def get_task(self, task_id: str) -> Optional[TaskDefinition]:
        safe_id = validate_safe_id(task_id)
        path = self.tasks_dir / f"{safe_id}.json"
        if not path.exists():
            return None
        return TaskDefinition(**json.loads(path.read_text(encoding="utf-8")))

    def save_task(self, task: TaskDefinition) -> TaskDefinition:
        path = self.tasks_dir / f"{task.id}.json"
        path.write_text(
            json.dumps(task.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return task

    def delete_task(self, task_id: str) -> bool:
        safe_id = validate_safe_id(task_id)
        path = self.tasks_dir / f"{safe_id}.json"
        if path.exists():
            path.unlink()
            return True
        return False

    async def run_task(self, task: TaskDefinition) -> Dict[str, object]:
        if self.motion_player.safety.estop_active:
            raise SafetyError("Emergency Stop is active. Reset E-Stop before running tasks.")

        self._active_task_id = task.id
        spoken_lines: List[str] = []
        executed_steps: List[Dict[str, object]] = []
        await self.motion_player.broadcast("task_start", {"task_id": task.id, "task_name": task.name})

        try:
            for idx, step in enumerate(task.steps):
                if self.motion_player.safety.estop_active:
                    raise SafetyError("Task interrupted by Emergency Stop.")

                if step.type == "display":
                    expr = step.expression or "neutral"
                    await self.motion_player.set_expression(expr)
                    executed_steps.append({"index": idx, "type": "display", "expression": expr})

                elif step.type == "speak":
                    text = (step.text or "").strip()
                    if text:
                        spoken_lines.append(text)
                        audio_meta = None
                        if self.speak_hook is not None:
                            audio_meta = await self.speak_hook(text)
                        await self.motion_player.set_expression(
                            self.motion_player._expression, caption=text
                        )
                        await self.motion_player.broadcast(
                            "speak",
                            {"text": text, "lang": "zh-HK", "audio": audio_meta},
                        )
                        executed_steps.append({"index": idx, "type": "speak", "text": text})

                elif step.type == "motion":
                    if not step.motion_id:
                        continue
                    res = await self.motion_player.play_motion_by_id(step.motion_id)
                    executed_steps.append(
                        {"index": idx, "type": "motion", "motion_id": step.motion_id, "warnings": res.get("warnings", [])}
                    )

                elif step.type == "wait":
                    ms = step.duration_ms or 500
                    await asyncio.sleep(ms / 1000.0)
                    executed_steps.append({"index": idx, "type": "wait", "duration_ms": ms})
        finally:
            self._active_task_id = None
            await self.motion_player.broadcast("task_end", {"task_id": task.id})

        return {
            "task_id": task.id,
            "name": task.name,
            "spoken_lines": spoken_lines,
            "steps_executed": executed_steps,
        }

    async def run_task_by_id(self, task_id: str) -> Dict[str, object]:
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")
        return await self.run_task(task)

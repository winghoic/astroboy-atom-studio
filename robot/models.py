from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def validate_safe_id(value: str) -> str:
    cleaned = value.strip().lower()
    if not SAFE_ID_RE.match(cleaned):
        raise ValueError(
            "ID must be lowercase letters, numbers, hyphens, or underscores (1-64 chars)."
        )
    return cleaned


class JointSpec(BaseModel):
    name: str
    label: str
    label_yue: str
    group: Literal["head", "right_arm", "left_arm", "right_leg", "left_leg"]
    region: Literal["upper", "lower"]
    servo_id: int
    min_deg: float
    max_deg: float
    neutral_deg: float
    seated_deg: float
    max_deg_per_sec: float = 120.0
    zero_offset: float = 0.0


class Keyframe(BaseModel):
    duration_ms: int = Field(default=600, ge=50, le=15000)
    easing: Literal["linear", "ease_in_out"] = "ease_in_out"
    joints: Dict[str, float] = Field(default_factory=dict)
    note: str = ""


class MotionAction(BaseModel):
    id: str
    name: str
    name_yue: str = ""
    description: str = ""
    upper_body_only: bool = True
    keyframes: List[Keyframe] = Field(min_length=1)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return validate_safe_id(v)


class TaskStep(BaseModel):
    type: Literal["speak", "motion", "display", "wait"]
    text: Optional[str] = None
    motion_id: Optional[str] = None
    expression: Optional[Literal["neutral", "happy", "excited", "thinking", "listening", "wave", "sleepy"]] = None
    duration_ms: Optional[int] = Field(default=None, ge=0, le=30000)


class TaskDefinition(BaseModel):
    id: str
    name: str
    name_yue: str = ""
    description: str = ""
    triggers_yue: List[str] = Field(default_factory=list)
    steps: List[TaskStep] = Field(min_length=1)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return validate_safe_id(v)

from __future__ import annotations

import re
import time
from typing import Dict, List, Tuple


DEFAULT_WAKE_WORD = "小飛俠"
DEFAULT_WAKE_ALIASES = [
    "小飛俠",
    "小飛侠",
    "少飛俠",
    "小飛盒",
    "小飛哈",
    "小飞侠",
    "阿童木",
]
SLEEP_PHRASES = ["返去休息", "去休息", "待機", "收隊", "瞓覺", "晚安", "sleep"]

_PUNCT_STRIP_RE = re.compile(r"^[\s,，。！？!?:：、~～呀啊喂啦嘛]+")


class WakeWordDetector:
    """
    Cantonese wake-word controller replacing ATOM's legacy Japanese wake word.
    Default wake word: 「小飛俠」 (with common Cantonese STT homophone aliases).

    Supports:
    - One-shot:  "小飛俠，揮下手打招呼" -> wakes up & returns command "揮下手打招呼"
    - Two-step:  "小飛俠" -> enters awake window (default 20s) so the next sentence runs directly
    - Background chatter while asleep -> ignored (never sends accidental commands to Gemini)
    """

    def __init__(
        self,
        wake_word: str = DEFAULT_WAKE_WORD,
        aliases: List[str] | None = None,
        awake_window_sec: float = 20.0,
        require_wake_word: bool = True,
    ) -> None:
        self.wake_word = wake_word.strip() or DEFAULT_WAKE_WORD
        base_aliases = list(aliases) if aliases is not None else list(DEFAULT_WAKE_ALIASES)
        if self.wake_word not in base_aliases:
            base_aliases.insert(0, self.wake_word)
        self.aliases: List[str] = base_aliases
        self.awake_window_sec = max(5.0, float(awake_window_sec))
        self.require_wake_word = bool(require_wake_word)
        self._awake_until: float = 0.0

    @property
    def is_awake(self) -> bool:
        return time.time() < self._awake_until

    def wake(self, duration_sec: float | None = None) -> None:
        dur = self.awake_window_sec if duration_sec is None else max(3.0, float(duration_sec))
        self._awake_until = time.time() + dur

    def sleep(self) -> None:
        self._awake_until = 0.0

    def configure(
        self,
        wake_word: str | None = None,
        require_wake_word: bool | None = None,
        awake_window_sec: float | None = None,
    ) -> Dict[str, object]:
        if wake_word is not None and wake_word.strip():
            self.wake_word = wake_word.strip()
            if self.wake_word not in self.aliases:
                self.aliases.insert(0, self.wake_word)
        if require_wake_word is not None:
            self.require_wake_word = bool(require_wake_word)
        if awake_window_sec is not None:
            self.awake_window_sec = max(5.0, float(awake_window_sec))
        return self.status()

    def status(self) -> Dict[str, object]:
        remaining = max(0.0, round(self._awake_until - time.time(), 1))
        return {
            "wake_word": self.wake_word,
            "aliases": self.aliases,
            "require_wake_word": self.require_wake_word,
            "awake_window_sec": self.awake_window_sec,
            "is_awake": remaining > 0,
            "awake_remaining_sec": remaining,
        }

    def match_wake_word(self, text: str) -> Tuple[bool, str, str]:
        """Checks if `text` contains 「小飛俠」 (or alias) and strips it to extract the command."""
        raw = (text or "").strip()
        if not raw:
            return False, "", ""

        lower = raw.lower()
        # Longest alias first so "小飛俠" matches cleanly
        for alias in sorted(self.aliases, key=len, reverse=True):
            idx = lower.find(alias.lower())
            if idx != -1:
                after = raw[idx + len(alias) :]
                before = raw[:idx].strip()
                cmd = _PUNCT_STRIP_RE.sub("", after).strip()
                if not cmd and before and len(before) > 1:
                    # Handle trailing wake word like "揮下手呀小飛俠"
                    cmd = re.sub(r"[\s,，。！？!?:：、呀啊喂]+$", "", before).strip()
                return True, alias, cmd
        return False, "", raw

    def process_utterance(self, text: str, enforce_wake: bool = True) -> Dict[str, object]:
        """
        Evaluates a spoken Cantonese utterance against the wake-word state machine.
        Returns one of:
          - action="ignored"   (asleep & wake word not heard)
          - action="woke_only" (heard "小飛俠" alone -> reply "喺度！請講指令！" & stay awake)
          - action="sleep"     (heard sleep command -> return to clock standby)
          - action="command"   (wake word heard + command, OR already inside awake window)
        """
        raw = (text or "").strip()
        if not raw:
            return {"action": "ignored", "command": "", "matched": ""}

        matched, alias, cmd = self.match_wake_word(raw)

        if matched:
            if any(sp in cmd.lower() for sp in SLEEP_PHRASES):
                self.sleep()
                return {"action": "sleep", "command": cmd, "matched": alias}
            self.wake()
            if not cmd:
                return {"action": "woke_only", "command": "", "matched": alias}
            return {"action": "command", "command": cmd, "matched": alias}

        # No wake word in this utterance
        if self.is_awake:
            if any(sp in raw.lower() for sp in SLEEP_PHRASES):
                self.sleep()
                return {"action": "sleep", "command": raw, "matched": ""}
            self.wake()  # extend conversation window
            return {"action": "command", "command": raw, "matched": ""}

        if not enforce_wake or not self.require_wake_word:
            return {"action": "command", "command": raw, "matched": ""}

        return {"action": "ignored", "command": "", "matched": ""}

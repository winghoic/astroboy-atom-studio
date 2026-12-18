from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict


VOICE_PRESETS: Dict[str, Dict[str, str]] = {
    "boy_robot": {
        "label": "Astro Boy Little Boy Robot",
        "voice": "zh-HK-HiuGaaiNeural",
        "pitch": "+22Hz",
        "rate": "+6%",
        "dsp": "boy_robot",
    },
    "boy_male_robot": {
        "label": "Boyish Male Robot",
        "voice": "zh-HK-WanLungNeural",
        "pitch": "+48Hz",
        "rate": "+8%",
        "dsp": "boy_male_robot",
    },
    "boy_natural": {
        "label": "Little Boy Natural Cantonese",
        "voice": "zh-HK-HiuGaaiNeural",
        "pitch": "+22Hz",
        "rate": "+6%",
        "dsp": "natural",
    },
    "heavy_robot": {
        "label": "Heavy Sci-Fi Bot",
        "voice": "zh-HK-WanLungNeural",
        "pitch": "-6Hz",
        "rate": "+0%",
        "dsp": "heavy_robot",
    },
}


class CantoneseTTS:
    """
    Authentic Hong Kong Cantonese (zh-HK) neural TTS using Microsoft Edge Neural voices
    with little-boy Astro Boy voice presets + Web Audio robot DSP metadata.
    """

    def __init__(
        self,
        cache_dir: Path,
        voice: str = "zh-HK-HiuGaaiNeural",
        pitch: str = "+22Hz",
        rate: str = "+6%",
        preset: str = "boy_robot",
        enable_http_tts: bool = True,
    ) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.preset = preset if preset in VOICE_PRESETS else "boy_robot"
        p = VOICE_PRESETS[self.preset]
        self.voice = voice or p["voice"]
        self.pitch = pitch or p["pitch"]
        self.rate = rate or p["rate"]
        self.dsp = p["dsp"]
        self.enable_http_tts = enable_http_tts
        self._has_edge_tts = self._detect_edge_tts()

    @staticmethod
    def _detect_edge_tts() -> bool:
        try:
            import edge_tts  # type: ignore  # noqa: F401
            return True
        except ImportError:
            return False

    def set_preset(self, preset: str) -> Dict[str, str]:
        if preset not in VOICE_PRESETS:
            raise ValueError(f"Unknown voice preset '{preset}'.")
        self.preset = preset
        p = VOICE_PRESETS[preset]
        self.voice = p["voice"]
        self.pitch = p["pitch"]
        self.rate = p["rate"]
        self.dsp = p["dsp"]
        return self.status()

    def status(self) -> Dict[str, str]:
        return {
            "preset": self.preset,
            "voice": self.voice,
            "pitch": self.pitch,
            "rate": self.rate,
            "dsp": self.dsp,
        }

    async def synthesize(self, text: str) -> Dict[str, object]:
        clean = text.strip()
        if not clean:
            return {"mode": "none", "lang": "zh-HK", "dsp": self.dsp}

        if self.enable_http_tts and self._has_edge_tts:
            digest = hashlib.sha256(
                f"edge|{self.voice}|{self.pitch}|{self.rate}|{clean}".encode("utf-8")
            ).hexdigest()[:16]
            out_file = self.cache_dir / f"yue_{digest}.mp3"
            if not out_file.exists():
                try:
                    import edge_tts  # type: ignore

                    comm = edge_tts.Communicate(
                        clean, voice=self.voice, pitch=self.pitch, rate=self.rate
                    )
                    await comm.save(str(out_file))
                except Exception:
                    out_file.unlink(missing_ok=True)
            if out_file.exists() and out_file.stat().st_size > 0:
                return {
                    "mode": "audio_url",
                    "lang": "zh-HK",
                    "url": f"/api/audio/{out_file.name}",
                    "voice": self.voice,
                    "preset": self.preset,
                    "dsp": self.dsp,
                }

        return {
            "mode": "browser_speech_synthesis",
            "lang": "zh-HK",
            "text": clean,
            "preset": self.preset,
            "dsp": self.dsp,
        }

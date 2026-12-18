from __future__ import annotations

from pathlib import Path

import uvicorn

from ai_server.config import Settings
from studio.app import create_app


def main() -> None:
    root = Path(__file__).resolve().parent
    settings = Settings.load(root)
    app = create_app(project_root=root, settings=settings)
    print(f"\n🤖 ATOM Task Studio & Gemini Cantonese AI Server")
    print(f"   URL:      http://{settings.studio_host}:{settings.studio_port}")
    print(f"   Driver:   {settings.driver} (Upper-Body-Only: {settings.upper_body_only})")
    print(f"   Gemini:   {settings.gemini_model} ({'configured' if settings.gemini_api_key else 'set API key in UI or .env'})\n")
    uvicorn.run(app, host=settings.studio_host, port=settings.studio_port, log_level="info")


if __name__ == "__main__":
    main()

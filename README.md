# Kodansha ATOM (Astro Boy) — Standalone Cantonese AI & Task Studio

> **Modern open-source brain, web control studio, hands-free Hong Kong Cantonese AI agent, home surveillance system, and full original-feature restoration for Kodansha's *Communication Robot ATOM (Astro Boy)*.**

Runs **100% standalone inside ATOM's Raspberry Pi 3** (Python 3.5.2, zero third-party pip dependencies required) — plus an offline PC simulator mode for safe testing on Windows/Mac/Linux.

📖 **Illustrated Kodansha-Style PDF User Manual (English + 香港廣東話):** Download **[ATOM_User_Manual.pdf](./ATOM_User_Manual.pdf)** (or read Markdown version in **[USER_MANUAL.md](./USER_MANUAL.md)**)

---

## Key Features

- **Hands-Free Hong Kong Cantonese Voice (`「小飛俠」`):** Always-on USB microphone wake-word listener with echo suppression, Little-Boy Astro Robot Cantonese TTS (`edge_tts_py35` + `sox` DSP), and zero-latency local Cantonese commands.
- **Multi-LLM AI Agent (Hong Kong Ready):** Supports **OpenRouter** (Muse Ember 1.1 / free models), **DeepSeek**, **xAI Grok**, and **Google Gemini** with automatic tool-calling to move servos, run tasks, inspect camera vision, or teach new actions on command.
- **Upper-Body-Only Seated Safe Lock (ON by Default):** Controls head (`IDs 2–3`) and arms (`IDs 4–9`) smoothly while keeping all 10 leg servos (`IDs 10–19`) safely locked in seated posture, plus instant software/hardware `E-STOP`.
- **Interactive 320×240 Chest Touchscreen UI (`/chest`):** Smart Clock, 3×2 chunky Touch Menu, Live Cantonese Terminal, and Battery/Thermal Health Monitor — with automatic ST7789V full-color LCD fix (`pi_agent/fix_lcd_idmoff.py`).
- **Physical RGB Eye Light Control:** Full RGB color picker, 10 presets, Solid / Blink / Rainbow modes (`STM32Tool -56`), synchronized with motions, tasks, and horoscopes.
- **AI Vision & Home Surveillance (Telegram + Email Alerts):** Forehead camera live MJPEG stream, 9-direction head pan-tilt & auto-patrol, *"What do you see?"* Cantonese AI Vision, and continuous pixel-diff motion detection with Telegram/SMTP photo alerts.
- **Original Kodansha Media & 9-Point Self-Diagnosis:** Restores all 8 original factory dances (`.act` choreography + audio), 1980s *Astro Boy* anime videos on the chest LCD, 12 original songs, and the official 9-point Self-Diagnosis (`自己診断`).
- **Full `atom_kurashi.pdf` Original Skills Restoration (`pi_agent/atom_skills.py`):**
  - Live **Hong Kong Observatory** weather & **RTHK** RSS news reader
  - **Atom Pose**, Daily Horoscope (sets Eye LED to lucky color!), Countdown Photo, Age Guessing Game
  - Interactive Cantonese Games: **Riddles**, **Word Chain** (with high score), **Physical Arm Flag-Raising Game** (Easy/Normal/Hard), **Geography / Sports / Astro Boy Quizzes**
  - Cantonese Storybooks & all **3 Classic Rakugo Tales** (*Jugemu*, *Toki-Soba*, *Kechi no Kanazuchi*)
  - **Friends Directory** (up to 12 friends, intimacy meter, forehead-camera avatars, voice/text messages, personalized Happy Birthday song)
  - **ATOM Profile & Rules:** Volume, Speech Speed, Silent Mode, Talkativeness, Active/Nap Hours, Head Touch (`POT`) sensor modes, 3 Custom Self-Introductions, Periodic Daily Habits, Personal Schedule + Google Calendar iCal (`.ics`), and IMAP/POP3 Email Inbox Reader.

---

## Project Structure

```text
astroboy/
├── USER_MANUAL.md                  # Complete English + Cantonese User Manual
├── pi_agent/
│   ├── standalone_studio.py        # Main zero-dependency server running on ATOM Pi 3 (Python 3.5.2)
│   ├── atom_skills.py              # Restored Kodansha ATOM skills, friends, games, HKO weather, RSS, scheduler
│   ├── edge_tts_py35.py            # Zero-dependency Edge Neural TTS (zh-HK) for Python 3.5.2
│   ├── fix_lcd_idmoff.py           # Permanent SPI0 ST7789V 16-bit full-color LCD fix (IDMOFF 0x38)
│   ├── atom_studio.init            # SysV init script (/etc/init.d/atom_studio)
│   └── atom_pi_bridge.py           # Optional remote Pi hardware bridge
├── studio/
│   ├── app.py                      # Offline PC simulator FastAPI server
│   └── static/                     # Web UI (index.html, app.js, styles.css) & ES5 Chest UI (chest.html)
├── robot/                          # Servo kinematic models, mock & hardware drivers
├── ai_server/                      # PC simulator AI, wake-word, and TTS modules
├── config/joints.json              # Verified 18-servo limits & seated neutral angles
├── data/motions/ & data/tasks/     # Default upper-body motions & Cantonese tasks
├── scripts/                        # One-time SD card backup, inspection & spare SD setup tools
└── tests/                          # Unit tests
```

---

## Quick Start

### 1. Run Offline Simulator on PC (Windows / Mac / Linux)
```powershell
Copy-Item .env.example .env
pip install -r requirements.txt
python run_studio.py
```
Open **http://127.0.0.1:8080** in your browser.

### 2. Run Directly Inside Kodansha ATOM (Raspberry Pi 3)
1. Back up your original microSD card and prepare a spare microSD card (see **[USER_MANUAL.md](./USER_MANUAL.md#7-sd-card-backup-spare-sd--deployment--記憶卡備份與免拆卡更新)**).
2. Deploy `pi_agent/`, `studio/static/`, `config/`, and `data/` to `/opt/atom_studio/` and install `pi_agent/atom_studio.init` as `/etc/init.d/atom_studio`.
3. Open **`http://<ATOM_IP>:8080`** from any browser on your LAN and set your Admin Password on first visit.

---

## Security & Privacy Notes
- Never commit `.env`, `.ssh/`, `backup/`, or personal snapshots/photos. All sensitive paths are excluded via `.gitignore`.
- All API keys (OpenRouter, DeepSeek, Grok, Gemini), Telegram Bot Tokens, Email passwords, and your hashed Studio Admin Password stay strictly local in `.env` on the robot.

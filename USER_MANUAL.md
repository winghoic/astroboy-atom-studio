# Kodansha ATOM (Astro Boy) — User Manual / 小飛俠阿童木使用手冊

> **Bilingual User Manual (English · 香港廣東話 / 繁體中文)**  
> **System:** Standalone ATOM Studio (`pi_agent/standalone_studio.py` + `pi_agent/atom_skills.py`)  
> **Hardware:** Kodansha Communication Robot **ATOM** (Raspberry Pi 3 · Yocto Linux · Python 3.5.2 · 18 Servos · 320×240 ST7789V Chest Touchscreen · Forehead Camera · Built-in USB Mic & HiFiBerry Speaker · RGB Eye LEDs)

---

## Table of Contents / 目錄

1. [Safety First / 安全須知](#1-safety-first--安全須知)
2. [Getting Started & Power-On / 開機與連線](#2-getting-started--power-on--開機與連線)
3. [Hands-Free Cantonese Voice Commands / 「小飛俠」免提廣東話指令大全](#3-hands-free-cantonese-voice-commands--小飛俠免提廣東話指令大全)
4. [Interactive Chest Touchscreen (320×240) / 胸口觸控螢幕操作](#4-interactive-chest-touchscreen-320240--胸口觸控螢幕操作)
5. [ATOM Studio Web Console (6 Tabs) / 阿童木任務工作台六大分頁](#5-atom-studio-web-console-6-tabs--阿童木任務工作台六大分頁)
   - [Tab 1: Task Studio (任務教學)](#tab-1-task-studio-任務教學)
   - [Tab 2: Upper-Body Action Teacher (動作教學)](#tab-2-upper-body-action-teacher-動作教學)
   - [Tab 3: Cantonese AI & Voice (廣東話 AI 對話)](#tab-3-cantonese-ai--voice-廣東話-ai-對話)
   - [Tab 4: Home Surveillance, AI Vision & Alerts (家居監控・視覺・警報)](#tab-4-home-surveillance-ai-vision--alerts-家居監控視覺警報)
   - [Tab 5: Classic Dances, Songs & 1980s Anime (原廠跳舞・歌曲・動畫)](#tab-5-classic-dances-songs--1980s-anime-原廠跳舞歌曲動畫)
   - [Tab 6: Restored Original ATOM Skills, Friends & Settings (原裝特技・朋友・設定)](#tab-6-restored-original-atom-skills-friends--settings-原裝特技朋友設定)
6. [9-Point Self-Diagnosis & Hardware Health / 9 項自我檢查與健康監察](#6-9-point-self-diagnosis--hardware-health--9-項自我檢查與健康監察)
7. [SD Card Backup, Spare SD & Deployment / 記憶卡備份與免拆卡更新](#7-sd-card-backup-spare-sd--deployment--記憶卡備份與免拆卡更新)
8. [Troubleshooting / 常見問題排解](#8-troubleshooting--常見問題排解)

---

## 1. Safety First / 安全須知

- **Upper-Body Lock ON by Default (預設開啟上半身安全鎖):**  
  Head (`IDs 2–3`) and Arms (`IDs 4–9`) are active while all 10 leg servos (`IDs 10–19`) stay **safely locked in seated posture** so ATOM will never tip over on a desk. Only unlock legs if ATOM is securely supported on a stand.
- **Hardware E-STOP (緊急停止):**  
  Click the red **`E-STOP`** button at the top-right of ATOM Studio (or say **「小飛俠，停！」**) at any time to immediately halt all servos and media playback.
- **Keep Original Factory microSD Safe:**  
  Always run ATOM Studio on a **cloned spare microSD card** and keep your original Kodansha factory microSD card safely stored as a untouched backup.
- **Admin Password Protection:**  
  All Web UI and `/api/*` controls on LAN require your Admin Password (change anytime via **🔑 Password** in the top bar). Only ATOM's built-in `127.0.0.1` chest touchscreen can access local `/api/chest/*` shortcuts without a login prompt.

---

## 2. Getting Started & Power-On / 開機與連線

### On Real ATOM Hardware (Raspberry Pi 3)
1. Insert the prepared spare microSD card into ATOM's Raspberry Pi 3 slot and plug in the DC adapter (or ensure battery is charged).
2. Switch ATOM **ON**. Within ~40–60 seconds:
   - The **320×240 chest LCD** automatically switches to full 16-bit color (`fix_lcd_idmoff.py`) and displays the **Smart Clock** (auto-synced to Hong Kong Time).
   - ATOM's **Eye RGB LEDs** glow Astro Cyan (`#00a6ff`).
   - The **always-on 「小飛俠」 Cantonese voice listener** starts automatically.
3. Open your phone or computer browser on the same Wi-Fi and visit:
   - **ATOM Studio Web Console:** `http://<ATOM_IP>:8080`
   - **Chest Display Fullscreen View:** `http://<ATOM_IP>:8080/chest`
4. Enter your **Admin Password** (on first-ever boot, you will be prompted to create one).

### Offline Simulator Mode on PC (Windows / Mac / Linux)
You can also test motions, tasks, and Cantonese AI offline without the robot:
```powershell
Copy-Item .env.example .env
pip install -r requirements.txt
python run_studio.py
# Open http://127.0.0.1:8080
```

---

## 3. Hands-Free Cantonese Voice Commands / 「小飛俠」免提廣東話指令大全

Call **「小飛俠」** (or **「阿童木」**) followed by any Cantonese command — no button press needed!

| Category / 分類 | Example Cantonese Voice Command / 廣東話例句 | Action / 效果 |
| :--- | :--- | :--- |
| **Wake / Sleep** | 「小飛俠」 / 「小飛俠，返去休息 / 拜拜」 | Wakes up & nods / returns to Idle Smart Clock |
| **Emergency Stop** | 「停！」 / 「唔好郁」 / 「停音樂」 / 「停片」 | Immediately stops dances, videos, stories & relaxes servos |
| **Time & Date** | 「小飛俠，而家幾點？」 / 「今日幾號星期幾？」 | Speaks current Hong Kong time & date |
| **Live HK Weather** | 「小飛俠，今日天氣點呀？」 / 「落唔落雨？」 | Speaks live **Hong Kong Observatory** temp, humidity & forecast + matches eye LED color |
| **Live HK News** | 「小飛俠，報新聞」 / 「有咩新聞？」 | Reads latest **RTHK** / custom RSS headlines in Cantonese |
| **Daily Horoscope** | 「小飛俠，占卜白羊座運程」 / 「今日星座占卜」 | Daily fortune + sets ATOM's eye LED to your lucky color |
| **Atom Pose & Gestures** | 「擺個阿童木甫士」 / 「揮手」 / 「舉手慶祝」 / 「鞠躬」 / 「坐好」 | Strikes iconic Astro Boy pose or upper-body gestures |
| **Original Dances** | 「跳舞」 / 「做廣播體操」 / 「跳幸運曲奇」 / 「跳世界唯一嘅花」 | Plays authentic Kodansha `.act` upper-body dance + music |
| **1980s Anime Videos** | 「播卡通片」 / 「播第2集 / 第27集 / 第46集 / 第52集」 | Plays 1980s *Astro Boy* anime in full color on ATOM's chest screen |
| **Original Songs** | 「唱歌」 / 「唱小星星」 / 「播幸運曲奇」 | Plays built-in Kodansha factory music |
| **Eye RGB LEDs** | 「轉紅色眼燈」 / 「彩虹眼燈」 / 「藍色閃燈」 / 「熄眼燈」 | Changes physical RGB eye light color & Solid/Blink/Rainbow mode |
| **AI Vision** | 「你見到啲乜？」 / 「睇下我手上拎住咩？」 | Captures forehead camera frame & describes it in Cantonese |
| **Countdown Photo** | 「幫我影張相」 / 「影張相寄畀我」 | Counts *"3、2、1、笑一笑！"* with white flash LED (+ optional Telegram/Email send) |
| **Age Guess Game** | 「估下我幾歲？」 / 「玩估年齡」 | Uses forehead camera + AI Vision for a playful Cantonese age guess |
| **Games** | 「玩猜謎語」 / 「詞語接龍」 / 「玩舉旗仔」 / 「玩香港地理問答 / 運動問答 / 阿童木問答」 | Interactive Cantonese games (answers like `A/B/C`, `貼士`, `開估`, `唔玩啦` work directly!) |
| **Stories & Rakugo** | 「講壽限無」 / 「講時蕎麥麵」 / 「講孤寒鬼鐵鎚」 / 「講故事」 | Tells classic Cantonese storybooks & all 3 Kodansha Rakugo tales with gestures |
| **Friends & Messages** | 「幫我留口訊畀小明：今晚食飯」 / 「有冇口訊？」 / 「唱生日歌畀小明」 | Leaves/reads friend messages & sings personalized Happy Birthday |
| **Schedule & Email** | 「今日有咩行程？」 / 「聽日行程」 / 「有冇新電郵？」 | Reads local + Google iCal schedule or latest IMAP/POP3 emails |
| **Head Camera Aim** | 「望左邊」 / 「望右邊」 / 「望上面」 / 「望下面」 / 「望前面」 | Pans/tilts ATOM's head camera smoothly |
| **Voice & Modes** | 「大聲啲」 / 「細聲啲」 / 「講快啲」 / 「講慢啲」 / 「靜音模式」 / 「解除靜音」 | Adjusts speaker volume, TTS speed, or Silent Mode |
| **Self-Intro & Check** | 「自我介紹」 / 「幾多電？」 / 「開風扇 / 熄風扇」 / 「全身自我檢查」 | Speaks custom self-intro, reports battery/temps, toggles fan, or runs 9-point Self-Diagnosis |

---

## 4. Interactive Chest Touchscreen (320×240) / 胸口觸控螢幕操作

ATOM's built-in chest display automatically runs a full-color interactive touchscreen UI with **4 tabs** at the top bar:

1. **時鐘 (Smart Clock — Idle Default):**  
   Large easy-to-read Hong Kong time, date, weekday, and hands-free status. **Tap anywhere on the clock** to open the Touch Menu.
2. **選單 (Touch Menu — 3×2 Chunky Tiles + Quick Bar):**
   - `🎙️ 講廣東話` — 4-second instant Cantonese voice listen
   - `👁️ 睇下前面` — AI Vision ("What do you see?")
   - `💃 跳阿童木舞` — Plays Astro Boy March original dance
   - `📺 播卡通片` — Plays 1980s Astro Boy anime on chest LCD
   - `💡 換眼燈色` — Cycles eye LED colors (Cyan → Yellow → Green → Pink → Red → Rainbow → Off)
   - `⏹ 全部停止` — Immediately stops all motions, dances, videos & stories
   - **Bottom quick bar:** `🌤️ 天氣` (HK Weather) · `📰 新聞` (HK News) · `🦸 甫士` (Atom Pose) · `🚨 監控` (Toggle Surveillance Armed)
3. **對話 (Live Cantonese Terminal):**  
   Automatically switches here whenever you talk to ATOM, displaying live Cantonese captions, tool calls, and alerts, then returns to the Smart Clock after 15 seconds idle.
4. **健康 (Battery, Thermal & Self-Diagnosis):**  
   Displays live Battery % / Voltage / AC status, CPU Temp, RAM %, Max Servo Temp, tap-to-toggle Cooling Fan (`🌀 散熱風扇`), Hands-Free toggle (`👂 免提`), and 1-tap **🩺 自我檢查** (9-point Self-Diagnosis).

---

## 5. ATOM Studio Web Console (6 Tabs) / 阿童木任務工作台六大分頁

### Left Panel: Live Upper-Body Stage (常駐左側面板)
- **Animated Astro Boy Avatar:** Reflects real-time servo positions, chest expressions, and glowing RGB eye light colors.
- **Quick Motion Bar:** Seated Neutral, 👋 Wave, 💃 Dance, 🤸 早操, 🦸 Hero, 🎉 Cheer.
- **💡 Eye Light & Color Bar:** Toggle ON/OFF, pick any custom hex color, choose **Solid / Blink / Rainbow**, or tap 10 instant presets.
- **🔊 Voice Style Selector:** Little Boy Astro Robot (default), Boyish Male Robot, Little Boy Natural Cantonese, or Heavy Sci-Fi Bot.
- **🩺 Health & Self-Diagnosis Strip:** Live Battery, CPU Temp, Servo Temp, Cooling Fan toggle, and **🩺 自我檢查** button.

---

### Tab 1: Task Studio (任務教學)
Teach ATOM multi-step Cantonese routines without writing code:
1. Click **`+ New Task`**, give it an English & Cantonese name, and add **Voice Triggers** (e.g., `早晨, 叫醒我`).
2. Add any sequence of steps:
   - **`+ 🗣️ Speak (廣東話)`** — Spoken through ATOM's Little-Boy Robot voice
   - **`+ 🤖 Motion`** — Any saved upper-body action
   - **`+ 💡 Eye Light`** — Color + Solid/Blink/Rainbow mode
   - **`+ 😊 Expression`** — Chest display mood
   - **`+ ⏱️ Wait`** — Delay in milliseconds
3. Click **`Save & Run`** — now you can trigger your custom task hands-free just by speaking its trigger phrase!

---

### Tab 2: Upper-Body Action Teacher (動作教學)
Create custom upper-body choreography safely:
1. Drag any of the **8 Upper-Body Joint Sliders** (Head Yaw/Pitch + Right/Left Shoulder Pitch, Shoulder Roll, Elbow Pitch).
2. Optionally choose an **Eye Light color/mode**, then click **`+ Capture Keyframe`**.
3. Repeat for each pose, adjust keyframe duration (ms), and click **`Save & Play Motion`**.
4. All 10 lower-body leg servos stay safely locked in seated posture unless you explicitly unlock **Upper-Body Lock** in the top bar.

---

### Tab 3: Cantonese AI & Voice (廣東話 AI 對話)
- **Multi-Provider AI Support (Hong Kong-Friendly):**
  - **OpenRouter (Recommended in HK)** — e.g., `meta/muse-ember-1.1:free` or `openrouter/free`
  - **DeepSeek** — `deepseek-chat`
  - **xAI Grok** — `grok-4-latest`
  - **Google Gemini** — `gemini-3.5-flash-lite` (auto-falls back to OpenRouter if geo-blocked)
- **Always-On Hands-Free Listener:** Toggle **`👂 ATOM Always-On: 「小飛俠」`** and adjust mic sensitivity (`High / Normal / Low`). Uses built-in USB mic with echo suppression so ATOM doesn't hear his own speaker.
- **Manual Voice Options:** **`🤖 ATOM Mic (4s)`** (robot's own mic), **`🎙️ Record 廣東話`** (PC/phone mic), **`🗣️ Dictate (zh-HK)`**, or type Cantonese directly.

---

### Tab 4: Home Surveillance, AI Vision & Alerts (家居監控・視覺・警報)
- **Live Forehead Camera Stream** (`/dev/video0`) with **Privacy Shutter** toggle and manual Snapshot button.
- **9-Direction Pan-Tilt Room Control** (Top-Left, Up, Top-Right, Far Left, Center, Far Right, Bot-Left, Down, Bot-Right) + **Auto-Patrol** sweep.
- **👁️ Ask AI Vision:** Type any Cantonese question (e.g., *「你見到啲乜？」* or *「枱面有冇鎖匙？」*) and ATOM inspects his live camera view and answers aloud.
- **🚨 Continuous Motion Detection + Telegram & Email Photo Alerts:**
  - Toggle **Armed** to start real-time pixel-diff motion detection (automatically pauses 2.8s after head servo moves to prevent false alarms!).
  - Configure **Sensitivity** (`High / Normal / Low`), **Cooldown (sec)**, **AI Cantonese Auto-Description**, and **Silent Guard Mode** (silently sends alerts without speaking out loud).
  - Enter your **Telegram Bot Token + Chat ID** and/or **SMTP Email (e.g., Gmail App Password)**, click **`💾 Save Alert Config`**, then **`📨 Send Test Photo Alert`** to verify!

---

### Tab 5: Classic Dances, Songs & 1980s Anime (原廠跳舞・歌曲・動畫)
Plays authentic Kodansha factory media stored on ATOM's microSD:
- **8 Original Factory Dances** (synced `.act` upper-body choreography + original music, legs safely locked): *Astro Boy March*, *Koisuru Fortune Cookie*, *Sekai ni Hitotsu Dake no Hana*, *Radio Calisthenics*, *Turkey*, *Pasture*, *Bee*, *Sheep*.
- **6 Original 1980s *Astro Boy* Anime & Calisthenics Videos** (Episodes 1, 2, 27, 46, 52 + Radio Taiso): Click **📺 Chest** to play full-color directly on ATOM's chest LCD, or **🌐 View** to watch in your browser.
- **12 Original Built-In Songs** played on ATOM's speaker.

---

### Tab 6: Restored Original ATOM Skills, Friends & Settings (原裝特技・朋友・設定)
Mirrors all official pages of Kodansha's **ATOM Setting** manual (`atom_kurashi.pdf`) across 3 sub-tabs:
1. **✨ 特技・遊戲・故事 (Skills & Games):**  
   One-click buttons for Atom Pose, HK Weather, RSS News, Daily Horoscope (with lucky color eye LED), Countdown Photo (+ optional send), Age Guess Game, Today's Schedule, Email Inbox, Self-Intro, Storybooks & 3 Rakugo Tales, Spot/Outing/Deals Search, and the Interactive Games Arena (Riddles, Word Chain, Physical Arm Flag-Raising Game Easy/Normal/Hard, and 3 Trivia Quizzes).
2. **👥 ともだち・伝言 (Friends & Messages):**  
   Register up to 12 friends with forehead-camera photo capture, birthday, likes, intimacy progress bar, 🎂 1-click Happy Birthday song, and leave/read friend messages (`伝言`).
3. **⚙️ 情報・やくそくごと (ATOM Settings):**  
   View ATOM's free storage & daily 12-hour uptime counter; configure ATOM Name, Home City/District, Speaker Volume (`0–100%`), Speech Speed (`慢/標準/快`), Silent Mode, Talkativeness, Active Hours & Nap Window, Head Touch (`POT`) sensor behavior, 3 Custom Self-Introductions, Periodic Daily Habits/Reminders, Personal Schedule + Google Calendar iCal (`.ics`) URL, News RSS Feeds, and Email Inbox (`IMAP4_SSL / POP3_SSL`).

---

## 6. 9-Point Self-Diagnosis & Hardware Health / 9 項自我檢查與健康監察

Run anytime via **🩺 自我檢查** in the left panel, on ATOM's chest touchscreen (**健康** tab), or by saying **「小飛俠，自我檢查」**. ATOM tests 9 subsystems in sequence and narrates the result in Cantonese:
1. Battery Voltage, Percentage & AC Adapter (`STM32Tool`)
2. CPU Temperature, RAM Usage & Cooling Fan (`STM32Tool -53`)
3. Eye RGB LED 6-Color Sweep (`STM32Tool -56`)
4. Forehead Camera Frame Capture (`/dev/video0`)
5. Built-In USB Microphone Capture (`plughw:2,0`)
6. HiFiBerry Speaker & Cantonese Voice Playback
7. Wi-Fi & Internet Connectivity
8. Head Touch (`POT`) & XMOS Sensor Bus
9. Upper-Body Servo Bus & Thermal Check (legs remain safely locked)

---

## 7. SD Card Backup, Spare SD & Deployment / 記憶卡備份與免拆卡更新

- **Initial Backup & Spare SD Prep (One-Time Only):**  
  Use `scripts/run_backup_as_admin.bat` to back up the original microSD to `backup/`, then flash to a spare SD card and configure Wi-Fi/SSH with `scripts/run_setup_spare_sd_as_admin.bat`.
- **Over-The-Air Updates (No Need to Remove SD Card Again!):**  
  Once ATOM boots on Wi-Fi, update `/opt/atom_studio/` directly over SSH/SCP (`scp -O`) and restart with `/etc/init.d/atom_studio restart`.
  - Boot service: `/etc/init.d/atom_studio` (source: `pi_agent/atom_studio.init`)
  - LCD full-color fix on boot: `/opt/atom_studio/fix_lcd_idmoff.py`

---

## 8. Troubleshooting / 常見問題排解

| Issue / 問題 | Solution / 解決方法 |
| :--- | :--- |
| **Chest screen shows only 8 colors / strange video colors** | Run `/opt/atom_studio/fix_lcd_idmoff.py` (automatically invoked at boot in `atom_studio.init`) to send ST7789V `IDMOFF (0x38)` over SPI0. |
| **Built-in USB mic hears nothing** | Verify ALSA capture is unmuted: `amixer -c 2 sset Mic 44 cap` (handled automatically on boot & listener start). |
| **Gemini API returns geo-block / 400 error in Hong Kong** | Switch AI provider in **Tab 3** to **OpenRouter** (`meta/muse-ember-1.1:free` or `openrouter/free`), **DeepSeek**, or **xAI Grok** — all work directly in HK. |
| **Motion alerts trigger when ATOM moves his head** | Built-in `2.8s` post-head-move suppression handles normal pan/tilt; if still sensitive, lower sensitivity to **Normal** or **Low** in Tab 4. |
| **Forgot Studio Admin Password** | SSH into ATOM, remove `STUDIO_PASSWORD_HASH` from `/opt/atom_studio/.env`, and run `/etc/init.d/atom_studio restart` to set a fresh password on next visit. |
| **Clock shows 1970 on boot** | ATOM has no RTC battery; wait ~10 seconds after Wi-Fi connects for the automatic HTTP clock sync to set Hong Kong Time. |

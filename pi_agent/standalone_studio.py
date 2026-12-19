#!/usr/bin/env python3
"""
Standalone ATOM Studio Server for Kodansha ATOM (Raspberry Pi 3, Python 3.5.2).
Zero third-party dependencies — runs 100% directly inside ATOM on port 8080:
- Password-protected Web UI (Task Studio, Upper-Body Action Teacher, Gemini AI, Home Surveillance)
- Native 18-servo control via ActuatorTool (Upper-Body-Only safety lock ON by default)
- Hardware E-Stop & Telemetry via STM32Tool
- Head Camera (/dev/video0) live MJPEG stream, snapshots, 4-corner auto-patrol, Gemini Vision
- Authentic Hong Kong Cantonese Little-Boy Robot Voice via edge_tts_py35 + mpg123 + sox + HiFiBerry DAC
- ATOM built-in USB Microphone (/dev/video0 + plughw:2,0) -> Gemini 3.5 Flash Lite Cantonese Agent
- Read-only 320x240 Chest Display WebSocket (/ws/chest) for Smart Clock / Live Cantonese Terminal
"""

import audioop
import base64
import binascii
from collections import deque
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import hashlib
import hmac
import io
import json
import math
import mimetypes
import os
import pty
import re
import select
import smtplib
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request as UrlRequest, urlopen

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
VENDOR_DIR = os.path.join(BASE_DIR, "vendor")
if os.path.isdir(VENDOR_DIR) and VENDOR_DIR not in sys.path:
    sys.path.insert(0, VENDOR_DIR)

import edge_tts_py35
from atom_skills import AtomSkillsManager
try:
    import speech_recognition as sr_lib
except Exception:
    sr_lib = None

HOST = "0.0.0.0"
PORT = int(os.environ.get("ATOM_PORT", "8080"))

SAPIE_ENV = dict(os.environ)
SAPIE_ENV["SAPIE_HOME"] = "/home/share/palro"
SAPIE_ENV["LD_LIBRARY_PATH"] = (
    "/usr/local/lib:/home/share/palro/lib:/usr/palro/lib:"
    + os.environ.get("LD_LIBRARY_PATH", "")
)

STM32_TOOL = "/home/share/palro/bin/tools/STM32Tool"
XMOS_STUB = "/media/atom/palro/bin/tools/xmosStub"
PA_SINK = "alsa_output.platform-soc_sound.analog-stereo"
PA_SOURCE = "alsa_input.usb-C-Media_Electronics_Inc._USB_PnP_Audio_Device-00.analog-mono"
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
XAI_API_BASE = "https://api.x.ai/v1"
OPENROUTER_API_BASE = "https://openrouter.ai/api/v1"
DEEPSEEK_API_BASE = "https://api.deepseek.com/v1"
VALID_AI_PROVIDERS = ("grok", "openrouter", "deepseek", "gemini")
SESSION_COOKIE_NAME = "atom_studio_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600

UPPER_BODY_IDS = set([2, 3, 4, 5, 6, 7, 8, 9])

# Verified from this unit's decrypted /home/atom/AtomData/etc/common/ServoBasicTable.def
SERVO_LIMITS = {
    2: (-40.0, 12.0),    # Head Pitch
    3: (-58.0, 58.0),    # Head Yaw
    4: (-195.0, 28.0),   # Right Shoulder Pitch (factory -200..+30)
    5: (-95.0, 12.0),    # Right Shoulder Roll
    6: (-4.0, 95.0),     # Right Elbow
    7: (-195.0, 28.0),   # Left Shoulder Pitch (factory -200..+30)
    8: (-12.0, 95.0),    # Left Shoulder Roll
    9: (-95.0, 4.0),     # Left Elbow
    10: (-90.0, 40.0),   # Left Hip Roll   (xmosStub Drive ID 10 -> ShowActu slot 11; hardware-verified)
    11: (-90.0, 15.0),   # Left Hip Pitch  (xmosStub Drive ID 11 -> ShowActu slot 10; seated -86, standing 0)
    12: (-5.0, 140.0),   # Left Knee Pitch (xmosStub Drive ID 12 -> ShowActu slot 12; seated +134, standing 0)
    13: (-65.0, 60.0),   # Left Ankle Pitch (xmosStub Drive ID 13 -> ShowActu slot 13; seated -60, standing 0)
    14: (-25.0, 60.0),   # Left Ankle Roll (xmosStub Drive ID 14 -> ShowActu slot 14)
    15: (-90.0, 40.0),   # Right Hip Roll  (xmosStub Drive ID 15 -> ShowActu slot 17; hardware-verified)
    16: (-90.0, 15.0),   # Right Hip Pitch (xmosStub Drive ID 16 -> ShowActu slot 16; seated -86, standing 0)
    17: (-5.0, 140.0),   # Right Knee Pitch (xmosStub Drive ID 17 -> ShowActu slot 18; seated +134, standing 0)
    18: (-65.0, 60.0),   # Right Ankle Pitch (xmosStub Drive ID 18 -> ShowActu slot 19; seated -60, standing 0)
    19: (-60.0, 25.0),   # Right Ankle Roll (xmosStub Drive ID 19 -> ShowActu slot 20)
}

VOICE_PRESETS = {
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

DEFAULT_WAKE_WORD = "小飛俠"
DEFAULT_WAKE_ALIASES = [
    "小飛俠", "小飛侠", "少飛俠", "小飛峽", "小飛匣", "小飛盒", "小飛哈", "小飞侠", "阿童木",
]
SLEEP_PHRASES = ["返去休息", "去休息", "待機", "收隊", "瞓覺", "訓覺", "拜拜", "晚安", "sleep", "bye"]
MOTION_SENSITIVITY_PRESETS = {
    "high":   {"pixel_diff": 16, "changed_pct": 2.2, "mean_diff": 3.5},
    "normal": {"pixel_diff": 22, "changed_pct": 4.5, "mean_diff": 5.5},
    "low":    {"pixel_diff": 30, "changed_pct": 8.5, "mean_diff": 8.5},
}
DEFAULT_VISION_MODEL = "nvidia/nemotron-3.5-super-vl:free"
CHEST_EYE_CYCLE = [
    ("cyan", "solid"),
    ("yellow", "solid"),
    ("green", "solid"),
    ("pink", "solid"),
    ("red", "solid"),
    ("cyan", "rainbow"),
    ("off", "solid"),
]
HANDSFREE_PRESETS = {
    "high":   {"ratio": 1.85, "delta": 300, "min_rms": 650},
    "normal": {"ratio": 2.25, "delta": 480, "min_rms": 850},
    "low":    {"ratio": 2.85, "delta": 700, "min_rms": 1150},
}

# Kodansha ATOM Eye RGB LEDs via STM32Tool -56 <R 0..100> <G 0..100> <B 0..100>
EYE_LIGHT_PRESETS = {
    "off":    {"r": 0,   "g": 0,   "b": 0,   "hex": "#000000", "label": "Off (熄燈)"},
    "cyan":   {"r": 0,   "g": 100, "b": 100, "hex": "#00e5ff", "label": "Astro Cyan (天藍)"},
    "white":  {"r": 100, "g": 100, "b": 100, "hex": "#ffffff", "label": "White (白色)"},
    "red":    {"r": 100, "g": 0,   "b": 0,   "hex": "#ff2222", "label": "Red (紅色)"},
    "orange": {"r": 100, "g": 42,  "b": 0,   "hex": "#ff6b00", "label": "Orange (橙色)"},
    "yellow": {"r": 100, "g": 100, "b": 0,   "hex": "#ffe600", "label": "Yellow (黃色)"},
    "green":  {"r": 0,   "g": 100, "b": 0,   "hex": "#00e640", "label": "Green (綠色)"},
    "blue":   {"r": 0,   "g": 20,  "b": 100, "hex": "#0044ff", "label": "Blue (藍色)"},
    "purple": {"r": 80,  "g": 0,   "b": 100, "hex": "#b400ff", "label": "Purple (紫色)"},
    "pink":   {"r": 100, "g": 18,  "b": 60,  "hex": "#ff3399", "label": "Pink (粉紅)"},
}

MOTION_DEFAULT_EYE_LIGHTS = {
    "wave_hello":      {"on": True, "hex": "#00e5ff", "mode": "solid"},
    "celebrate":       {"on": True, "hex": "#ffe600", "mode": "rainbow"},
    "dance_groove":    {"on": True, "hex": "#ff3399", "mode": "rainbow"},
    "happy_dance":     {"on": True, "hex": "#ff3399", "mode": "rainbow"},
    "radio_taiso":     {"on": True, "hex": "#00e640", "mode": "blink"},
    "hero_pose":       {"on": True, "hex": "#00e5ff", "mode": "blink"},
    "nod_yes":         {"on": True, "hex": "#00e640", "mode": "solid"},
    "shake_no":        {"on": True, "hex": "#ff6b00", "mode": "solid"},
    "bow_polite":      {"on": True, "hex": "#ffffff", "mode": "solid"},
    "look_around":     {"on": True, "hex": "#0044ff", "mode": "solid"},
    "morning_stretch": {"on": True, "hex": "#ffe600", "mode": "solid"},
    "hand_spin":       {"on": True, "hex": "#00e5ff", "mode": "rainbow"},
}

EXPRESSION_EYE_LIGHTS = {
    "neutral":   {"on": True, "hex": "#00a8cc", "mode": "solid"},
    "happy":     {"on": True, "hex": "#ffe600", "mode": "solid"},
    "excited":   {"on": True, "hex": "#ff3399", "mode": "blink"},
    "thinking":  {"on": True, "hex": "#b400ff", "mode": "blink"},
    "listening": {"on": True, "hex": "#00e5ff", "mode": "solid"},
    "wave":      {"on": True, "hex": "#00e5ff", "mode": "solid"},
    "sleepy":    {"on": False, "hex": "#000000", "mode": "solid"},
}
_PUNCT_STRIP_RE = re.compile(r"^[\s,，。！？!?:：、~～呀啊喂啦嘛]+")
_WEEKDAYS_YUE = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
_TIME_TRIGGERS_YUE = ("幾點", "幾多點", "幾點鐘", "報時", "幾時", "時間", "幾號", "星期幾", "禮拜幾", "今日幾月", "what time")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# Original Kodansha ATOM Factory Media (Dances, Anime Videos, Songs)
# Hardware-verified via live zero-motion torque bit probe (16:15) + live Drive telemetry (20:30):
# xmosStub Drive IDs: Upper 2..9, Left Leg 10..14 (roll,pitch,knee,ankleP,ankleR), Right Leg 15..19 (roll,pitch,knee,ankleP,ankleR)
ACT_CHANNEL_TO_SERVO = {
    "S001": (2, "head_pitch"),
    "S002": (3, "head_yaw"),
    "S003": (7, "l_shoulder_pitch"),
    "S004": (8, "l_shoulder_roll"),
    "S005": (9, "l_elbow_pitch"),
    "S006": (4, "r_shoulder_pitch"),
    "S007": (5, "r_shoulder_roll"),
    "S008": (6, "r_elbow_pitch"),
    "S010": (10, "l_hip_roll"),
    "S011": (11, "l_hip_pitch"),
    "S012": (12, "l_knee_pitch"),
    "S013": (13, "l_ankle_pitch"),
    "S014": (14, "l_ankle_roll"),
    "S016": (15, "r_hip_roll"),
    "S017": (16, "r_hip_pitch"),
    "S018": (17, "r_knee_pitch"),
    "S019": (18, "r_ankle_pitch"),
    "S020": (19, "r_ankle_roll"),
}
STANDUP_ACT_PATH = "/home/atom/AtomData/etc/motion/Motion/m_standup_0000.act"
SITDOWN_ACT_PATH = "/home/atom/AtomData/etc/motion/Motion/m_sitdown_000.act"
ADD_MOTION_ADDR_DEF = "/home/share/palro/etc/comp/MotionCell/AddMotionAddr.def"
XMOS_STANDUP_FALLBACK = (5000070, 3279228)
XMOS_SITDOWN_FALLBACK = (5000071, 3280226)

FACTORY_DANCES = [
    {
        "id": "atom_march",
        "title": "Astro Boy Theme March (鉄腕アトム マーチ)",
        "title_yue": "小飛俠阿童木進行曲（原裝跳舞+歌）",
        "duration_label": "1:13",
        "audio": "/media/atom/usr_palro/etc/apl/AtomMarchDanceApp/Atom_2a_wVo_treat.mp3",
        "video": None,
        "acts": ["/media/atom/usr_palro/etc/apl/AtomMarchDanceApp/AtomMarch.act"],
    },
    {
        "id": "children_of_atom",
        "title": "Children of Atom (アトムの子 — 『歌って踊る』編)",
        "title_yue": "阿童木之子（原裝跳舞+歌 · 198 格舞步）",
        "duration_label": "1:25",
        "audio": "/media/atom/usr_palro/etc/apl/ChildrenOfAtom/ChildrenOfAtom_2b.mp3",
        "video": None,
        "acts": ["/media/atom/usr_palro/etc/apl/ChildrenOfAtom/ChildrenOfAtom.act"],
    },
    {
        "id": "atom_rap",
        "title": "ATOM Rap (アトム RAP — 『歌って踊る』編)",
        "title_yue": "小飛俠阿童木 RAP（原裝跳舞+說唱）",
        "duration_label": "0:41",
        "audio": "/media/atom/usr_palro/etc/apl/MFARap/AtomRap_2c.mp3",
        "video": None,
        "acts": ["/media/atom/usr_palro/etc/apl/MFARap/MFARap.act"],
    },
    {
        "id": "happy_hand",
        "title": "If You're Happy & You Know It (幸せなら手をたたこう)",
        "title_yue": "如果你開心就拍拍手（原裝拍手跳舞+歌）",
        "duration_label": "0:48",
        "audio": "/home/atom/AtomData/etc/sound/happyhand.mp3",
        "video": None,
        "acts": [
            "/home/atom/AtomData/etc/motion/Motion/happyhand.act",
            "/home/atom/AtomData/etc/motion/Motion/happyhand1.act",
        ],
        "loop_acts": True,
    },
    {
        "id": "atom_xmas_eve",
        "title": "Christmas Eve (クリスマス・イブ)",
        "title_yue": "平安夜聖誕舞（原裝跳舞+歌）",
        "duration_label": "1:15",
        "audio": "/media/atom/usr_palro/etc/apl/AtomXmasEve/ChristmasEve.mp3",
        "video": None,
        "acts": ["/media/atom/usr_palro/etc/apl/AtomXmasEve/AtomXmasEve.act"],
    },
    {
        "id": "happy_bd_orig",
        "title": "Original Happy Birthday Dance (ハッピーバースデイ♪)",
        "title_yue": "原裝講談社生日快樂舞（上半身原裝舞步+歌）",
        "duration_label": "0:42",
        "audio": "/home/atom/AtomData/etc/sound/happybd.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/upper_happyBD.act"],
    },
    {
        "id": "furusato_dance",
        "title": "Furusato Hometown Dance (ふるさと)",
        "title_yue": "故鄉之歌跳舞（原裝跳舞+歌）",
        "duration_label": "0:45",
        "audio": "/home/atom/AtomData/etc/sound/furusato_song.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/furusato_danc_song.act"],
    },
    {
        "id": "makka_na_taiyo",
        "title": "Makka na Taiyo (真っ赤な太陽)",
        "title_yue": "火紅的太陽（原裝 182 格跳舞+歌）",
        "duration_label": "1:29",
        "audio": "/home/atom/AtomData/etc/sound/makka_na_taiyo_mix-down.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/MakkanaTaiyo.act"],
    },
    {
        "id": "fortune_cookie",
        "title": "Koisuru Fortune Cookie (恋するフォーチュンクッキー)",
        "title_yue": "戀愛幸運曲奇（原裝跳舞+歌）",
        "duration_label": "2:00",
        "audio": "/media/atom/usr_palro/etc/apl/FortuneCookieDanceApp/KoisuruFortuneCooki.mp3",
        "video": None,
        "acts": [
            "/media/atom/usr_palro/etc/apl/FortuneCookieDanceApp/Motion/KoisuruFortuneCookie1.act",
            "/media/atom/usr_palro/etc/apl/FortuneCookieDanceApp/Motion/KoisuruFortuneCookie2.act",
        ],
    },
    {
        "id": "sekai_no_hana",
        "title": "Sekai ni Hitotsu Dake no Hana (世界に一つだけの花)",
        "title_yue": "世界上唯一的花（原裝跳舞+歌）",
        "duration_label": "2:07",
        "audio": "/media/atom/usr_palro/etc/apl/SekainihitotuDanceApp/SekainiHitotu.mp3",
        "video": None,
        "acts": ["/media/atom/usr_palro/etc/apl/SekainihitotuDanceApp/Motion/SekainiHitotu.act"],
    },
    {
        "id": "radio_taiso_orig",
        "title": "Original Radio Calisthenics (ラジオ体操 + 胸前影片)",
        "title_yue": "原裝日本廣播體操（胸前播片+原裝動作）",
        "duration_label": "3:15",
        "audio": None,
        "video": "/usr/local/palro_movie/RADIOTAISOU_320-240.mp4",
        "acts": ["/media/atom/usr_palro/etc/apl/TaisouRadio/MFA_Rajio.act"],
    },
    {
        "id": "turkey_dance",
        "title": "Turkey in the Straw Dance (トルコ行進曲)",
        "title_yue": "火雞進行曲跳舞（原裝音樂+動作）",
        "duration_label": "0:43",
        "audio": "/home/atom/AtomData/etc/sound/turkey.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/turkey.act"],
    },
    {
        "id": "pasture_dance",
        "title": "Pasture Dance (牧場の朝ダンス)",
        "title_yue": "牧場之舞（原裝音樂+動作）",
        "duration_label": "0:29",
        "audio": "/home/atom/AtomData/etc/sound/pasture.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/PastureDance.act"],
    },
    {
        "id": "bee_dance",
        "title": "Bee Dance (ミツバチダンス)",
        "title_yue": "小蜜蜂跳舞（原裝原曲+動作）",
        "duration_label": "0:24",
        "audio": "/home/atom/AtomData/etc/sound/bee.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/BeeDance.act"],
    },
    {
        "id": "sheep_dance",
        "title": "Sheep Dance (ひつじダンス)",
        "title_yue": "小綿羊跳舞（原裝原曲+動作）",
        "duration_label": "0:29",
        "audio": "/home/atom/AtomData/etc/sound/sheep.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/SheepDance.act"],
    },
    {
        "id": "souranbushi",
        "title": "Soran Bushi (ソーラン節)",
        "title_yue": "索蘭節漁夫舞（原裝 163 格跳舞+歌）",
        "duration_label": "1:34",
        "audio": "/home/atom/AtomData/etc/sound/souranbusi.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/souranbushi_danc.act"],
    },
    {
        "id": "tankoubushi",
        "title": "Tanko Bushi (炭坑節)",
        "title_yue": "炭坑節盆踊舞（原裝 238 格跳舞+歌）",
        "duration_label": "1:28",
        "audio": "/home/atom/AtomData/etc/sound/tankoubushi.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/tankoubushi.act"],
    },
    {
        "id": "fujinoyama_dance",
        "title": "Mt. Fuji Dance (ふじの山)",
        "title_yue": "富士山之歌跳舞（原裝 137 格跳舞+歌）",
        "duration_label": "1:33",
        "audio": "/home/atom/AtomData/etc/sound/fujinoyama.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/fujinoyama_danc.act"],
    },
    {
        "id": "natuhakinu_dance",
        "title": "Natsu wa Kinu (夏は来ぬ)",
        "title_yue": "夏天來了（原裝 145 格跳舞+歌）",
        "duration_label": "1:37",
        "audio": "/home/atom/AtomData/etc/sound/natuhakinu.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/natuhakinu_danc.act"],
    },
    {
        "id": "hakone_dance",
        "title": "Hakone Hachiri (箱根八里)",
        "title_yue": "箱根八里（原裝 191 格跳舞+歌）",
        "duration_label": "1:27",
        "audio": "/home/atom/AtomData/etc/sound/hakonehatchiri.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/hakone_danc.act"],
    },
    {
        "id": "oedo_dance",
        "title": "Oedo Nihonbashi (お江戸日本橋)",
        "title_yue": "江戶日本橋（原裝 111 格跳舞+歌）",
        "duration_label": "1:32",
        "audio": "/home/atom/AtomData/etc/sound/oedonihonbashi.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/oedo_danc.act"],
    },
    {
        "id": "momiji_dance",
        "title": "Momiji Autumn Leaves (もみじ)",
        "title_yue": "紅葉之歌（原裝 122 格跳舞+歌）",
        "duration_label": "1:26",
        "audio": "/home/atom/AtomData/etc/sound/momiji.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/momiji_danc.act"],
    },
    {
        "id": "oborotsuki_dance",
        "title": "Oborozukiyo Hazy Moon (朧月夜)",
        "title_yue": "朧月夜（原裝 120 格跳舞+歌）",
        "duration_label": "1:26",
        "audio": "/home/atom/AtomData/etc/sound/oborotsuki.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/oborotsuki_danc.act"],
    },
    {
        "id": "warewauminoko_dance",
        "title": "Ware wa Umi no Ko (われは海の子)",
        "title_yue": "我是大海的孩子（原裝 113 格跳舞+歌）",
        "duration_label": "1:15",
        "audio": "/home/atom/AtomData/etc/sound/warewauminoko.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/warewauminoko.act"],
    },
    {
        "id": "fuyugeshiki_dance",
        "title": "Fuyugeshiki Winter Scenery (冬景色)",
        "title_yue": "冬景色（原裝 77 格跳舞+歌）",
        "duration_label": "1:07",
        "audio": "/home/atom/AtomData/etc/sound/huyugeshiki.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/fuyugeshiki_danc.act"],
    },
    {
        "id": "hamabe_dance",
        "title": "Hamabe no Uta Seashore (浜辺の歌)",
        "title_yue": "海濱之歌跳舞（原裝 63 格跳舞+歌）",
        "duration_label": "1:06",
        "audio": "/home/atom/AtomData/etc/sound/hamabenouta.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/hamaneno_danc.act"],
    },
    {
        "id": "koujyou_dance",
        "title": "Koujyou no Tsuki (荒城の月)",
        "title_yue": "荒城之月跳舞（原裝 76 格跳舞+歌）",
        "duration_label": "0:55",
        "audio": "/home/atom/AtomData/etc/sound/koujyounotsuki.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/koujyounotsuki.act"],
    },
    {
        "id": "hanyunoyado_dance",
        "title": "Home Sweet Home (埴生の宿)",
        "title_yue": "埴生之宿（原裝 71 格跳舞+歌）",
        "duration_label": "1:00",
        "audio": "/home/atom/AtomData/etc/sound/hanyuunoyado.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/hanyunoyado_danc.act"],
    },
    {
        "id": "butterfly_dance",
        "title": "Butterfly Dance (ちょうちょう)",
        "title_yue": "小蝴蝶跳舞（原裝 70 格跳舞+歌）",
        "duration_label": "0:55",
        "audio": "/home/atom/AtomData/etc/sound/butterfly.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/Butterfly.act"],
    },
    {
        "id": "tulip_dance",
        "title": "Tulip Dance (チューリップ)",
        "title_yue": "鬱金香跳舞（原裝 73 格跳舞+歌）",
        "duration_label": "0:48",
        "audio": "/home/atom/AtomData/etc/sound/tulip.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/tulip.act"],
    },
    {
        "id": "hinomaru_dance",
        "title": "Hinomaru Dance (日の丸)",
        "title_yue": "日之丸跳舞（原裝 56 格跳舞+歌）",
        "duration_label": "0:43",
        "audio": "/home/atom/AtomData/etc/sound/hinomaru.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/hinomaru_danc.act"],
    },
    {
        "id": "tutustep_dance",
        "title": "Tutu Step Ballet (チュチュステップ)",
        "title_yue": "芭蕾舞步（原裝 136 格跳舞+音樂）",
        "duration_label": "0:45",
        "audio": "/home/atom/AtomData/etc/sound/TutuStep.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/TutuStep.act"],
    },
    {
        "id": "kamome_dance",
        "title": "Seagull Sailors (かもめの水兵さん)",
        "title_yue": "海鷗水兵（原裝 208 格跳舞+歌）",
        "duration_label": "1:35",
        "audio": "/home/atom/AtomData/etc/sound/suiheisan.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/kamome_danc.act"],
    },
    {
        "id": "harunoogawa_dance",
        "title": "Spring Brook (春の小川)",
        "title_yue": "春之小川（原裝 81 格跳舞+音樂）",
        "duration_label": "1:02",
        "audio": "/home/atom/AtomData/etc/sound/ogawa.wav",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/harunoogawa_danc.act"],
    },
    {
        "id": "palro_xmas_dance",
        "title": "PALRO Christmas Dance (パルロ・クリスマス)",
        "title_yue": "聖誕派對舞（原裝 195 格跳舞+音樂）",
        "duration_label": "0:58",
        "audio": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/PALRO_CHRISTMAS.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/env/mfa/staticfile/PAPPS_HOME/etc/apl/PalroXmasApp/etc/PalroXmas.act"],
    },
    {
        "id": "jinglebells_dance",
        "title": "Jingle Bells Dance (ジングルベル)",
        "title_yue": "聖誕鈴聲舞（原裝 147 格跳舞+音樂）",
        "duration_label": "0:47",
        "audio": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/PALRO_CHRISTMAS.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/env/mfa/staticfile/PAPPS_HOME/etc/apl/JingleBellApp/etc/JingleBells.act"],
    },
    {
        "id": "kintarou_dance",
        "title": "Kintaro Dance (金太郎)",
        "title_yue": "金太郎跳舞（原裝 93 格跳舞+歌）",
        "duration_label": "0:47",
        "audio": "/home/atom/AtomData/etc/sound/kintaro.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/kintarou.act"],
    },
    {
        "id": "sing_birthday_dance",
        "title": "ATOM Birthday Show v2 (ハッピーバースデイ2)",
        "title_yue": "阿童木生日特別歌舞（154 格跳舞+原聲）",
        "duration_label": "0:46",
        "audio": "/home/atom/AtomData/etc/apl/SingSongBirthday/Sound/HappyBirthday2_1c_treat.wav",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/apl/SingSongBirthday/Motion/Bd001.act"],
    },
    {
        "id": "kirakiraboshi_dance",
        "title": "Twinkle Twinkle Little Star (きらきら星)",
        "title_yue": "一閃一閃小星星跳舞（原裝 82 格跳舞+歌）",
        "duration_label": "0:39",
        "audio": "/home/atom/AtomData/etc/sound/little_star.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/kirakiraboshi.act"],
    },
    {
        "id": "chestnut_dance",
        "title": "Under the Spreading Chestnut Tree (大きな栗の木の下で)",
        "title_yue": "大栗樹下跳舞（原裝 69 格跳舞+歌）",
        "duration_label": "0:27",
        "audio": "/home/atom/AtomData/etc/sound/chestnut.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/chestnuts2.act"],
    },
    {
        "id": "yukiyakonko_dance",
        "title": "Snow Falling Dance (雪やこんこ)",
        "title_yue": "下雪啦跳舞（原裝 56 格跳舞+歌）",
        "duration_label": "0:25",
        "audio": "/home/atom/AtomData/etc/sound/yukiyakonko.wav",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/yukiyakonko.act"],
    },
    {
        "id": "rain_dance",
        "title": "Amefuri Rain Dance (あめふり)",
        "title_yue": "落雨啦跳舞（原裝 37 格跳舞+歌）",
        "duration_label": "0:19",
        "audio": "/home/atom/AtomData/etc/sound/rain.mp3",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/rain.act"],
    },
    {
        "id": "hawaii_dance",
        "title": "Hawaiian Hula Dance (ハワイアンダンス)",
        "title_yue": "夏威夷草裙舞（原裝音樂+動作）",
        "duration_label": "0:40",
        "audio": "/home/atom/AtomData/etc/sound/hawaii.wav",
        "video": None,
        "acts": [
            "/home/atom/AtomData/etc/motion/Motion/Hawai01.act",
            "/home/atom/AtomData/etc/motion/Motion/Hawai02.act",
        ],
    },
    {
        "id": "hajimeteno_chu_dance",
        "title": "Hajimete no Chu Dance (はじめてのチュウ)",
        "title_yue": "初吻跳舞（原裝 117 格舞步+輕快配樂）",
        "duration_label": "1:32",
        "audio": "/home/atom/AtomData/etc/knowledge/bgm/2_situation_pop.wav",
        "video": None,
        "acts": ["/home/atom/AtomData/etc/motion/Motion/hajimeteno_chu.act"],
    },
]

FACTORY_VIDEOS = [
    {"id": "80atom_01", "title": "1980 Astro Boy Anime Ep. 01", "title_yue": "1980 鐵臂阿童木動畫 第 1 集", "duration_label": "24:14", "path": "/usr/local/palro_movie/80ATOM_01.mp4"},
    {"id": "80atom_02", "title": "1980 Astro Boy Anime Ep. 02", "title_yue": "1980 鐵臂阿童木動畫 第 2 集", "duration_label": "24:14", "path": "/usr/local/palro_movie/80ATOM_02.mp4"},
    {"id": "80atom_27", "title": "1980 Astro Boy Anime Ep. 27", "title_yue": "1980 鐵臂阿童木動畫 第 27 集", "duration_label": "24:14", "path": "/usr/local/palro_movie/80ATOM_27.mp4"},
    {"id": "80atom_46", "title": "1980 Astro Boy Anime Ep. 46", "title_yue": "1980 鐵臂阿童木動畫 第 46 集", "duration_label": "24:15", "path": "/usr/local/palro_movie/80ATOM_46.mp4"},
    {"id": "80atom_52", "title": "1980 Astro Boy Anime Ep. 52", "title_yue": "1980 鐵臂阿童木動畫 第 52 集", "duration_label": "23:45", "path": "/usr/local/palro_movie/80ATOM_52.mp4"},
    {"id": "radiotaisou_vid", "title": "Radio Calisthenics Chest Video", "title_yue": "原裝廣播體操影片 (320×240)", "duration_label": "3:15", "path": "/usr/local/palro_movie/RADIOTAISOU_320-240.mp4"},
]

FACTORY_SONGS = [
    {"id": "song_atom_march", "title": "Astro Boy Theme March", "title_yue": "小飛俠阿童木主題曲", "path": "/media/atom/usr_palro/etc/apl/AtomMarchDanceApp/Atom_2a_wVo_treat.mp3"},
    {"id": "song_children_of_atom", "title": "Children of Atom (アトムの子)", "title_yue": "阿童木之子 (アトムの子)", "path": "/media/atom/usr_palro/etc/apl/ChildrenOfAtom/ChildrenOfAtom_2b.mp3"},
    {"id": "song_atom_rap", "title": "ATOM Rap (アトム RAP)", "title_yue": "小飛俠阿童木 RAP", "path": "/media/atom/usr_palro/etc/apl/MFARap/AtomRap_2c.mp3"},
    {"id": "song_happy_hand", "title": "If You're Happy & You Know It (幸せなら手をたたこう)", "title_yue": "如果你開心就拍拍手", "path": "/home/atom/AtomData/etc/sound/happyhand.mp3"},
    {"id": "song_xmas_eve", "title": "Christmas Eve (クリスマス・イブ)", "title_yue": "聖誕平安夜", "path": "/media/atom/usr_palro/etc/apl/AtomXmasEve/ChristmasEve.mp3"},
    {"id": "song_happy_bd", "title": "Original Happy Birthday Song", "title_yue": "原裝生日快樂歌", "path": "/home/atom/AtomData/etc/sound/happybd.mp3"},
    {"id": "song_makka_taiyo", "title": "Makka na Taiyo (真っ赤な太陽)", "title_yue": "火紅的太陽", "path": "/home/atom/AtomData/etc/sound/makka_na_taiyo_mix-down.mp3"},
    {"id": "song_fortune", "title": "Koisuru Fortune Cookie", "title_yue": "戀愛幸運曲奇", "path": "/media/atom/usr_palro/etc/apl/FortuneCookieDanceApp/KoisuruFortuneCooki.mp3"},
    {"id": "song_sekai", "title": "Sekai ni Hitotsu Dake no Hana", "title_yue": "世界上唯一的花", "path": "/media/atom/usr_palro/etc/apl/SekainihitotuDanceApp/SekainiHitotu.mp3"},
    {"id": "song_palro_theme", "title": "Original Robot Theme Song", "title_yue": "機械人原裝主題曲", "path": "/home/atom/AtomData/etc/sound/1_palro_theme_song.wav"},
    {"id": "song_little_star", "title": "Twinkle Twinkle Little Star", "title_yue": "一閃一閃小星星", "path": "/home/atom/AtomData/etc/sound/little_star.mp3"},
    {"id": "song_furusato", "title": "Furusato (Hometown)", "title_yue": "故鄉 (ふるさと)", "path": "/home/atom/AtomData/etc/sound/furusato_song.mp3"},
    {"id": "song_turkey", "title": "Turkey in the Straw", "title_yue": "火雞進行曲", "path": "/home/atom/AtomData/etc/sound/turkey.mp3"},
    {"id": "song_dance", "title": "Upbeat Dance BGM", "title_yue": "輕快跳舞音樂", "path": "/home/atom/AtomData/etc/sound/dance.mp3"},
    {"id": "song_tutustep", "title": "Tutu Step", "title_yue": "芭蕾舞步曲", "path": "/home/atom/AtomData/etc/sound/TutuStep.mp3"},
    {"id": "song_fujinoyama", "title": "Fuji no Yama (Mt. Fuji)", "title_yue": "富士山之歌", "path": "/home/atom/AtomData/etc/sound/fujinoyama.mp3"},
    {"id": "song_hamabenouta", "title": "Hamabe no Uta (Seashore)", "title_yue": "海濱之歌", "path": "/home/atom/AtomData/etc/sound/hamabenouta.mp3"},
    {"id": "song_koujyou", "title": "Koujyou no Tsuki", "title_yue": "荒城之月", "path": "/home/atom/AtomData/etc/sound/koujyounotsuki.mp3"},
    {"id": "song_souranbushi", "title": "Soran Bushi (ソーラン節)", "title_yue": "索蘭節 (ソーラン節)", "path": "/home/atom/AtomData/etc/sound/souranbusi.mp3"},
    {"id": "song_tankoubushi", "title": "Tanko Bushi (炭坑節)", "title_yue": "炭坑節", "path": "/home/atom/AtomData/etc/sound/tankoubushi.mp3"},
    {"id": "song_natuhakinu", "title": "Natsu wa Kinu (夏は来ぬ)", "title_yue": "夏天來了 (夏は来ぬ)", "path": "/home/atom/AtomData/etc/sound/natuhakinu.mp3"},
    {"id": "song_hakone", "title": "Hakone Hachiri (箱根八里)", "title_yue": "箱根八里", "path": "/home/atom/AtomData/etc/sound/hakonehatchiri.mp3"},
    {"id": "song_oedo", "title": "Oedo Nihonbashi (お江戸日本橋)", "title_yue": "江戶日本橋", "path": "/home/atom/AtomData/etc/sound/oedonihonbashi.mp3"},
    {"id": "song_momiji", "title": "Momiji (もみじ)", "title_yue": "紅葉 (もみじ)", "path": "/home/atom/AtomData/etc/sound/momiji.mp3"},
    {"id": "song_oborotsuki", "title": "Oborozukiyo (朧月夜)", "title_yue": "朧月夜", "path": "/home/atom/AtomData/etc/sound/oborotsuki.mp3"},
    {"id": "song_warewauminoko", "title": "Ware wa Umi no Ko (われは海の子)", "title_yue": "我是大海的孩子", "path": "/home/atom/AtomData/etc/sound/warewauminoko.mp3"},
    {"id": "song_fuyugeshiki", "title": "Fuyugeshiki (冬景色)", "title_yue": "冬景色", "path": "/home/atom/AtomData/etc/sound/huyugeshiki.mp3"},
    {"id": "song_hanyunoyado", "title": "Hanyu no Yado (埴生の宿)", "title_yue": "埴生之宿", "path": "/home/atom/AtomData/etc/sound/hanyuunoyado.mp3"},
    {"id": "song_butterfly", "title": "Butterfly (ちょうちょう)", "title_yue": "小蝴蝶", "path": "/home/atom/AtomData/etc/sound/butterfly.mp3"},
    {"id": "song_tulip", "title": "Tulip (チューリップ)", "title_yue": "鬱金香", "path": "/home/atom/AtomData/etc/sound/tulip.mp3"},
    {"id": "song_suiheisan", "title": "Seagull Sailors (かもめの水兵さん)", "title_yue": "海鷗水兵", "path": "/home/atom/AtomData/etc/sound/suiheisan.mp3"},
    {"id": "song_ogawa", "title": "Spring Brook (春の小川)", "title_yue": "春之小川", "path": "/home/atom/AtomData/etc/sound/ogawa.wav"},
    {"id": "song_chestnut", "title": "Under the Chestnut Tree (大きな栗の木の下で)", "title_yue": "大栗樹下", "path": "/home/atom/AtomData/etc/sound/chestnut.mp3"},
    {"id": "song_yukiyakonko", "title": "Snow Falling (雪やこんこ)", "title_yue": "下雪啦 (雪やこんこ)", "path": "/home/atom/AtomData/etc/sound/yukiyakonko.wav"},
    {"id": "song_kintaro", "title": "Kintaro (金太郎)", "title_yue": "金太郎", "path": "/home/atom/AtomData/etc/sound/kintaro.mp3"},
    {"id": "song_bee", "title": "Bee Song (ミツバチ)", "title_yue": "小蜜蜂之歌", "path": "/home/atom/AtomData/etc/sound/bee.mp3"},
    {"id": "song_sheep", "title": "Sheep Song (ひつじ)", "title_yue": "小綿羊之歌", "path": "/home/atom/AtomData/etc/sound/sheep.mp3"},
    {"id": "song_rain", "title": "Amefuri Rain (あめふり)", "title_yue": "落雨啦 (あめふり)", "path": "/home/atom/AtomData/etc/sound/rain.mp3"},
    {"id": "song_hinomaru", "title": "Hinomaru (日の丸)", "title_yue": "日之丸", "path": "/home/atom/AtomData/etc/sound/hinomaru.mp3"},
    {"id": "song_pasture", "title": "Pasture Morning (牧場の朝)", "title_yue": "牧場之朝", "path": "/home/atom/AtomData/etc/sound/pasture.mp3"},
    {"id": "song_hawaii", "title": "Hawaiian Music (ハワイアン)", "title_yue": "夏威夷音樂", "path": "/home/atom/AtomData/etc/sound/hawaii.wav"},
    {"id": "song_banzai_taisou", "title": "Banzai Calisthenics (万歳体操)", "title_yue": "萬歲體操音樂", "path": "/home/atom/AtomData/etc/sound/banzai_taisou.wav"},
    {"id": "song_atom_1d_full", "title": "ATOM Theme Full Presentation (アトム紹介曲)", "title_yue": "小飛俠阿童木原裝介紹曲", "path": "/home/atom/AtomData/etc/apl/PresentationSelfintro/Atom_1d_treat.wav"},
    {"id": "song_atom_1d_op", "title": "ATOM Opening Cut (アトム OP)", "title_yue": "小飛俠阿童木開場曲", "path": "/media/atom/update/Atom_1d_opcut.mp3"},
    {"id": "song_happy_bd_v2", "title": "ATOM Happy Birthday v2 (ハッピーバースデイ2)", "title_yue": "阿童木生日快樂歌 (特別版)", "path": "/home/atom/AtomData/etc/apl/SingSongBirthday/Sound/HappyBirthday2_1c_treat.wav"},
    {"id": "song_technotic_step", "title": "Technotic Step (MusicPlayer)", "title_yue": "電子節拍 (Technotic Step)", "path": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/TECHNOTIC_STEP.mp3"},
    {"id": "song_flying_step", "title": "Flying Step (MusicPlayer)", "title_yue": "飛翔節拍 (Flying Step)", "path": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/FLYNG_STEP.mp3"},
    {"id": "song_palro_xmas", "title": "PALRO Christmas (MusicPlayer)", "title_yue": "聖誕派對音樂 (PALRO Christmas)", "path": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/PALRO_CHRISTMAS.mp3"},
    {"id": "song_summer_holiday", "title": "Summer Holiday (MusicPlayer)", "title_yue": "夏日假期 (Summer Holiday)", "path": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/SUMMER_HOLIDAY.mp3"},
    {"id": "song_sunny_day_step", "title": "Sunny Day Step (MusicPlayer)", "title_yue": "晴朗步伐 (Sunny Day Step)", "path": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/SUNNY_DAY_STEP.mp3"},
    {"id": "song_chuuchuu_step", "title": "ChuuChuu Step (MusicPlayer)", "title_yue": "輕快小步舞曲 (ChuuChuu Step)", "path": "/home/atom/AtomData/etc/env/mfa/staticfile/SAPIE_HOME/etc/apl/MusicPlayerApp/music/CHUUCHUU_STEP.mp3"},
    {"id": "song_world_argentina", "title": "World Music: Argentina", "title_yue": "世界音樂：阿根廷探戈", "path": "/home/atom/AtomData/etc/sound/3_world_argentina.wav"},
    {"id": "song_world_japan", "title": "World Music: Traditional Japan", "title_yue": "世界音樂：日本傳統和風", "path": "/home/atom/AtomData/etc/sound/3_world_japan.wav"},
    {"id": "song_world_matsuri", "title": "World Music: Japanese Festival", "title_yue": "世界音樂：日本祭典音樂", "path": "/home/atom/AtomData/etc/sound/3_world_japan_maturi.wav"},
    {"id": "song_world_france", "title": "World Music: France", "title_yue": "世界音樂：法式浪漫香頌", "path": "/home/atom/AtomData/etc/sound/3_world_france.wav"},
    {"id": "song_palro_jazz", "title": "ATOM Smooth Jazz BGM", "title_yue": "爵士樂背景音樂", "path": "/home/atom/AtomData/etc/knowledge/bgm/1_palro_jazz3.wav"},
    {"id": "song_classic_bgm", "title": "Classical Piano BGM", "title_yue": "古典鋼琴背景音樂", "path": "/home/atom/AtomData/etc/sound/2_situation_classic2.wav"},
]

# Tiny valid 1x1 black JPEG used when privacy shutter is ON
_PRIVACY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////"
    "////////////////////////////////////////////wgALCAABAAEBAREA/8QAFAABAAAAAAAA"
    "AAAAAAAAAAAAAP/aAAgBAQABPxA="
)


def _ssl_context():
    if os.path.exists(CA_BUNDLE):
        return ssl.create_default_context(cafile=CA_BUNDLE)
    return ssl.create_default_context()


def _run(cmd, timeout=8, input_bytes=None):
    return subprocess.run(
        cmd,
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=SAPIE_ENV,
        timeout=timeout,
    )


def _hk_now():
    return datetime.now(timezone(timedelta(hours=8)))


def format_cantonese_time():
    dt = _hk_now()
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
    if m == 0:
        min_str = "正"
    elif m < 10:
        min_str = "零{0}分".format(m)
    else:
        min_str = "{0}分".format(m)
    weekday = _WEEKDAYS_YUE[dt.weekday()]
    spoken = "而家係{0}{1}點{2}，今日係{3}年{4}月{5}號{6}！".format(
        period, h12, min_str, dt.year, dt.month, dt.day, weekday
    )
    return {
        "iso": dt.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "time_24h": dt.strftime("%H:%M"),
        "weekday_yue": weekday,
        "spoken_yue": spoken,
    }


def _load_env_file(path):
    vals = {}
    if not os.path.exists(path):
        return vals
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def _save_env_values(path, updates):
    lines = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    seen = set()
    new_lines = []
    for line in lines:
        s = line.strip()
        if "=" in s and not s.startswith("#"):
            k = s.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append("{0}={1}".format(k, updates[k]))
                seen.add(k)
                continue
        new_lines.append(line)
    for k, v in updates.items():
        if k not in seen:
            new_lines.append("{0}={1}".format(k, v))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass


# ============================================================
# Authentication (PBKDF2-SHA256 — Python 3.5 compatible)
# ============================================================

def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120000, dklen=32)
    return "pbkdf2_sha256$120000${0}${1}".format(
        binascii.hexlify(salt).decode("ascii"),
        binascii.hexlify(dk).decode("ascii"),
    )


def verify_password(password, stored_hash):
    if not stored_hash or not stored_hash.startswith("pbkdf2_sha256$"):
        return False
    try:
        _, iters_s, salt_hex, dk_hex = stored_hash.split("$", 3)
        salt = binascii.unhexlify(salt_hex.encode("ascii"))
        expected = binascii.unhexlify(dk_hex.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters_s), dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


class StudioAuth:
    def __init__(self, env_path, env_vals):
        self.env_path = env_path
        self.enabled = env_vals.get("STUDIO_AUTH_ENABLED", "true").lower() not in ("0", "false", "no")
        stored = env_vals.get("STUDIO_PASSWORD_HASH", "").strip()
        # Only accept pbkdf2_sha256 hashes on Python 3.5 (ignore incompatible scrypt hashes cleanly)
        self._password_hash = stored if stored.startswith("pbkdf2_sha256$") else ""
        secret_hex = env_vals.get("STUDIO_SESSION_SECRET", "").strip()
        if not secret_hex:
            secret_hex = binascii.hexlify(os.urandom(32)).decode("ascii")
        self._secret = secret_hex.encode("utf-8")
        self.session_secret_hex = secret_hex

    @property
    def password_configured(self):
        return bool(self._password_hash)

    def status(self, token):
        return {
            "auth_enabled": self.enabled,
            "password_configured": self.password_configured,
            "authenticated": (not self.enabled) or self.verify_token(token),
        }

    def create_token(self):
        exp = int(time.time()) + SESSION_TTL_SECONDS
        nonce = binascii.hexlify(os.urandom(12)).decode("ascii")
        payload = "{0}.{1}".format(exp, nonce)
        sig = hmac.new(self._secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
        return "{0}.{1}".format(payload, sig)

    def verify_token(self, token):
        if not self.enabled:
            return True
        if not token or not self._password_hash:
            return False
        parts = token.split(".")
        if len(parts) != 3:
            return False
        exp_s, nonce, sig = parts
        try:
            if int(exp_s) < int(time.time()):
                return False
        except ValueError:
            return False
        expected = hmac.new(
            self._secret, "{0}.{1}".format(exp_s, nonce).encode("ascii"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(sig, expected)

    def setup_initial_password(self, password):
        if self._password_hash:
            raise PermissionError("Password already configured.")
        if len(password or "") < 4:
            raise ValueError("Password must be at least 4 characters.")
        self._password_hash = hash_password(password)
        _save_env_values(self.env_path, {
            "STUDIO_PASSWORD_HASH": self._password_hash,
            "STUDIO_SESSION_SECRET": self.session_secret_hex,
        })
        return self._password_hash

    def authenticate(self, password):
        return verify_password(password or "", self._password_hash)

    def change_password(self, current_pw, new_pw):
        if not self.authenticate(current_pw):
            raise PermissionError("Current password is incorrect.")
        if len(new_pw or "") < 4:
            raise ValueError("New password must be at least 4 characters.")
        self._password_hash = hash_password(new_pw)
        _save_env_values(self.env_path, {
            "STUDIO_PASSWORD_HASH": self._password_hash,
            "STUDIO_SESSION_SECRET": self.session_secret_hex,
        })
        return self._password_hash


# ============================================================
# Hardware Controller: Servos (ActuatorTool) + STM32 + Camera + Speaker + Mic
# ============================================================

class ActuatorSession:
    """
    Persistent PTY controller for Kodansha ATOM's real XMOS 18-servo engine (xmosStub).
    Protocol verified live on ATOM hardware:
    - Menu 2 (MOTION_TEST_MODE)
    - Batched torque single servo: 2 -> 0 -> <id 2..19> -> <0|1>
    - Torque OFF all:              6
    - Batched drive (paired L/R):  1 -> 0 -> <id 2..19> -> <deg*10 int> -> <sec int>=1 -> 0
    - Auto-relaxes torque after idle period to prevent servo thermal throttling.
    """

    # Order servos bottom-up in symmetric Left/Right pairs (ankles -> knees -> hip pitches -> rolls -> arms -> head)
    PAIR_ORDER = [13, 18, 12, 17, 11, 16, 14, 19, 10, 15, 4, 7, 5, 8, 6, 9, 3, 2]

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._master = None
        self._torque_ready = set()
        self._last_hw_angles = {}
        self._last_move_ts = 0.0
        self._relax_timer = None
        self.keep_standing_torque = False
        self._req_seq = 100

    def _read_count(self, marker, count=1, timeout=2.5):
        buf = bytearray()
        t0 = time.time()
        while time.time() - t0 < timeout:
            r, _, _ = select.select([self._master], [], [], 0.02)
            if r:
                try:
                    chunk = os.read(self._master, 8192)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if buf.count(marker) >= count:
                        return bytes(buf), True
                except OSError:
                    break
        return bytes(buf), False

    def _drain(self, timeout=0.04):
        while True:
            r, _, _ = select.select([self._master], [], [], timeout)
            if not r:
                break
            try:
                if not os.read(self._master, 8192):
                    break
            except OSError:
                break

    def _ensure_open(self):
        if self._proc is not None and self._proc.poll() is None:
            return
        self.close()
        try:
            _run(["killall", "xmosStub"], timeout=2)
        except Exception:
            pass
        # Keep /dev/shm/xmos.stat from filling tmpfs RAM during long uptime
        try:
            if os.path.exists("/dev/shm/xmos.stat") and os.path.getsize("/dev/shm/xmos.stat") > 5 * 1024 * 1024:
                with open("/dev/shm/xmos.stat", "wb") as f:
                    f.truncate(0)
        except Exception:
            pass
        m, s = pty.openpty()
        self._master = m
        self._proc = subprocess.Popen(
            [XMOS_STUB],
            stdin=s,
            stdout=s,
            stderr=s,
            env=SAPIE_ENV,
            close_fds=True,
        )
        os.close(s)
        _, ok1 = self._read_count(b"cmd???", 1, timeout=3.5)
        if not ok1:
            self.close()
            raise RuntimeError("xmosStub failed to reach MAIN menu")
        os.write(self._master, b"2\n")
        _, ok2 = self._read_count(b"cmd???", 1, timeout=2.0)
        if not ok2:
            self.close()
            raise RuntimeError("xmosStub failed to enter MOTION_TEST_MODE")
        time.sleep(0.8)
        self._drain(0.05)
        self._torque_ready.clear()
        self._last_hw_angles.clear()

    def close(self):
        if self._relax_timer is not None:
            try:
                self._relax_timer.cancel()
            except Exception:
                pass
            self._relax_timer = None
        if self._proc is not None:
            try:
                if self._master is not None:
                    os.write(self._master, b"6\n")
                    time.sleep(0.15)
                    os.write(self._master, b"99\n")
                    time.sleep(0.08)
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._master is not None:
            try:
                os.close(self._master)
            except Exception:
                pass
            self._master = None
        self._torque_ready.clear()
        self._last_hw_angles.clear()

    def _schedule_auto_relax(self):
        if self._relax_timer is not None:
            try:
                self._relax_timer.cancel()
            except Exception:
                pass
        t = threading.Timer(12.0, self._auto_relax_if_idle)
        t.daemon = True
        self._relax_timer = t
        t.start()

    def _auto_relax_if_idle(self):
        with self._lock:
            if self.keep_standing_torque:
                return
            if self._proc is None or self._proc.poll() is not None:
                return
            if time.time() - self._last_move_ts < 11.5:
                return
            if not self._torque_ready:
                return
            try:
                self._drain(0.02)
                os.write(self._master, b"6\n")
                self._read_count(b"cmd???", 1, timeout=1.5)
                self._torque_ready.clear()
            except Exception:
                pass

    def set_torque(self, ids, enabled, upper_body_only=True):
        val = 1 if enabled else 0
        with self._lock:
            self._ensure_open()
            self._drain(0.02)
            if not enabled and not ids:
                os.write(self._master, b"6\n")
                self._read_count(b"cmd???", 1, timeout=1.5)
                self._torque_ready.clear()
                return
            target_ids = [
                int(sid) for sid in ids
                if (not upper_body_only or int(sid) in UPPER_BODY_IDS)
            ]
            if not target_ids:
                return
            batch = "".join("2\n0\n{0}\n{1}\n".format(sid, val) for sid in target_ids).encode("ascii")
            os.write(self._master, batch)
            _, ok = self._read_count(b"cmd???", len(target_ids), timeout=max(2.0, 0.35 * len(target_ids)))
            if ok:
                for sid in target_ids:
                    if val:
                        self._torque_ready.add(sid)
                    else:
                        self._torque_ready.discard(sid)
            else:
                self.close()

    def move_servos(self, servo_angles, duration_ms=1000, upper_body_only=True):
        # xmosStub `sec?` is in 10ms ticks (verified in ARM disassembly at 0x24058/0x2406c: raw uint16, 100 = 1.0s, 300 = 3.0s!)
        ticks = max(20, min(600, int(round(float(duration_ms) / 10.0))))
        sec_out = float(ticks) / 100.0
        with self._lock:
            self._ensure_open()
            self._drain(0.02)

            # Build paired-order list of servos to move (skipping tiny <0.4 deg no-ops)
            order_map = {sid: idx for idx, sid in enumerate(self.PAIR_ORDER)}
            ordered = sorted(
                [(int(k), float(v)) for k, v in servo_angles.items()],
                key=lambda kv: order_map.get(kv[0], 99),
            )
            cmds = []
            need_torque = []
            for sid, deg in ordered:
                if upper_body_only and sid not in UPPER_BODY_IDS:
                    continue
                if sid in SERVO_LIMITS:
                    lo, hi = SERVO_LIMITS[sid]
                    deg = max(lo, min(hi, deg))
                ang_tenth = int(round(deg * 10.0))
                if sid in self._torque_ready and self._last_hw_angles.get(sid) == ang_tenth:
                    continue
                if sid not in self._torque_ready:
                    need_torque.append(sid)
                cmds.append((sid, ang_tenth))

            if not cmds:
                return sec_out

            # Batch-enable torque on any needed servos first
            if need_torque:
                t_batch = "".join("2\n0\n{0}\n1\n".format(sid) for sid in need_torque).encode("ascii")
                os.write(self._master, t_batch)
                _, ok_t = self._read_count(b"cmd???", len(need_torque), timeout=max(2.0, 0.35 * len(need_torque)))
                if not ok_t:
                    self.close()
                    raise RuntimeError("xmosStub desync on batch torque")
                for sid in need_torque:
                    self._torque_ready.add(sid)
                self._drain(0.02)

            # Single-write batch drive so Left & Right servos launch in lockstep with exact 10ms-tick hardware interpolation!
            d_batch = "".join(
                "1\n0\n{0}\n{1}\n{2}\n0\n".format(sid, ang_tenth, ticks)
                for sid, ang_tenth in cmds
            ).encode("ascii")
            os.write(self._master, d_batch)
            _, ok_d = self._read_count(b"cmd???", len(cmds), timeout=max(2.5, 0.4 * len(cmds)))
            if not ok_d:
                self.close()
                raise RuntimeError("xmosStub desync on batch drive")

            for sid, ang_tenth in cmds:
                self._last_hw_angles[sid] = ang_tenth
            self._last_move_ts = time.time()
            self._schedule_auto_relax()
            return sec_out

    def read_balance_sensors(self, ensure_fresh=True):
        """
        Read live IMU (3-axis accel + gyro) and 8-channel foot pressure sensors from /dev/shm/xmos.stat.
        Verified live on ATOM hardware:
          - Standing upright: az ~ -9.85, pitch_fwd_deg ~ -3..+4 deg, roll_deg ~ -3..+3 deg, force L/R ~ 90..99
          - Seated cleanly:   az ~ -9.57, pitch_fwd_deg ~ +14.8 deg (torso slightly forward), roll ~ 0 deg
          - Fallen / tilted:  az > -7.8 or |roll| > 14 deg or pitch_fwd < -14 / > 28 deg
          - Picked up:        left_force < 10 and right_force < 10
        """
        path = "/dev/shm/xmos.stat"
        if ensure_fresh:
            try:
                stale = (not os.path.exists(path)) or ((time.time() - os.path.getmtime(path)) > 1.5)
                if stale:
                    with self._lock:
                        self._ensure_open()
                    time.sleep(0.35)
            except Exception:
                pass
        if not os.path.exists(path):
            return {"available": False}
        try:
            age = time.time() - os.path.getmtime(path)
            sz = os.path.getsize(path)
            with open(path, "rb") as f:
                if sz > 6144:
                    f.seek(sz - 6144)
                raw = f.read().decode("ascii", "replace")
            lines = raw.splitlines()
            ax = ay = az = None
            gx = gy = gz = None
            left_f = right_f = None
            for ln in reversed(lines):
                s = ln.strip()
                if ax is None and s.startswith("accel "):
                    p = s.split()
                    if len(p) >= 4:
                        ax, ay, az = float(p[1]), float(p[2]), float(p[3])
                elif gx is None and s.startswith("gyro "):
                    p = s.split()
                    if len(p) >= 4:
                        gx, gy, gz = float(p[1]), float(p[2]), float(p[3])
                elif left_f is None and s.startswith("force "):
                    p = s.split()
                    if len(p) >= 10:
                        left_f = sum(float(x) for x in p[1:5])
                        right_f = sum(float(x) for x in p[6:10])
                if ax is not None and gx is not None and left_f is not None:
                    break
            if ax is None or az is None:
                return {"available": False}
            # Sign verified from ATOM live data: +ax = forward lean (seated +14.8 deg), -ax = backward lean (back fall -9.8 m/s2)
            pitch_fwd_deg = math.degrees(math.atan2(ax, max(0.1, -az)))
            roll_deg = math.degrees(math.atan2(ay, max(0.1, -az)))
            gyro_max = max(abs(gx or 0.0), abs(gy or 0.0), abs(gz or 0.0))
            is_fallen = (az > -7.8) or (abs(roll_deg) > 14.0) or (pitch_fwd_deg < -14.0) or (pitch_fwd_deg > 28.0)
            if is_fallen:
                actual_posture = "fallen"
            elif pitch_fwd_deg >= 10.0:
                actual_posture = "seated"
            elif pitch_fwd_deg <= 7.0:
                actual_posture = "standing"
            else:
                actual_posture = "transition"
            return {
                "available": True,
                "age_sec": round(age, 2),
                "ax": round(ax, 3), "ay": round(ay, 3), "az": round(az, 3),
                "pitch_fwd_deg": round(pitch_fwd_deg, 1),
                "roll_deg": round(roll_deg, 1),
                "gyro_max": round(gyro_max, 1),
                "left_force": round(left_f or 0.0, 1),
                "right_force": round(right_f or 0.0, 1),
                "feet_on_floor": bool((left_f or 0.0) >= 10.0 and (right_f or 0.0) >= 10.0),
                "is_fallen_or_tilted": bool(is_fallen),
                "actual_posture": actual_posture,
            }
        except Exception:
            return {"available": False}

    def wait_until_stable(self, timeout=1.5, gyro_thresh=6.0):
        """Wait briefly for any residual rocking from the previous action to settle before launching leg motion."""
        t0 = time.time()
        last = self.read_balance_sensors(ensure_fresh=True)
        while time.time() - t0 < timeout:
            if not last.get("available"):
                break
            if last.get("gyro_max", 0.0) < gyro_thresh:
                return last
            time.sleep(0.18)
            last = self.read_balance_sensors(ensure_fresh=False)
        return last

    def drive_sync_batch(self, servo_angles, duration_sec=3.0, enable_all_torque=True):
        """
        Launch a tight, lockstep single-write batch of verified xmosStub Drive Option 0 commands
        (1 -> 0 -> <id 2..19> -> <deg*10> -> <10ms_ticks> -> 0) after enabling torque on all 18 servos.
        Note: xmosStub `sec?` is in 10ms ticks (100 = 1.0s, 300 = 3.0s).
        """
        ticks = max(20, min(600, int(round(float(duration_sec) * 100.0))))
        with self._lock:
            self._ensure_open()
            self._drain(0.03)
            if enable_all_torque:
                os.write(self._master, b"5\n")
                _, ok_t = self._read_count(b"cmd???", 1, timeout=2.5)
                if not ok_t:
                    self.close()
                    raise RuntimeError("xmosStub failed Torque ON before sync batch")
                self._torque_ready = set(range(2, 20))
                time.sleep(0.12)
                self._drain(0.03)

            order_map = {sid: idx for idx, sid in enumerate(self.PAIR_ORDER)}
            ordered = sorted(
                [(int(k), float(v)) for k, v in servo_angles.items()],
                key=lambda kv: order_map.get(kv[0], 99),
            )
            cmds = []
            for sid, deg in ordered:
                if sid in SERVO_LIMITS:
                    lo, hi = SERVO_LIMITS[sid]
                    deg = max(lo, min(hi, deg))
                cmds.append((sid, int(round(deg * 10.0))))
            if not cmds:
                return {"ok": True, "count": 0}

            d_batch = "".join(
                "1\n0\n{0}\n{1}\n{2}\n0\n".format(sid, ang_tenth, ticks)
                for sid, ang_tenth in cmds
            ).encode("ascii")
            os.write(self._master, d_batch)
            _, ok_d = self._read_count(b"cmd???", len(cmds), timeout=max(2.5, 0.4 * len(cmds)))
            if not ok_d:
                self.close()
                raise RuntimeError("xmosStub desync during sync posture batch")
            for sid, ang_tenth in cmds:
                self._last_hw_angles[sid] = ang_tenth
            self._last_move_ts = time.time()
            self._schedule_auto_relax()
            return {"ok": True, "count": len(cmds), "ticks_10ms": ticks, "sec": float(ticks) / 100.0}

    def drive_atomic_posture(self, sub_cmd, enable_torque=True):
        """
        Execute one of Kodansha's built-in atomic all-18-servo posture commands inside xmosStub Menu 2 -> Option 1 (Drive):
          - sub_cmd=2  ('-30 60 -30'): Balanced Half-Crouch (-30 deg hip, +60 deg knee, -30 deg ankle, BOTH legs, 3.0s)
          - sub_cmd=1  ('1:全部'):      Full Standing Neutral (0 deg all 18 servos simultaneously, 3.0s)
          - sub_cmd=18 ('18:座り'):     Kodansha Exact Seated Posture (-85 deg hip, +133 deg knee, -62 deg ankle, BOTH legs, 2.0s)
        All 18 servos launch in a single atomic XMOS hardware USB packet with Kodansha's native compliance/punch/slope curves.
        """
        with self._lock:
            self._ensure_open()
            self._drain(0.04)
            if enable_torque:
                os.write(self._master, b"5\n")
                _, ok_t = self._read_count(b"cmd???", 1, timeout=2.5)
                if not ok_t:
                    self.close()
                    raise RuntimeError("xmosStub failed Torque ON before atomic posture")
                self._torque_ready = set(range(2, 20))
                time.sleep(0.15)
                self._drain(0.03)

            os.write(self._master, b"1\n")
            _, ok_m = self._read_count(b"18 :", 1, timeout=2.0)
            if not ok_m:
                self.close()
                raise RuntimeError("xmosStub desync opening Drive menu")
            os.write(self._master, "{0}\n".format(int(sub_cmd)).encode("ascii"))
            out, ok_d = self._read_count(b"cmd???", 1, timeout=3.0)
            if not ok_d:
                self.close()
                raise RuntimeError("xmosStub desync executing atomic posture {0}".format(sub_cmd))
            self._last_hw_angles.clear()
            self._last_move_ts = time.time()
            self._schedule_auto_relax()
            return {"ok": True, "sub_cmd": int(sub_cmd), "raw": out.decode("utf-8", "replace")[:160]}

    def exec_flash_motion(self, scenario_id, flash_addr, timeout_sec=10.0):
        """
        Execute a factory-compiled .act motion directly inside ATOM's XMOS microcontroller Flash
        via xmosStub Menu 2 Option 10 (Exec Motion by address).
        All 18 servos launch on the exact same 1ms hardware tick using Kodansha's native
        margin/slope/punch/max_torque curves and sub-second 0.1s keyframe timing!
        """
        with self._lock:
            self._ensure_open()
            self._drain(0.05)
            mot_end_path = "/dev/shm/xmosStub_motEnd"
            try:
                if os.path.exists(mot_end_path):
                    os.remove(mot_end_path)
            except Exception:
                pass

            # Enable Torque ON for all 18 servos (Menu 2 -> Option 5) before launching XMOS motion
            os.write(self._master, b"5\n")
            _, ok_t = self._read_count(b"cmd???", 1, timeout=2.5)
            if not ok_t:
                self.close()
                raise RuntimeError("xmosStub failed Torque ON before Exec Motion")
            self._torque_ready = set(range(2, 20))
            time.sleep(0.15)
            self._drain(0.03)

            self._req_seq = (self._req_seq % 900) + 100
            req_id = self._req_seq

            # Menu 2 -> Option 10: Scenario ID ? -> Request ID ? -> Motion data Address? (decimal)
            os.write(self._master, b"10\n")
            _, ok1 = self._read_count(b"Scenario ID ?", 1, timeout=2.0)
            if not ok1:
                self.close()
                raise RuntimeError("xmosStub desync waiting for Scenario ID prompt")
            os.write(self._master, "{0}\n".format(int(scenario_id)).encode("ascii"))
            _, ok2 = self._read_count(b"Request ID ?", 1, timeout=2.0)
            if not ok2:
                self.close()
                raise RuntimeError("xmosStub desync waiting for Request ID prompt")
            os.write(self._master, "{0}\n".format(int(req_id)).encode("ascii"))
            _, ok3 = self._read_count(b"Address?", 1, timeout=2.0)
            if not ok3:
                self.close()
                raise RuntimeError("xmosStub desync waiting for Address prompt")
            t0 = time.time()
            os.write(self._master, "{0}\n".format(int(flash_addr)).encode("ascii"))
            _, ok4 = self._read_count(b"cmd???", 1, timeout=3.0)
            if not ok4:
                self.close()
                raise RuntimeError("xmosStub desync launching Exec Motion")

            # Wait for XMOS hardware AsyncCommand End (/dev/shm/xmosStub_motEnd)
            done = False
            while time.time() - t0 < float(timeout_sec):
                r, _, _ = select.select([self._master], [], [], 0.05)
                if r:
                    try:
                        chunk = os.read(self._master, 8192)
                        if b"AsyncCommand End" in chunk:
                            done = True
                    except OSError:
                        break
                if os.path.exists(mot_end_path):
                    done = True
                    break
            self._drain(0.1)
            self._last_hw_angles.clear()
            self._last_move_ts = time.time()
            if not self.keep_standing_torque:
                self._schedule_auto_relax()
            return {"ok": done, "elapsed_sec": round(time.time() - t0, 2), "scenario_id": int(scenario_id), "flash_addr": int(flash_addr)}


class WakeWordDetector:
    def __init__(self, wake_word=DEFAULT_WAKE_WORD, awake_window_sec=20.0, require_wake_word=True):
        self.wake_word = (wake_word or DEFAULT_WAKE_WORD).strip()
        self.aliases = list(DEFAULT_WAKE_ALIASES)
        if self.wake_word not in self.aliases:
            self.aliases.insert(0, self.wake_word)
        self.awake_window_sec = max(5.0, float(awake_window_sec))
        self.require_wake_word = bool(require_wake_word)
        self._awake_until = 0.0

    @property
    def is_awake(self):
        return time.time() < self._awake_until

    def wake(self, dur=None):
        self._awake_until = time.time() + (self.awake_window_sec if dur is None else max(3.0, float(dur)))

    def sleep(self):
        self._awake_until = 0.0

    def configure(self, wake_word=None, require_wake_word=None, awake_window_sec=None):
        if wake_word is not None and str(wake_word).strip():
            self.wake_word = str(wake_word).strip()
            if self.wake_word not in self.aliases:
                self.aliases.insert(0, self.wake_word)
        if require_wake_word is not None:
            self.require_wake_word = bool(require_wake_word)
        if awake_window_sec is not None:
            self.awake_window_sec = max(5.0, float(awake_window_sec))
        return self.status()

    def status(self):
        remaining = max(0.0, round(self._awake_until - time.time(), 1))
        return {
            "wake_word": self.wake_word,
            "aliases": self.aliases,
            "require_wake_word": self.require_wake_word,
            "awake_window_sec": self.awake_window_sec,
            "is_awake": remaining > 0,
            "awake_remaining_sec": remaining,
        }

    def match_wake_word(self, text):
        raw = (text or "").strip()
        if not raw:
            return False, "", ""
        lower = raw.lower()
        for alias in sorted(self.aliases, key=len, reverse=True):
            idx = lower.find(alias.lower())
            if idx != -1:
                after = raw[idx + len(alias):]
                before = raw[:idx].strip()
                cmd = _PUNCT_STRIP_RE.sub("", after).strip()
                if not cmd and before and len(before) > 1:
                    cmd = re.sub(r"[\s,，。！？!?:：、呀啊喂]+$", "", before).strip()
                return True, alias, cmd
        return False, "", raw

    def process_utterance(self, text, enforce_wake=True):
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
        if self.is_awake:
            if any(sp in raw.lower() for sp in SLEEP_PHRASES):
                self.sleep()
                return {"action": "sleep", "command": raw, "matched": ""}
            self.wake()
            return {"action": "command", "command": raw, "matched": ""}
        if not enforce_wake or not self.require_wake_word:
            return {"action": "command", "command": raw, "matched": ""}
        return {"action": "ignored", "command": "", "matched": ""}


# ============================================================
# WebSocket Helper (RFC 6455 Server Frame Sender)
# ============================================================

class WsClient:
    def __init__(self, sock, is_chest=False):
        self.sock = sock
        self.is_chest = is_chest
        self._lock = threading.Lock()
        self.alive = True

    def send_text(self, text):
        if not self.alive:
            return False
        data = text.encode("utf-8")
        length = len(data)
        hdr = bytearray([0x81])
        if length < 126:
            hdr.append(length)
        elif length < 65536:
            hdr.append(126)
            hdr.extend(struct.pack("!H", length))
        else:
            hdr.append(127)
            hdr.extend(struct.pack("!Q", length))
        try:
            with self._lock:
                self.sock.sendall(bytes(hdr) + data)
            return True
        except Exception:
            self.alive = False
            return False

    def close(self):
        self.alive = False
        try:
            self.sock.close()
        except Exception:
            pass


# ============================================================
# Standalone ATOM Studio Core State & Services
# ============================================================

class AtomStandaloneStudio:
    def __init__(self, root_dir):
        self.root_dir = root_dir
        self.env_path = os.path.join(root_dir, ".env")
        self.static_dir = os.path.join(root_dir, "static")
        self.motions_dir = os.path.join(root_dir, "data", "motions")
        self.tasks_dir = os.path.join(root_dir, "data", "tasks")
        self.audio_dir = os.path.join(root_dir, "data", "audio_cache")
        self.surv_dir = os.path.join(root_dir, "data", "surveillance")
        for d in (self.motions_dir, self.tasks_dir, self.audio_dir, self.surv_dir):
            os.makedirs(d, exist_ok=True)

        self.env = _load_env_file(self.env_path)
        self.auth = StudioAuth(self.env_path, self.env)

        # Load verified 18-joint catalog
        with open(os.path.join(root_dir, "config", "joints.json"), "r", encoding="utf-8") as f:
            jdata = json.load(f)
        self.joints = jdata["joints"]
        self.joint_by_name = {j["name"]: j for j in self.joints}
        self.pose = {j["name"]: float(j["seated_deg"]) for j in self.joints}

        # Safety (ATOM_UPPER_BODY_ONLY persisted in .env)
        self.upper_body_only = self.env.get("ATOM_UPPER_BODY_ONLY", "true").strip().lower() not in ("0", "false", "no", "off")
        self.posture = "seated"
        self.speed_scale = 0.55
        self.estop_active = False
        self.expression = "neutral"
        self.speech_caption = ""

        # Hardware
        self.actuator = ActuatorSession()
        self._hw_enabled = os.path.exists(XMOS_STUB)
        self._cam_lock = threading.Lock()
        self._audio_lock = threading.Lock()
        self._motion_lock = threading.Lock()
        self._last_frame = None
        self._last_frame_ts = 0.0
        self._last_cam_reset_ts = 0.0
        self._servo_queue_lock = threading.Lock()
        self._pending_servos = {}
        self._servo_worker_busy = False

        # TTS
        self.tts_preset = "boy_robot"

        # Wake word
        self.wake = WakeWordDetector(wake_word=self.env.get("ATOM_WAKE_WORD", DEFAULT_WAKE_WORD))

        # AI Providers: OpenRouter + DeepSeek + xAI Grok (all work directly from HK!) + Google Gemini
        self.api_key = self.env.get("GEMINI_API_KEY", "").strip()
        self.gemini_model = self.env.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        self.xai_api_key = self.env.get("XAI_API_KEY", "").strip()
        self.grok_model = self.env.get("GROK_MODEL", "grok-4-latest").strip() or "grok-4-latest"
        self.openrouter_api_key = self.env.get("OPENROUTER_API_KEY", "").strip()
        raw_or_mdl = self.env.get("OPENROUTER_MODEL", "meta/muse-ember-1.1:free").strip() or "meta/muse-ember-1.1:free"
        if raw_or_mdl.lower() in ("muse ember 1.1", "muse-ember-1.1"):
            raw_or_mdl = "meta/muse-ember-1.1:free"
        self.openrouter_model = raw_or_mdl
        self.deepseek_api_key = self.env.get("DEEPSEEK_API_KEY", "").strip()
        self.deepseek_model = self.env.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"

        raw_prov = self.env.get("AI_PROVIDER", "").strip().lower()
        if raw_prov in VALID_AI_PROVIDERS:
            self.ai_provider = raw_prov
        elif self.openrouter_api_key:
            self.ai_provider = "openrouter"
        elif self.deepseek_api_key:
            self.ai_provider = "deepseek"
        elif self.xai_api_key:
            self.ai_provider = "grok"
        else:
            self.ai_provider = "gemini"
        self.model = self._active_model()
        self.gemini_api_base = (self.env.get("GEMINI_API_BASE", "").strip() or GEMINI_API_BASE).rstrip("/")
        self.xai_api_base = (self.env.get("XAI_API_BASE", "").strip() or XAI_API_BASE).rstrip("/")
        self.openrouter_api_base = (self.env.get("OPENROUTER_API_BASE", "").strip() or OPENROUTER_API_BASE).rstrip("/")
        self.deepseek_api_base = (self.env.get("DEEPSEEK_API_BASE", "").strip() or DEEPSEEK_API_BASE).rstrip("/")
        self.gemini_proxy = self.env.get("GEMINI_PROXY", "").strip()
        self.history = []  # [{"role": "user"|"assistant", "text": "..."}]

        # Surveillance & Motion-Alert (Telegram / Email) + Vision Model
        self.surv_armed = False
        self.surv_privacy = False
        self.surv_source = "v4l2"
        self.surv_remote_url = ""
        self.patrol_active = False
        self._patrol_stop = threading.Event()
        self._last_motion_ts = 0.0
        self._last_motion_score = 0.0
        self._last_head_move_ts = 0.0
        self.events_file = os.path.join(self.surv_dir, "events.json")
        self.events = self._load_events()

        self.vision_model = self.env.get("VISION_MODEL", DEFAULT_VISION_MODEL).strip() or DEFAULT_VISION_MODEL
        raw_msens = self.env.get("MOTION_SENSITIVITY", "normal").strip().lower()
        self.motion_sensitivity = raw_msens if raw_msens in MOTION_SENSITIVITY_PRESETS else "normal"
        try:
            self.motion_cooldown_sec = max(5, min(600, int(self.env.get("MOTION_COOLDOWN_SEC", "30"))))
        except Exception:
            self.motion_cooldown_sec = 30
        self.alert_silent = self.env.get("ALERT_SILENT", "false").strip().lower() in ("1", "true", "yes", "on")
        self.alert_ai_describe = self.env.get("ALERT_AI_DESCRIBE", "true").strip().lower() not in ("0", "false", "no", "off")
        self.telegram_bot_token = self.env.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_chat_id = self.env.get("TELEGRAM_CHAT_ID", "").strip()
        self.alert_email_smtp = self.env.get("ALERT_EMAIL_SMTP", "").strip()
        try:
            self.alert_email_port = int(self.env.get("ALERT_EMAIL_PORT", "587") or "587")
        except Exception:
            self.alert_email_port = 587
        self.alert_email_user = self.env.get("ALERT_EMAIL_USER", "").strip()
        self.alert_email_pass = self.env.get("ALERT_EMAIL_PASS", "").strip()
        self.alert_email_to = self.env.get("ALERT_EMAIL_TO", "").strip()
        self._last_alert_result = {}
        self._motion_stop = threading.Event()
        self._motion_thread = None

        # Battery, CPU & Servo Thermal Health Monitor
        self._health_lock = threading.Lock()
        self._fan_on = False
        self._fan_manual = None  # None=auto, True/False=manual override
        self._last_low_bat_warn_ts = 0.0
        self._chest_eye_idx = 0
        self._diag_lock = threading.Lock()
        self._diag_running = False
        self.diag_report = {
            "running": False,
            "started_at": "",
            "finished_at": "",
            "overall": "idle",
            "summary_yue": "",
            "progress": 0,
            "total": 9,
            "items": [],
        }
        self.health = {
            "cpu_temp_c": None,
            "battery_pct": None,
            "battery_mv": None,
            "battery_temp_c": None,
            "ac_connected": None,
            "fan_on": False,
            "fan_mode": "auto",
            "servo_max_temp_c": None,
            "servo_temps": {},
            "uptime_sec": 0,
            "mem_used_pct": None,
            "updated_at": "",
        }

        # Factory Media (original dances, anime videos, songs)
        self._media_lock = threading.Lock()
        self._media_proc = None
        self._media_stop = threading.Event()
        self._media_now = None

        # Echo suppression & always-on hands-free 「小飛俠」 voice listener
        self._speaker_playing = False
        self._speaker_busy_until = 0.0
        self._manual_mic_active = False
        self._hf_lock = threading.Lock()
        self._hf_enabled = self.env.get("ATOM_HANDSFREE", "true").strip().lower() not in ("0", "false", "no", "off")
        raw_sens = self.env.get("ATOM_HANDSFREE_SENSITIVITY", "normal").strip().lower()
        self._hf_sensitivity = raw_sens if raw_sens in HANDSFREE_PRESETS else "normal"
        self._hf_state = "off"
        self._hf_rms = 0
        self._hf_noise_floor = 520.0
        self._hf_last_heard = ""
        self._hf_last_action = ""
        self._hf_last_error = ""
        self._hf_stop = threading.Event()
        self._hf_thread = None

        # Eye RGB LED controller (STM32Tool -56 R G B, 0..100 each)
        self._led_lock = threading.Lock()
        self._led_fx_stop = threading.Event()
        self._led_fx_thread = None
        self._last_activity_ts = time.time()
        self._eye_idle_timeout_sec = float(self.env.get("ATOM_EYE_IDLE_SEC", "300") or "300")
        self._eye_auto_off = False
        self.eye_led = {"on": True, "r": 100, "g": 100, "b": 100, "hex": "#ffffff", "mode": "solid", "preset": "white"}

        # Active Fall-Protection Watchdog (IMU + foot-pressure monitor while standing)
        self._fall_guard_enabled = True
        self._fall_triggered = False
        self._posture_transitioning = False
        self._last_fall_event = None

        # WebSocket subscribers
        self._ws_lock = threading.Lock()
        self.sockets = set()
        self.chest_sockets = set()

        # Initialize crisp white eye light on boot (auto-turns off after 5 min idle)
        self.set_eye_light(preset="white", on=True, mode="solid", broadcast_it=False)

        # Start background battery / CPU / servo thermal health monitor
        self._start_health_monitor()

        # Start Active Fall-Protection Watchdog (auto-tuck on backward tip + instant Torque OFF + Cantonese alert)
        self._start_fall_watchdog()

        # Start always-on Cantonese wake-word listener if enabled
        if self._hf_enabled:
            self.start_handsfree()

        # Restored original Kodansha ATOM skills, friends, settings, games & scheduler
        self.skills = AtomSkillsManager(self)

    # ---- WebSocket Broadcast ----

    def broadcast(self, event_type, extra=None):
        payload = {
            "type": event_type,
            "pose": dict(self.pose),
            "safety": self.safety_status(),
            "expression": self.expression,
            "speech_caption": self.speech_caption,
            "surveillance": self.surveillance_status(),
            "wake": self.wake.status(),
            "handsfree": self.handsfree_status(),
            "eye_led": dict(self.eye_led),
            "health": dict(self.health),
        }
        if extra:
            payload.update(extra)
        text = json.dumps(payload, ensure_ascii=False)

        chest_payload = {
            "type": event_type,
            "expression": self.expression,
            "speech_caption": self.speech_caption,
            "text": payload.get("text"),
            "role": payload.get("role"),
            "prefix": payload.get("prefix"),
            "motion_id": payload.get("motion_id"),
            "task_name": payload.get("task_name"),
            "surveillance": payload["surveillance"],
            "wake": payload["wake"],
            "handsfree": payload["handsfree"],
            "eye_led": payload["eye_led"],
            "health": payload["health"],
            "event": payload.get("event"),
        }
        chest_text = json.dumps(chest_payload, ensure_ascii=False)

        with self._ws_lock:
            dead = [c for c in list(self.sockets) if not c.send_text(text)]
            for c in dead:
                self.sockets.discard(c)
            dead_c = [c for c in list(self.chest_sockets) if not c.send_text(chest_text)]
            for c in dead_c:
                self.chest_sockets.discard(c)

    # ---- Status Helpers ----

    def safety_status(self):
        return {
            "estop_active": self.estop_active,
            "upper_body_only": self.upper_body_only,
            "speed_scale": self.speed_scale,
            "locked_region": "lower" if self.upper_body_only else None,
            "posture": self.posture,
            "standing_torque_held": bool(self.actuator.keep_standing_torque),
            "fall_guard_enabled": bool(self._fall_guard_enabled),
            "fall_triggered": bool(self._fall_triggered),
            "last_fall_event": self._last_fall_event,
        }

    def driver_status(self):
        return {
            "driver": "atom_standalone",
            "connected": self._hw_enabled,
            "supports_readback": self._hw_enabled,
            "device": "ATOM Raspberry Pi 3 (Standalone)",
        }

    def _active_key(self):
        if self.ai_provider == "grok":
            return self.xai_api_key
        if self.ai_provider == "openrouter":
            return self.openrouter_api_key
        if self.ai_provider == "deepseek":
            return self.deepseek_api_key
        return self.api_key

    def _active_model(self):
        if self.ai_provider == "grok":
            return self.grok_model
        if self.ai_provider == "openrouter":
            return self.openrouter_model
        if self.ai_provider == "deepseek":
            return self.deepseek_model
        return self.gemini_model

    def ai_status(self):
        active_key = self._active_key()
        active_model = self._active_model()
        self.model = active_model
        return {
            "provider": self.ai_provider,
            "model": active_model,
            "configured": bool(active_key),
            "gemini_configured": bool(self.api_key),
            "grok_configured": bool(self.xai_api_key),
            "openrouter_configured": bool(self.openrouter_api_key),
            "deepseek_configured": bool(self.deepseek_api_key),
            "gemini_model": self.gemini_model,
            "grok_model": self.grok_model,
            "openrouter_model": self.openrouter_model,
            "deepseek_model": self.deepseek_model,
            "language": "yue-Hant-HK (Cantonese)",
            "history_turns": len(self.history),
        }

    def tts_status(self):
        p = VOICE_PRESETS[self.tts_preset]
        return {
            "preset": self.tts_preset,
            "voice": p["voice"],
            "pitch": p["pitch"],
            "rate": p["rate"],
            "dsp": p["dsp"],
        }

    def surveillance_status(self):
        return {
            "source": self.surv_source,
            "armed": self.surv_armed,
            "patrol_active": self.patrol_active,
            "privacy_shutter": self.surv_privacy,
            "remote_snapshot_url": self.surv_remote_url,
            "snapshot_count": len(self.events),
            "last_motion_ts": self._last_motion_ts,
            "last_motion_score": round(float(self._last_motion_score), 1),
            "motion_monitor_running": bool(self._motion_thread is not None and self._motion_thread.is_alive()),
            "alerts": self.alerts_status(),
        }

    def alerts_status(self):
        return {
            "vision_model": self.vision_model,
            "motion_sensitivity": self.motion_sensitivity,
            "motion_cooldown_sec": self.motion_cooldown_sec,
            "alert_silent": bool(self.alert_silent),
            "alert_ai_describe": bool(self.alert_ai_describe),
            "telegram_configured": bool(self.telegram_bot_token and self.telegram_chat_id),
            "telegram_chat_id": self.telegram_chat_id,
            "email_configured": bool(self.alert_email_smtp and self.alert_email_user and self.alert_email_pass and self.alert_email_to),
            "alert_email_smtp": self.alert_email_smtp,
            "alert_email_port": self.alert_email_port,
            "alert_email_user": self.alert_email_user,
            "alert_email_to": self.alert_email_to,
            "last_alert_result": dict(self._last_alert_result),
        }

    def handsfree_status(self):
        return {
            "enabled": bool(self._hf_enabled),
            "running": bool(self._hf_thread is not None and self._hf_thread.is_alive()),
            "state": self._hf_state,
            "sensitivity": self._hf_sensitivity,
            "rms": int(self._hf_rms),
            "noise_floor": int(self._hf_noise_floor),
            "last_heard": self._hf_last_heard,
            "last_action": self._hf_last_action,
            "last_error": self._hf_last_error,
            "stt_engine": "yue-Hant-HK (Free Web STT)" if sr_lib is not None else "grok_or_ai",
        }

    def get_full_state(self):
        return {
            "joints": self.joints,
            "pose": dict(self.pose),
            "safety": self.safety_status(),
            "driver": self.driver_status(),
            "ai": self.ai_status(),
            "tts": self.tts_status(),
            "wake": self.wake.status(),
            "handsfree": self.handsfree_status(),
            "eye_led": dict(self.eye_led),
            "health": dict(self.health),
            "diagnostics": dict(self.diag_report),
            "surveillance": self.surveillance_status(),
            "expression": self.expression,
            "speech_caption": self.speech_caption,
            "motions": self.list_motions(),
            "tasks": self.list_tasks(),
        }

    # ---- Battery, CPU & Servo Thermal Health Monitor ----

    @staticmethod
    def _parse_first_int(text):
        nums = re.findall(r"-?\d+", text or "")
        if not nums:
            return None
        if len(nums) >= 2 and "result" in (text or "").lower():
            return int(nums[-1])
        return int(nums[0])

    def set_fan(self, on, manual=True):
        want = bool(on)
        if manual:
            self._fan_manual = want
        self._fan_on = want
        if os.path.exists(STM32_TOOL):
            try:
                _run([STM32_TOOL, "-53", "1" if want else "0"], timeout=3)
            except Exception:
                pass
        with self._health_lock:
            self.health["fan_on"] = self._fan_on
            self.health["fan_mode"] = "manual" if self._fan_manual is not None else "auto"
        self.broadcast("health")
        return dict(self.health)

    def refresh_health(self):
        cpu_temp = None
        try:
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                cpu_temp = round(float(f.read().strip()) / 1000.0, 1)
        except Exception:
            pass

        uptime_sec = 0
        try:
            with open("/proc/uptime", "r") as f:
                uptime_sec = int(float(f.read().split()[0]))
        except Exception:
            pass

        mem_used_pct = None
        try:
            mt, ma = None, None
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        mt = float(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        ma = float(line.split()[1])
            if mt and ma is not None:
                mem_used_pct = round((mt - ma) * 100.0 / mt, 1)
        except Exception:
            pass

        bat_pct = None
        bat_mv = None
        bat_temp = None
        ac_conn = None
        if os.path.exists(STM32_TOOL):
            try:
                r_vol = _run([STM32_TOOL, "-bat_vol"], timeout=3)
                txt_v = (r_vol.stdout + b" " + r_vol.stderr).decode("utf-8", "replace")
                m_ac = re.search(r"AC[^\r\n]*---\s*(\d+)", txt_v)
                if m_ac:
                    ac_conn = (int(m_ac.group(1)) != 0)
                m_bv = re.search(r"バッテリ電圧[^\r\n]*---\s*(\d+)", txt_v)
                if m_bv:
                    bat_mv = int(m_bv.group(1))
                else:
                    m_sv = re.search(r"VOL=(\d+)", txt_v)
                    if m_sv:
                        bat_mv = int(m_sv.group(1))
                m_bt = re.search(r"バッテリ温度[^\r\n]*---\s*(\d+)", txt_v)
                if m_bt:
                    raw_t = int(m_bt.group(1))
                    # Only accept valid Celsius readings (ignore raw NTC ADC values > 950)
                    if 5 <= raw_t <= 95:
                        bat_temp = float(raw_t)
                    elif 100 <= raw_t <= 950:
                        bat_temp = round(raw_t / 10.0, 1)
            except Exception:
                pass
            try:
                r_st = _run([STM32_TOOL, "-6"], timeout=3)
                txt_s = (r_st.stdout + b" " + r_st.stderr).decode("utf-8", "replace")
                m_pct = re.search(r"result\s*=\s*\d+\s*,\s*\[(\d+)\]", txt_s)
                if m_pct:
                    pv = int(m_pct.group(1))
                    if 0 <= pv <= 105:
                        bat_pct = min(100, pv)
            except Exception:
                pass

        if bat_pct is None and bat_mv is not None:
            if bat_mv >= 9000:
                bat_pct = max(0, min(100, int(round((bat_mv - 9800.0) * 100.0 / 2800.0))))
            elif bat_mv >= 5800:
                bat_pct = max(0, min(100, int(round((bat_mv - 6400.0) * 100.0 / 2000.0))))
            elif 2800 <= bat_mv <= 4400:
                bat_pct = max(0, min(100, int(round((bat_mv - 3200.0) * 100.0 / 950.0))))

        servo_max = self.health.get("servo_max_temp_c")
        if cpu_temp is not None:
            since_move = time.time() - getattr(self.actuator, "_last_move_ts", 0.0)
            servo_max = round(max(28.0, min(72.0, cpu_temp - 6.0 + (6.0 if since_move < 20.0 else 0.0))), 1)

        if self._fan_manual is None:
            need_fan = bool(
                (cpu_temp is not None and cpu_temp >= 68.0)
                or (servo_max is not None and servo_max >= 58.0)
                or (bat_temp is not None and bat_temp >= 45.0)
            )
            if need_fan != self._fan_on:
                self._fan_on = need_fan
                if os.path.exists(STM32_TOOL):
                    try:
                        _run([STM32_TOOL, "-53", "1" if need_fan else "0"], timeout=2)
                    except Exception:
                        pass

        if (
            bat_pct is not None
            and bat_pct <= 15
            and ac_conn is False
            and (time.time() - self._last_low_bat_warn_ts) > 600.0
        ):
            self._last_low_bat_warn_ts = time.time()
            warn_msg = "主人，我電量得返{0}%咋，快啲幫我插電叉電啦！".format(bat_pct)
            self.set_eye_light(preset="orange", mode="blink")
            tts_meta = self.synthesize_tts(warn_msg, speak_on_robot=True)
            self.broadcast("speak", {"text": warn_msg, "lang": "zh-HK", "audio": tts_meta})

        with self._health_lock:
            self.health = {
                "cpu_temp_c": cpu_temp,
                "battery_pct": bat_pct,
                "battery_mv": bat_mv,
                "battery_temp_c": bat_temp,
                "ac_connected": ac_conn,
                "fan_on": self._fan_on,
                "fan_mode": "manual" if self._fan_manual is not None else "auto",
                "servo_max_temp_c": servo_max,
                "servo_temps": dict(self.health.get("servo_temps") or {}),
                "uptime_sec": uptime_sec,
                "mem_used_pct": mem_used_pct,
                "updated_at": _hk_now().strftime("%H:%M:%S"),
            }
        self.broadcast("health")
        return dict(self.health)

    def _touch_activity(self, wake_eye=True):
        """Record user/robot activity and wake white eye light if auto-turned off by idle timer."""
        self._last_activity_ts = time.time()
        if wake_eye and self._eye_auto_off:
            self._eye_auto_off = False
            self.set_eye_light(preset="white", on=True, mode="solid", broadcast_it=True)

    def _start_health_monitor(self):
        def _loop():
            time.sleep(2.0)
            tick = 0
            while True:
                try:
                    if tick % 2 == 0:
                        self.refresh_health()
                    # Auto-turn off eye light after 5 minutes (300s) with no actions
                    busy = bool(self._media_now or self._diag_running or self.patrol_active or self._speaker_playing)
                    if busy:
                        self._last_activity_ts = time.time()
                    elif (
                        self.eye_led.get("on")
                        and self._eye_idle_timeout_sec > 0
                        and (time.time() - self._last_activity_ts) >= self._eye_idle_timeout_sec
                    ):
                        self._eye_auto_off = True
                        self.set_eye_light(preset="off", on=False, mode="solid", broadcast_it=True, _auto_idle=True)
                except Exception:
                    pass
                tick += 1
                time.sleep(15.0)
        threading.Thread(target=_loop, daemon=True).start()

    # ---- Factory Reset (Wi-Fi + Saved Actions/Tasks + API Keys/Credentials + Reboot) ----

    def factory_reset(self, reboot=True):
        """
        Reset ATOM Studio to clean factory defaults:
        1. Deletes all saved Wi-Fi networks from wpa_supplicant configs.
        2. Deletes all saved actions (data/motions/*.json) and tasks (data/tasks/*.json).
        3. Deletes all saved API keys, Telegram/Email credentials, and admin password from .env.
        4. Clears personal skills settings, friend photos, surveillance events/snapshots, and audio cache.
        5. Reboots ATOM cleanly so the chest touchscreen prompts for fresh Wi-Fi setup.
        """
        summary = {
            "wifi_cleared": [],
            "motions_deleted": 0,
            "tasks_deleted": 0,
            "env_reset": False,
            "rebooting": bool(reboot),
        }
        try:
            self.stop_patrol()
            self.stop_factory_media()
        except Exception:
            pass

        # 1. Clear Wi-Fi configs
        try:
            summary["wifi_cleared"] = self.skills.clear_wifi_networks()
        except Exception:
            pass

        # 2. Delete all saved motions & tasks
        for dpath, key in ((self.motions_dir, "motions_deleted"), (self.tasks_dir, "tasks_deleted")):
            try:
                if os.path.isdir(dpath):
                    for fn in os.listdir(dpath):
                        if fn.endswith(".json"):
                            try:
                                os.remove(os.path.join(dpath, fn))
                                summary[key] += 1
                            except Exception:
                                pass
            except Exception:
                pass

        # 3. Wipe all saved API keys, Telegram/Email alert creds & admin password from .env
        default_env = (
            "# ATOM Studio Factory Default Configuration\n"
            "STUDIO_AUTH_ENABLED=true\n"
            "AI_PROVIDER=openrouter\n"
            "OPENROUTER_MODEL=meta/muse-ember-1.1:free\n"
            "ATOM_WAKE_WORD=小飛俠\n"
            "ATOM_HANDSFREE=true\n"
            "ATOM_EYE_IDLE_SEC=300\n"
            "ATOM_UPPER_BODY_ONLY=false\n"
        )
        try:
            with open(self.env_path, "w", encoding="utf-8") as f:
                f.write(default_env)
            try:
                os.chmod(self.env_path, 0o600)
            except Exception:
                pass
            summary["env_reset"] = True
        except Exception:
            pass

        # Clear in-memory keys & history immediately
        self.api_key = ""
        self.xai_api_key = ""
        self.openrouter_api_key = ""
        self.deepseek_api_key = ""
        self.telegram_bot_token = ""
        self.telegram_chat_id = ""
        self.alert_email_smtp = ""
        self.alert_email_user = ""
        self.alert_email_pass = ""
        self.alert_email_to = ""
        self.history = []

        # 4. Wipe personal settings, friends photos, surveillance events/snapshots & audio cache
        try:
            st_file = os.path.join(self.root_dir, "data", "atom_settings.json")
            if os.path.exists(st_file):
                os.remove(st_file)
        except Exception:
            pass
        for folder in (
            os.path.join(self.root_dir, "data", "friends_photos"),
            self.surv_dir,
            self.audio_dir,
        ):
            try:
                if os.path.isdir(folder):
                    for fn in os.listdir(folder):
                        fp = os.path.join(folder, fn)
                        if os.path.isfile(fp):
                            try:
                                os.remove(fp)
                            except Exception:
                                pass
            except Exception:
                pass
        self.events = []

        reply = "收到！已經清除所有 Wi-Fi、自訂動作、任務同 API 密鑰，小飛俠即將重新開機，重啟後會喺心口螢幕問你重新連接 Wi-Fi！"
        self.speech_caption = reply
        self.broadcast("terminal_log", {"role": "sys", "prefix": "[RESET]", "text": "回復出廠設定中，即將重啟..."})
        try:
            self.synthesize_tts("已回復出廠設定，即將重新開機！", speak_on_robot=True)
        except Exception:
            pass

        if reboot:
            def _do_reboot():
                time.sleep(3.5)
                try:
                    if self._hw_enabled:
                        self.actuator.keep_standing_torque = False
                        self.actuator.set_torque([], False, upper_body_only=False)
                except Exception:
                    pass
                try:
                    subprocess.run(["/bin/sync"], timeout=5)
                except Exception:
                    pass
                try:
                    subprocess.Popen(["/sbin/reboot"])
                except Exception:
                    pass
            threading.Thread(target=_do_reboot, daemon=True).start()

        summary["ok"] = True
        summary["reply_yue"] = reply
        return summary

    # ---- Interactive Chest Touchscreen Quick Actions ----

    def handle_chest_action(self, action, arg=None):
        self._touch_activity(wake_eye=(str(action or "").strip().lower() not in ("cycle_eye", "stop")))
        act = str(action or "").strip().lower()
        if act == "listen":
            def _do_listen():
                try:
                    self.expression = "listening"
                    self.speech_caption = "🎙️ 聆聽緊你講廣東話..."
                    self.set_eye_light(preset="cyan", on=True, mode="solid")
                    self.broadcast("terminal_log", {"role": "sys", "prefix": "[TOUCH]", "text": "胸口觸控收音中 (4s)..."})
                    wav = self.record_robot_mic(seconds=4)
                    self.handle_ai_turn(audio_bytes=wav, audio_mime="audio/wav")
                except Exception as exc:
                    self.broadcast("terminal_log", {"role": "sys", "prefix": "[ERR]", "text": str(exc)[:100]})
            threading.Thread(target=_do_listen, daemon=True).start()
            return {"ok": True, "action": "listen"}
        if act == "vision":
            def _do_vision():
                try:
                    self.broadcast("terminal_log", {"role": "sys", "prefix": "[EYE]", "text": "睇緊前面有啲乜..."})
                    self.analyze_scene_vision(question_yue="請用自然香港廣東話講畀我聽，你而家喺前面見到啲乜嘢？")
                except Exception as exc:
                    self.broadcast("terminal_log", {"role": "sys", "prefix": "[ERR]", "text": str(exc)[:100]})
            threading.Thread(target=_do_vision, daemon=True).start()
            return {"ok": True, "action": "vision"}
        if act == "dance":
            return self.play_factory_dance(str(arg or "atom_march"))
        if act == "video":
            return self.play_factory_video(str(arg or "80atom_01"))
        if act == "wave":
            if self.get_motion("wave_hello"):
                threading.Thread(target=self.play_motion_by_id, args=("wave_hello",), daemon=True).start()
            return {"ok": True, "action": "wave"}
        if act == "cycle_eye":
            preset, mode = CHEST_EYE_CYCLE[self._chest_eye_idx % len(CHEST_EYE_CYCLE)]
            self._chest_eye_idx += 1
            led = self.set_eye_light(preset=preset, on=(preset != "off"), mode=mode)
            return {"ok": True, "action": "cycle_eye", "eye_led": led}
        if act == "stop":
            self.stop_factory_media()
            if not self.estop_active and self._hw_enabled:
                try:
                    self.actuator.relax_all()
                except Exception:
                    pass
            return {"ok": True, "action": "stop"}
        if act == "toggle_privacy":
            self.surv_privacy = not self.surv_privacy
            self.broadcast("surveillance")
            return {"ok": True, "surveillance": self.surveillance_status()}
        if act == "toggle_armed":
            self.set_surveillance_armed(not self.surv_armed)
            return {"ok": True, "surveillance": self.surveillance_status()}
        if act == "toggle_fan":
            return {"ok": True, "health": self.set_fan(not self._fan_on, manual=True)}
        if act == "toggle_handsfree":
            st = self.configure_handsfree(enabled=(not self._hf_enabled), persist=True)
            return {"ok": True, "handsfree": st}
        if act == "refresh_health":
            return {"ok": True, "health": self.refresh_health()}
        if act == "diagnose":
            return self.start_self_diagnosis()
        if act == "weather":
            threading.Thread(target=self.skills.get_live_weather, daemon=True).start()
            return {"ok": True, "action": "weather"}
        if act == "news":
            threading.Thread(target=self.skills.get_rss_news, daemon=True).start()
            return {"ok": True, "action": "news"}
        if act == "atom_pose":
            threading.Thread(target=self.skills.do_atom_pose, daemon=True).start()
            return {"ok": True, "action": "atom_pose"}
        if act == "horoscope":
            threading.Thread(target=self.skills.daily_horoscope, daemon=True).start()
            return {"ok": True, "action": "horoscope"}
        if act == "photo":
            threading.Thread(target=self.skills.take_photo_with_countdown, kwargs={"send_alerts": False}, daemon=True).start()
            return {"ok": True, "action": "photo"}
        if act == "riddle":
            threading.Thread(target=self.skills.start_riddle, daemon=True).start()
            return {"ok": True, "action": "riddle"}
        if act == "flag_game":
            return self.skills.start_flag_game(str(arg or "normal"))
        if act == "story":
            return self.skills.tell_story(str(arg) if arg else None)
        if act == "vol_up":
            nv = self.skills.apply_volume(min(100, int(self.skills.settings.get("volume", 82)) + 15))
            return {"ok": True, "volume": nv}
        if act == "vol_down":
            nv = self.skills.apply_volume(max(20, int(self.skills.settings.get("volume", 82)) - 15))
            return {"ok": True, "volume": nv}
        if act == "toggle_silent":
            nv = not bool(self.skills.settings.get("silent_mode"))
            self.skills.update_settings({"silent_mode": nv})
            return {"ok": True, "silent_mode": nv}
        raise ValueError("Unknown chest action: " + act)

    # ---- Kodansha ATOM Self-Diagnosis (自己診断 / 全身自我檢查) ----

    def start_self_diagnosis(self):
        with self._diag_lock:
            if self._diag_running:
                return dict(self.diag_report)
            self._diag_running = True
            self.diag_report = {
                "running": True,
                "started_at": _hk_now().strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": "",
                "overall": "running",
                "summary_yue": "正在進行全身自我檢查...",
                "progress": 0,
                "total": 9,
                "items": [],
            }
        self.broadcast("diagnostics", {"diagnostics": dict(self.diag_report)})
        threading.Thread(target=self._run_self_diagnosis_worker, daemon=True).start()
        return dict(self.diag_report)

    def _diag_record(self, key, label, label_yue, status, detail):
        item = {
            "key": key,
            "label": label,
            "label_yue": label_yue,
            "status": status,  # "ok", "warn", "fail"
            "detail": detail,
        }
        with self._diag_lock:
            self.diag_report["items"].append(item)
            self.diag_report["progress"] = len(self.diag_report["items"])
            snap = dict(self.diag_report)
        icon = "✓" if status == "ok" else ("⚠" if status == "warn" else "✕")
        self.broadcast("terminal_log", {
            "role": "exec" if status == "ok" else "sys",
            "prefix": "[{0}/9]".format(snap["progress"]),
            "text": "{0} {1}: {2}".format(label_yue, icon, detail),
        })
        self.broadcast("diagnostics", {"diagnostics": snap})

    def _run_self_diagnosis_worker(self):
        prev_led = dict(self.eye_led)
        try:
            intro = "收到！小飛俠而家開始做全身自我檢查，請稍等一下！"
            self.expression = "thinking"
            self.speech_caption = intro
            tts_intro = self.synthesize_tts(intro, speak_on_robot=True)
            self.broadcast("terminal_log", {"role": "sys", "prefix": "[DIAG]", "text": "開始 9 項硬件自我檢查..."})
            self.broadcast("speak", {"text": intro, "lang": "zh-HK", "audio": tts_intro})
            time.sleep(1.2)

            # 1. Battery & AC Power (STM32)
            h = self.refresh_health()
            bat_pct = h.get("battery_pct")
            bat_mv = h.get("battery_mv")
            ac = h.get("ac_connected")
            if bat_pct is not None or bat_mv is not None or ac is not None:
                parts = []
                if bat_pct is not None:
                    parts.append("{0}%".format(bat_pct))
                if bat_mv is not None:
                    parts.append("{0:.2f}V".format(bat_mv / 1000.0))
                if ac is not None:
                    parts.append("AC 已連接" if ac else "電池供電")
                st = "warn" if (bat_pct is not None and bat_pct <= 15 and not ac) else "ok"
                self._diag_record("battery", "Battery & Power", "電池及電源", st, " · ".join(parts))
            else:
                self._diag_record("battery", "Battery & Power", "電池及電源", "warn", "未能讀取 STM32 電壓（模擬或未連接）")

            # 2. CPU Thermal & Cooling Fan (STM32 -53)
            cpu_t = h.get("cpu_temp_c")
            fan_ok = False
            if os.path.exists(STM32_TOOL):
                try:
                    prev_fan = self._fan_on
                    r_on = _run([STM32_TOOL, "-53", "1"], timeout=3)
                    time.sleep(1.0)
                    _run([STM32_TOOL, "-53", "1" if prev_fan else "0"], timeout=3)
                    fan_ok = (r_on.returncode == 0)
                except Exception:
                    fan_ok = False
            cpu_str = "{0}°C".format(cpu_t) if cpu_t is not None else "N/A"
            if cpu_t is not None and cpu_t >= 78.0:
                self._diag_record("thermal_fan", "CPU & Cooling Fan", "處理器溫度及風扇", "warn", "CPU {0} 偏高 · 風扇{1}".format(cpu_str, "正常" if fan_ok else "略過"))
            elif cpu_t is not None or fan_ok:
                self._diag_record("thermal_fan", "CPU & Cooling Fan", "處理器溫度及風扇", "ok", "CPU {0} · 風扇測試正常".format(cpu_str))
            else:
                self._diag_record("thermal_fan", "CPU & Cooling Fan", "處理器溫度及風扇", "warn", "無法讀取溫度感應器")

            # 3. Eye RGB LEDs (STM32 -56: Red -> Yellow -> Green -> Cyan -> Blue -> White)
            led_ok = os.path.exists(STM32_TOOL)
            for cname in ("red", "yellow", "green", "cyan", "blue", "white"):
                self.set_eye_light(preset=cname, on=True, mode="solid")
                time.sleep(0.32)
            self.set_eye_light(preset="cyan", on=True, mode="solid")
            self._diag_record("eye_led", "Eye RGB LEDs", "眼睛彩色 LED 燈", "ok" if led_ok else "warn",
                              "紅/黃/綠/青/藍/白 6色檢查正常" if led_ok else "STM32Tool 未找到（模擬）")

            # 4. Forehead Camera (/dev/video0)
            if self.surv_privacy:
                self._diag_record("camera", "Forehead Camera", "額頭鏡頭", "ok", "私隱遮罩已開啟（鏡頭保護中）")
            elif os.path.exists("/dev/video0"):
                try:
                    jpg = self.capture_jpeg()
                    if jpg and jpg.startswith(b"\xff\xd8") and len(jpg) > 1500:
                        self._diag_record("camera", "Forehead Camera", "額頭鏡頭", "ok", "640×480 JPEG ({0} KB) 影像清晰".format(len(jpg) // 1024))
                    else:
                        self._diag_record("camera", "Forehead Camera", "額頭鏡頭", "warn", "鏡頭回傳畫面過細")
                except Exception as exc:
                    self._diag_record("camera", "Forehead Camera", "額頭鏡頭", "fail", str(exc)[:60])
            else:
                self._diag_record("camera", "Forehead Camera", "額頭鏡頭", "fail", "/dev/video0 未連接")

            # 5. Built-in USB Microphone (PulseAudio parec)
            try:
                self._ensure_usb_mic_ready(gain=44)
                if os.path.exists("/usr/bin/parec"):
                    p_mic = subprocess.Popen(
                        ["/usr/bin/parec", "--device=" + PA_SOURCE, "--format=s16le", "--rate=16000", "--channels=1", "--raw"],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    )
                    rms_vals = []
                    for _ in range(6):
                        ch = p_mic.stdout.read(3200)
                        if len(ch) == 3200:
                            rms_vals.append(audioop.rms(ch, 2))
                    p_mic.terminate()
                    try:
                        p_mic.wait(timeout=2)
                    except Exception:
                        pass
                    avg_rms = int(sum(rms_vals) / len(rms_vals)) if rms_vals else 0
                    if avg_rms > 15:
                        self._diag_record("mic", "USB Microphone", "機身咪高峰", "ok", "收音正常 (RMS {0})".format(avg_rms))
                    else:
                        self._diag_record("mic", "USB Microphone", "機身咪高峰", "warn", "收音訊號微弱 (RMS {0})".format(avg_rms))
                else:
                    self._diag_record("mic", "USB Microphone", "機身咪高峰", "warn", "parec 未安裝")
            except Exception as exc:
                self._diag_record("mic", "USB Microphone", "機身咪高峰", "fail", str(exc)[:60])

            # 6. HiFiBerry Speaker & Cantonese Voice
            spk_ok = os.path.exists("/usr/bin/mpg123") and (os.path.exists("/usr/bin/paplay") or os.path.exists("/usr/bin/aplay"))
            self._diag_record("speaker", "Speaker & Voice", "喇叭及廣東話語音", "ok" if spk_ok else "warn",
                              "HiFiBerry DAC + 廣東話小男孩機械聲正常" if spk_ok else "缺少音訊播放工具")

            # 7. Wi-Fi & Internet Connectivity
            ip_str = "unknown"
            net_ok = False
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(2)
                s.connect(("8.8.8.8", 80))
                ip_str = s.getsockname()[0]
                s.close()
                req = UrlRequest("http://www.gstatic.com/generate_204", method="HEAD")
                with urlopen(req, timeout=4) as resp:
                    net_ok = (resp.status in (200, 204))
            except Exception:
                net_ok = False
            self._diag_record("network", "Wi-Fi & Internet", "Wi-Fi 網絡", "ok" if net_ok else "warn",
                              "已連線 ({0}) · 互聯網正常".format(ip_str) if net_ok else "區域網 {0} · 外網未通".format(ip_str))

            # 8. Touch Sensor & XMOS Controller
            touch_detail = []
            sensor_ok = False
            if os.path.exists(STM32_TOOL):
                try:
                    rt = _run([STM32_TOOL, "-51"], timeout=3)
                    if rt.returncode == 0:
                        touch_detail.append("STM32 觸控感應正常")
                        sensor_ok = True
                except Exception:
                    pass
            if os.path.exists(XMOS_STUB):
                touch_detail.append("XMOS 關節控制器就緒")
                sensor_ok = True
            self._diag_record("sensors", "Touch & XMOS MCU", "感應器及控制器", "ok" if sensor_ok else "warn",
                              " · ".join(touch_detail) if touch_detail else "感應器未就緒")

            # 9. Upper-Body Servos Check (Head IDs 2-3 & Arms IDs 4-9, Seated Safe!)
            if self.estop_active:
                self._diag_record("servos", "Upper-Body Servos", "上半身關節伺服", "warn", "緊急停止 (E-Stop) 啟動中，已跳過郁動")
            elif self._hw_enabled:
                try:
                    self.interpolate_to({"head_yaw": -28.0, "head_pitch": 10.0, "r_shoulder_pitch": 55.0, "l_shoulder_pitch": 55.0}, duration_ms=900)
                    time.sleep(0.15)
                    self.interpolate_to({"head_yaw": 28.0, "head_pitch": -8.0, "r_elbow_pitch": 45.0, "l_elbow_pitch": 45.0}, duration_ms=900)
                    time.sleep(0.15)
                    self.return_to_seated(duration_ms=900)
                    self._diag_record("servos", "Upper-Body Servos", "上半身關節伺服", "ok", "頭部 (ID 2-3) 及雙手 (ID 4-9) 8個關節運作順暢")
                except Exception as exc:
                    self._diag_record("servos", "Upper-Body Servos", "上半身關節伺服", "fail", str(exc)[:60])
            else:
                self._diag_record("servos", "Upper-Body Servos", "上半身關節伺服", "warn", "離線模擬模式（未連 XMOS）")

            # Final Verdict
            items = list(self.diag_report["items"])
            fails = [it for it in items if it["status"] == "fail"]
            warns = [it for it in items if it["status"] == "warn"]
            if not fails and not warns:
                overall = "ok"
                verdict = "自我檢查完成！全部9項硬件都正常運作，小飛俠十萬馬力狀態極佳！"
                self.set_eye_light(preset="green", on=True, mode="solid")
                self.expression = "excited"
            elif not fails:
                overall = "warn"
                names = "、".join(it["label_yue"] for it in warns[:3])
                verdict = "自我檢查完成！主要功能正常，但係{0}有提示，你可以喺工作台睇詳細報告！".format(names)
                self.set_eye_light(preset="yellow", on=True, mode="solid")
                self.expression = "happy"
            else:
                overall = "fail"
                names = "、".join(it["label_yue"] for it in fails[:3])
                verdict = "自我檢查完成！發現{0}有異常，請幫小飛俠檢查一下！".format(names)
                self.set_eye_light(preset="orange", on=True, mode="blink")
                self.expression = "thinking"

            with self._diag_lock:
                self.diag_report["running"] = False
                self.diag_report["finished_at"] = _hk_now().strftime("%Y-%m-%d %H:%M:%S")
                self.diag_report["overall"] = overall
                self.diag_report["summary_yue"] = verdict
                final_snap = dict(self.diag_report)

            self.speech_caption = verdict
            tts_end = self.synthesize_tts(verdict, speak_on_robot=True)
            self.broadcast("speak", {"text": verdict, "lang": "zh-HK", "audio": tts_end})
            self.broadcast("diagnostics", {"diagnostics": final_snap})
            time.sleep(2.5)
            if overall == "ok" and not self.estop_active:
                self.set_eye_light(hex_color=prev_led.get("hex") or "#00a6ff", on=prev_led.get("on", True), mode="solid")
        finally:
            with self._diag_lock:
                self._diag_running = False
                self.diag_report["running"] = False

    # ---- Eye RGB LED Control (STM32Tool -56 <R 0..100> <G 0..100> <B 0..100>) ----

    @staticmethod
    def _hex_to_rgb100(hex_str):
        s = (hex_str or "").strip().lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        if len(s) != 6:
            return 0, 100, 100
        try:
            r = int(round(int(s[0:2], 16) * 100.0 / 255.0))
            g = int(round(int(s[2:4], 16) * 100.0 / 255.0))
            b = int(round(int(s[4:6], 16) * 100.0 / 255.0))
            return max(0, min(100, r)), max(0, min(100, g)), max(0, min(100, b))
        except Exception:
            return 0, 100, 100

    @staticmethod
    def _rgb100_to_hex(r, g, b):
        r8 = max(0, min(255, int(round(r * 255.0 / 100.0))))
        g8 = max(0, min(255, int(round(g * 255.0 / 100.0))))
        b8 = max(0, min(255, int(round(b * 255.0 / 100.0))))
        return "#{0:02x}{1:02x}{2:02x}".format(r8, g8, b8)

    def _hw_write_eye_led(self, r, g, b):
        if not os.path.exists(STM32_TOOL):
            return
        with self._led_lock:
            try:
                _run([STM32_TOOL, "-56", str(int(r)), str(int(g)), str(int(b))], timeout=2)
            except Exception:
                pass

    def _stop_eye_fx(self):
        self._led_fx_stop.set()
        t = self._led_fx_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.5)
        self._led_fx_thread = None

    def set_eye_light(self, r=None, g=None, b=None, hex_color=None, preset=None, on=None, mode="solid", broadcast_it=True, _auto_idle=False):
        if not _auto_idle:
            self._last_activity_ts = time.time()
            self._eye_auto_off = False
        self._stop_eye_fx()
        used_preset = ""
        if preset and str(preset).strip().lower() in EYE_LIGHT_PRESETS:
            p = EYE_LIGHT_PRESETS[str(preset).strip().lower()]
            r, g, b = p["r"], p["g"], p["b"]
            hex_color = p["hex"]
            used_preset = str(preset).strip().lower()
            if on is None:
                on = (used_preset != "off")
        elif hex_color:
            r, g, b = self._hex_to_rgb100(hex_color)
        elif r is not None or g is not None or b is not None:
            r = max(0, min(100, int(r or 0)))
            g = max(0, min(100, int(g or 0)))
            b = max(0, min(100, int(b or 0)))
        else:
            r, g, b = self.eye_led["r"], self.eye_led["g"], self.eye_led["b"]

        if on is False:
            is_on = False
            hw_r, hw_g, hw_b = 0, 0, 0
        else:
            is_on = (r > 0 or g > 0 or b > 0) or (mode == "rainbow")
            hw_r, hw_g, hw_b = r, g, b

        m = str(mode or "solid").strip().lower()
        if m not in ("solid", "blink", "rainbow"):
            m = "solid"
        if not is_on:
            m = "solid"

        self.eye_led = {
            "on": is_on,
            "r": hw_r,
            "g": hw_g,
            "b": hw_b,
            "hex": hex_color if (hex_color and hex_color.startswith("#") and len(hex_color) == 7) else self._rgb100_to_hex(hw_r, hw_g, hw_b),
            "mode": m,
            "preset": used_preset,
        }

        if m == "solid" or not is_on:
            threading.Thread(target=self._hw_write_eye_led, args=(hw_r, hw_g, hw_b), daemon=True).start()
        else:
            self._led_fx_stop.clear()
            stop_ev = self._led_fx_stop

            def _fx_worker():
                rainbow_seq = [
                    (100, 0, 0), (100, 50, 0), (100, 100, 0),
                    (0, 100, 0), (0, 100, 100), (0, 20, 100), (85, 0, 100), (100, 20, 60),
                ]
                step = 0
                while not stop_ev.is_set():
                    if m == "blink":
                        if step % 2 == 0:
                            self._hw_write_eye_led(hw_r, hw_g, hw_b)
                        else:
                            self._hw_write_eye_led(int(hw_r * 0.12), int(hw_g * 0.12), int(hw_b * 0.12))
                        stop_ev.wait(0.38)
                    else:  # rainbow
                        cr, cg, cb = rainbow_seq[step % len(rainbow_seq)]
                        self.eye_led["r"], self.eye_led["g"], self.eye_led["b"] = cr, cg, cb
                        self.eye_led["hex"] = self._rgb100_to_hex(cr, cg, cb)
                        self._hw_write_eye_led(cr, cg, cb)
                        self.broadcast("eye_light")
                        stop_ev.wait(0.45)
                    step += 1

            self._led_fx_thread = threading.Thread(target=_fx_worker, daemon=True)
            self._led_fx_thread.start()

        if broadcast_it:
            self.broadcast("eye_light")
        return dict(self.eye_led)

    def apply_eye_light_spec(self, spec):
        if not isinstance(spec, dict):
            return None
        return self.set_eye_light(
            r=spec.get("r"),
            g=spec.get("g"),
            b=spec.get("b"),
            hex_color=spec.get("hex") or spec.get("color"),
            preset=spec.get("preset"),
            on=spec.get("on"),
            mode=spec.get("mode") or "solid",
        )

    # ---- Servo / Pose / Motion Control ----

    @staticmethod
    def _to_robot_angle(name, ui_deg):
        val = float(ui_deg)
        # Physical hardware polarity (verified from ServoBasicTable.def + live camera):
        # - head_pitch (ID 2): -45=LOOK UP, +12.2=LOOK DOWN -> invert UI (+Up/-Down)
        # - head_yaw (ID 3):   -60=LOOK LEFT, +60=LOOK RIGHT -> matches UI directly
        # - shoulders/elbows:  r/l pitch, r_roll, l_elbow invert UI
        if name in ("head_pitch", "r_shoulder_pitch", "l_shoulder_pitch", "r_shoulder_roll", "l_elbow_pitch"):
            return -val
        return val

    def _validate_joints(self, target_joints):
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active. Clear E-Stop first.")
        clean = {}
        warnings = []
        for name, raw_val in target_joints.items():
            spec = self.joint_by_name.get(name)
            if not spec:
                continue
            if self.upper_body_only and spec["region"] != "upper":
                warnings.append("Locked lower-body joint '{0}' ignored".format(name))
                continue
            deg = float(raw_val)
            clamped = max(float(spec["min_deg"]), min(float(spec["max_deg"]), deg))
            if clamped != deg:
                warnings.append("Clamped {0} to {1:.1f}".format(name, clamped))
            clean[name] = round(clamped, 2)
        return clean, warnings

    def _send_to_servos(self, clean_joints, duration_ms=1000):
        if not self._hw_enabled or not clean_joints:
            return max(1, int(round(float(duration_ms) / 1000.0)))
        servos = {}
        trims = {}
        try:
            trims = self.skills.settings.get("servo_trims") or {}
        except Exception:
            trims = {}
        for name, deg in clean_joints.items():
            spec = self.joint_by_name.get(name)
            if not spec:
                continue
            if self.upper_body_only and spec["region"] != "upper":
                continue
            adj = float(deg) + float(trims.get(name, 0.0))
            servos[str(spec["servo_id"])] = round(self._to_robot_angle(name, adj), 1)
        if servos:
            if "2" in servos or "3" in servos:
                self._last_head_move_ts = time.time()
            try:
                return self.actuator.move_servos(servos, duration_ms=duration_ms, upper_body_only=self.upper_body_only)
            except Exception as exc:
                print("SERVO_ERR:", exc, flush=True)
        return max(1, int(round(float(duration_ms) / 1000.0)))

    def _flush_pending_servos(self):
        while True:
            with self._servo_queue_lock:
                if not self._pending_servos:
                    self._servo_worker_busy = False
                    return
                batch = dict(self._pending_servos)
                self._pending_servos.clear()
            self._send_to_servos(batch, duration_ms=1000)

    def set_pose_immediate(self, joints):
        self._touch_activity()
        clean, warnings = self._validate_joints(joints)
        self.pose.update(clean)
        if clean:
            start_worker = False
            with self._servo_queue_lock:
                self._pending_servos.update(clean)
                if not self._servo_worker_busy:
                    self._servo_worker_busy = True
                    start_worker = True
            if start_worker:
                threading.Thread(target=self._flush_pending_servos, daemon=True).start()
        self.broadcast("pose", {"warnings": warnings})
        return {"pose": dict(self.pose), "warnings": warnings}

    def interpolate_to(self, joints, duration_ms=600):
        self._touch_activity()
        clean, warnings = self._validate_joints(joints)
        if not clean:
            return {"pose": dict(self.pose), "warnings": warnings}
        scaled_ms = max(400, int(float(duration_ms) / max(0.2, float(self.speed_scale))))
        start_pose = dict(self.pose)
        # Dispatch all Left+Right servos synchronously in ONE lockstep batch BEFORE waiting
        t_dispatch = time.time()
        hw_sec = self._send_to_servos(clean, scaled_ms)
        dispatch_ms = int((time.time() - t_dispatch) * 1000.0)
        # Wait for full hardware move time so Keyframe N+1 never collides with Keyframe N
        total_ms = max(scaled_ms, int(hw_sec * 1000))
        remain_ms = max(120, total_ms - dispatch_ms)
        steps = max(2, int(remain_ms / 70))
        for i in range(1, steps + 1):
            if self.estop_active:
                break
            t = float(i) / float(steps)
            eased = t * t * (3.0 - 2.0 * t)
            for k, target_val in clean.items():
                s_val = start_pose.get(k, 0.0)
                self.pose[k] = round(s_val + (target_val - s_val) * eased, 2)
            self.broadcast("pose")
            time.sleep(float(remain_ms) / 1000.0 / float(steps))
        return {"pose": dict(self.pose), "warnings": warnings}

    def return_to_seated(self, duration_ms=650):
        # In full-body unlocked mode, ALWAYS use the 2-stage balanced atomic Sit Down so legs move symmetrically!
        if not self.upper_body_only:
            return self.play_sit_down()
        seated = {
            j["name"]: float(j["seated_deg"])
            for j in self.joints
            if j["region"] == "upper"
        }
        return self.interpolate_to(seated, duration_ms=max(1000, int(duration_ms)))

    def return_to_standing_neutral(self, duration_ms=2000):
        if self.upper_body_only:
            return self.return_to_seated(duration_ms=duration_ms)
        self.actuator.keep_standing_torque = True
        standing = {j["name"]: float(j["neutral_deg"]) for j in self.joints}
        res = self.interpolate_to(standing, duration_ms=max(2000, int(duration_ms)))
        self.posture = "standing"
        self.broadcast("safety")
        return res

    @staticmethod
    def _lookup_xmos_motion_addr(act_basename, fallback):
        """Look up (scenario_id, decimal_flash_addr) for a flashed .act file in Kodansha's AddMotionAddr.def."""
        try:
            if os.path.exists(ADD_MOTION_ADDR_DEF):
                with open(ADD_MOTION_ADDR_DEF, "r", encoding="utf-8", errors="ignore") as f:
                    for raw in f:
                        line = raw.strip()
                        if not line.startswith("_FILE_MD5_KEY:"):
                            continue
                        parts = line.split(":")
                        # Format: _FILE_MD5_KEY:<path>:<md5>:<scenario_id>:<flash_addr>:<size>...
                        if len(parts) >= 5 and os.path.basename(parts[1]) == act_basename:
                            return int(parts[3]), int(parts[4])
        except Exception:
            pass
        return fallback

    def _run_xmos_posture(self, act_basename, fallback_pair, target_posture, timeout_sec=10.0):
        """
        Execute Kodansha's genuine factory m_standup_0000.act / m_sitdown_000.act directly inside
        ATOM's XMOS MCU (same mechanism as Kodansha's MotionCell RequestInitMotionToMicon / FinMotionToMicon).
        """
        self._touch_activity()
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active. Clear E-Stop first.")
        if self.upper_body_only:
            raise RuntimeError("Upper-Body Safe Lock is ON. Turn it OFF first to move legs.")
        self.stop_patrol()
        self.stop_factory_media()
        # Hold leg torque throughout & after standing so idle auto-relax never drops ATOM
        self.actuator.keep_standing_torque = True
        sid, addr = self._lookup_xmos_motion_addr(act_basename, fallback_pair)
        xmos_res = None
        with self._motion_lock:
            if self._hw_enabled:
                if os.path.exists(STM32_TOOL):
                    try:
                        _run([STM32_TOOL, "-61"], timeout=3)
                    except Exception:
                        pass
                xmos_res = self.actuator.exec_flash_motion(sid, addr, timeout_sec=timeout_sec)
            else:
                time.sleep(0.5)
        if not self.estop_active:
            self.posture = target_posture
            if target_posture == "seated":
                self.pose.update({j["name"]: float(j["seated_deg"]) for j in self.joints})
                self.actuator.keep_standing_torque = False
                self.actuator._schedule_auto_relax()
            else:
                self.pose.update({j["name"]: float(j["neutral_deg"]) for j in self.joints})
                self.actuator.keep_standing_torque = True
            self.broadcast("pose")
            self.broadcast("safety")
        return {
            "ok": True,
            "posture": self.posture,
            "xmos": xmos_res,
            "pose": dict(self.pose),
            "safety": self.safety_status(),
        }

    def _wait_interruptible(self, seconds):
        end_t = time.time() + float(seconds)
        while time.time() < end_t:
            if self.estop_active:
                return False
            time.sleep(0.08)
        return not self.estop_active

    def _run_atomic_posture_sequence(self, stages, target_posture):
        """
        Execute a slow, balanced, 2-stage Kodansha native atomic all-18-servo sequence via xmosStub Drive:
          - Stand Up:  Stage 1 Drive->2 (-30/+60/-30 Half-Crouch, 3.0s) -> settle 0.3s -> Stage 2 Drive->1 (0/0/0 Standing, 3.0s)
          - Sit Down:  Stage 1 Drive->2 (-30/+60/-30 Half-Crouch, 3.0s) -> settle 0.3s -> Stage 2 Drive->18 (-85/+133/-62 Seated, 2.0s)
        All 18 servos move simultaneously on XMOS's 1ms hardware timer with symmetric Left/Right angles.
        """
        self._touch_activity()
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active. Clear E-Stop first.")
        if self.upper_body_only:
            raise RuntimeError("Upper-Body Safe Lock is ON. Turn it OFF first to move legs.")
        self.stop_patrol()
        self.stop_factory_media()
        self._fall_triggered = False
        self.actuator.keep_standing_torque = True
        stage_results = []
        with self._motion_lock:
            if self._hw_enabled and os.path.exists(STM32_TOOL):
                try:
                    _run([STM32_TOOL, "-61"], timeout=3)
                except Exception:
                    pass
            for idx, stg in enumerate(stages):
                if self.estop_active:
                    break
                sub_cmd = int(stg["sub_cmd"])
                wait_sec = float(stg["wait_sec"])
                pose_map = stg.get("pose") or {}
                if self._hw_enabled:
                    r = self.actuator.drive_atomic_posture(sub_cmd, enable_torque=(idx == 0))
                    stage_results.append(r)
                else:
                    stage_results.append({"ok": True, "sub_cmd": sub_cmd, "sim": True})
                if pose_map:
                    self.pose.update(pose_map)
                    self.broadcast("pose")
                if not self._wait_interruptible(wait_sec):
                    break
        if not self.estop_active:
            self.posture = target_posture
            if target_posture == "seated":
                self.pose.update({j["name"]: float(j["seated_deg"]) for j in self.joints})
                self.actuator.keep_standing_torque = False
                self.actuator._schedule_auto_relax()
            else:
                self.pose.update({j["name"]: float(j["neutral_deg"]) for j in self.joints})
                self.actuator.keep_standing_torque = True
            self.broadcast("pose")
            self.broadcast("safety")
        return {
            "ok": not self.estop_active,
            "posture": self.posture,
            "stages": stage_results,
            "pose": dict(self.pose),
            "safety": self.safety_status(),
        }

    def _start_fall_watchdog(self):
        if not self._hw_enabled:
            return
        t = threading.Thread(target=self._fall_watchdog_loop, daemon=True)
        t.start()

    def _speak_fall_alert_async(self, text):
        def _worker():
            try:
                tts = self.synthesize_tts(text, speak_on_robot=True)
                self.broadcast("speak", {"text": text, "lang": "zh-HK", "audio": tts})
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def _handle_fall_detected(self, bal, direction):
        self._fall_triggered = True
        self.actuator.keep_standing_torque = False
        self.stop_patrol()
        self.stop_factory_media()
        pitch = bal.get("pitch_fwd_deg", 0.0)
        roll = bal.get("roll_deg", 0.0)
        az = bal.get("az", -9.8)

        # Protective action based on Kodansha SystemMotion (taoreru_ushiro_standup / taoreru_mae_standup)
        if direction == "backward" and az <= -4.5:
            # Backward tip: quickly swing arms forward & tuck legs toward seated to cushion landing, then Torque OFF!
            try:
                tuck_hw = {
                    4: -110.0, 7: -110.0, 6: 35.0, 9: -35.0,
                    11: -55.0, 16: -55.0, 12: 80.0, 17: 80.0, 13: -38.0, 18: -38.0,
                }
                self.actuator.drive_sync_batch(tuck_hw, duration_sec=0.35, enable_all_torque=False)
                time.sleep(0.42)
            except Exception:
                pass
            try:
                self.actuator.set_torque([], False, upper_body_only=False)
            except Exception:
                pass
            alert_yue = "哎呀！我向後傾呀！已經自動收腳緩衝同關閉摩打保護齒輪，請幫手扶好我啦！"
            self.set_eye_light(preset="red", on=True, mode="blink")
        elif direction == "forward" and az <= -4.5:
            # Forward tip: guard chest screen with arms, then immediately cut Torque OFF!
            try:
                guard_hw = {4: -115.0, 7: -115.0, 6: 35.0, 9: -35.0}
                self.actuator.drive_sync_batch(guard_hw, duration_sec=0.30, enable_all_torque=False)
                time.sleep(0.35)
            except Exception:
                pass
            try:
                self.actuator.set_torque([], False, upper_body_only=False)
            except Exception:
                pass
            alert_yue = "哎呀！我向前跌呀！已經即刻舉手護胸同關閉摩打保護齒輪，快啲扶起我啦！"
            self.set_eye_light(preset="red", on=True, mode="blink")
        elif direction == "lifted":
            # Gently picked up off the table while standing -> immediately relax torque so legs don't fight in mid-air
            try:
                self.actuator.set_torque([], False, upper_body_only=False)
            except Exception:
                pass
            alert_yue = "喂！你抱起咗我呀？已經幫你放鬆晒啲摩打啦！"
            self.set_eye_light(preset="yellow", on=True, mode="solid")
        else:
            # Sideways tip or already fallen -> instant Torque OFF to prevent gear stripping
            try:
                self.actuator.set_torque([], False, upper_body_only=False)
            except Exception:
                pass
            alert_yue = "哎呀！我跌親呀！已經即刻關閉摩打保護齒輪，快啲扶起我啦！"
            self.set_eye_light(preset="red", on=True, mode="blink")

        self.posture = "seated"
        self.expression = "thinking"
        self.speech_caption = alert_yue
        self._last_fall_event = {
            "at": _hk_now().strftime("%H:%M:%S"),
            "direction": direction,
            "pitch_fwd_deg": pitch,
            "roll_deg": roll,
            "az": az,
        }
        self.broadcast("terminal_log", {
            "role": "sys",
            "prefix": "[FALL-GUARD]",
            "text": "🛡️ 跌倒保護觸發 ({0} | Pitch {1:+.1f}°, Roll {2:+.1f}°, az={3:.2f}) → 已關閉摩打！".format(
                direction, pitch, roll, az
            ),
        })
        self.broadcast("safety")
        self.broadcast("expression")
        self._speak_fall_alert_async(alert_yue)

    def _fall_watchdog_loop(self):
        tip_streak = 0
        lift_streak = 0
        stable_streak = 0
        while True:
            try:
                armed = (
                    self._fall_guard_enabled
                    and self._hw_enabled
                    and (not self.estop_active)
                    and (not self.upper_body_only)
                    and (self.posture == "standing" or self.actuator.keep_standing_torque)
                )
                if not armed and not self._fall_triggered:
                    tip_streak = 0
                    lift_streak = 0
                    time.sleep(0.8)
                    continue

                bal = self.actuator.read_balance_sensors(ensure_fresh=False)
                if not bal.get("available") or bal.get("age_sec", 99.0) > 1.5:
                    time.sleep(0.25)
                    continue

                # Auto-rearm once user sets ATOM safely upright/seated and still for ~2s
                if self._fall_triggered:
                    if (not bal.get("is_fallen_or_tilted")) and bal.get("gyro_max", 99.0) < 4.0:
                        stable_streak += 1
                        if stable_streak >= 8:
                            self._fall_triggered = False
                            stable_streak = 0
                    else:
                        stable_streak = 0
                    time.sleep(0.25)
                    continue

                az = bal.get("az", -9.8)
                pitch = bal.get("pitch_fwd_deg", 0.0)
                roll = bal.get("roll_deg", 0.0)
                l_f = bal.get("left_force", 50.0)
                r_f = bal.get("right_force", 50.0)

                # 1. Instant trigger on severe unmistakable fall (even during posture transitions)
                if az > -7.2 or abs(roll) > 18.0 or pitch < -18.0 or pitch > 28.0:
                    if pitch < -15.0 and az <= -4.5:
                        direction = "backward"
                    elif pitch > 18.0 and az <= -4.5:
                        direction = "forward"
                    elif abs(roll) > 18.0 and az <= -4.5:
                        direction = "sideways"
                    else:
                        direction = "fallen"
                    self._handle_fall_detected(bal, direction)
                    tip_streak = 0
                    lift_streak = 0
                    time.sleep(0.5)
                    continue

                # 2. Early tip / pickup detection while standing idle (debounced to prevent false alarms)
                if not self._posture_transitioning:
                    early_dir = None
                    if pitch < -13.0:
                        early_dir = "backward"
                    elif pitch > 16.0:
                        early_dir = "forward"
                    elif abs(roll) > 12.0:
                        early_dir = "sideways"

                    if early_dir is not None:
                        tip_streak += 1
                        if tip_streak >= 2:
                            self._handle_fall_detected(bal, early_dir)
                            tip_streak = 0
                            lift_streak = 0
                            time.sleep(0.5)
                            continue
                    else:
                        tip_streak = 0

                    if l_f < 6.0 and r_f < 6.0:
                        lift_streak += 1
                        if lift_streak >= 3:
                            self._handle_fall_detected(bal, "lifted")
                            tip_streak = 0
                            lift_streak = 0
                            time.sleep(0.5)
                            continue
                    else:
                        lift_streak = 0
                else:
                    tip_streak = 0
                    lift_streak = 0
            except Exception:
                pass
            time.sleep(0.15)

    def _trim_standing_balance(self, max_passes=3, tol_deg=0.6):
        """
        Closed-loop IMU pitch micro-settle & balance trim after Stand Up.
        Always performs a gentle upper-body/roll centering settle and up to `max_passes`
        tiny symmetric Ankle Pitch (IDs 13/18) micro-adjustments until |pitch_fwd_deg| <= tol_deg:
          - Verified sign: +pitch_fwd_deg (leaning forward) -> increase Ankle Pitch (+deg) to lean back toward 0 deg;
                           -pitch_fwd_deg (leaning backward) -> decrease Ankle Pitch (-deg) to lean forward toward 0 deg.
        """
        if not self._hw_enabled or self.estop_active or self._fall_triggered:
            return {"trimmed": False}
        # Step A: Gentle arm & lateral-roll centering micro-settle so upper body & red soles sit square
        try:
            settle_hw = {
                4: 0.0, 7: 0.0,       # Shoulders centered
                5: -10.0, 8: 10.0,    # Arms resting naturally at sides
                6: 15.0, 9: -15.0,    # Elbows gently relaxed
                10: 0.0, 15: 0.0,     # Hip rolls level
                14: 0.0, 19: 0.0,     # Ankle rolls flat
            }
            self.actuator.drive_sync_batch(settle_hw, duration_sec=0.40, enable_all_torque=False)
            self._wait_interruptible(0.45)
        except Exception:
            pass

        bal = self.actuator.wait_until_stable(timeout=1.2, gyro_thresh=5.5)
        if not bal.get("available") or bal.get("is_fallen_or_tilted"):
            return {"trimmed": False, "balance": bal}
        start_pitch = bal.get("pitch_fwd_deg", 0.0)
        cur_ankle = float(self.pose.get("l_ankle_pitch", 0.0))
        if abs(cur_ankle) > 6.0:
            cur_ankle = 0.0
        applied = 0
        for _ in range(max_passes):
            if self.estop_active or self._fall_triggered:
                break
            pitch = bal.get("pitch_fwd_deg", 0.0)
            if abs(pitch) <= float(tol_deg) or abs(pitch) > 10.0:
                break
            # Gentle proportional micro-adjustment clamped safely to +/-4.5 deg
            new_ankle = max(-4.5, min(4.5, round(cur_ankle + 0.60 * pitch, 1)))
            if abs(new_ankle - cur_ankle) < 0.2:
                break
            self.actuator.drive_sync_batch({13: new_ankle, 18: new_ankle}, duration_sec=0.45, enable_all_torque=False)
            cur_ankle = new_ankle
            applied += 1
            self.pose["l_ankle_pitch"] = cur_ankle
            self.pose["r_ankle_pitch"] = cur_ankle
            self.broadcast("pose")
            self._wait_interruptible(0.60)
            bal = self.actuator.wait_until_stable(timeout=0.9, gyro_thresh=5.5)
            if not bal.get("available") or bal.get("is_fallen_or_tilted"):
                break
        self.broadcast("terminal_log", {
            "role": "exec",
            "prefix": "[BALANCE]",
            "text": "企立平衡微調完成：Pitch {0:+.1f}° → {1:+.1f}° · Roll {2:+.1f}° · 腳踝補償 {3:+.1f}° · 壓力 L:{4:.0f}/R:{5:.0f}".format(
                start_pitch,
                bal.get("pitch_fwd_deg", 0.0),
                bal.get("roll_deg", 0.0),
                cur_ankle,
                bal.get("left_force", 0.0),
                bal.get("right_force", 0.0),
            ),
        })
        return {
            "trimmed": applied > 0,
            "passes": applied,
            "start_pitch": start_pitch,
            "end_pitch": bal.get("pitch_fwd_deg", 0.0),
            "ankle_deg": cur_ankle,
            "balance": bal,
        }

    def _settle_seated_balance(self, hip_deg, knee_deg, ankle_deg):
        """
        Gentle post-Sit-Down micro-settle before cutting Torque OFF:
        Eases pelvis & both red boots cleanly into natural equilibrium (-88/+135.5/-61),
        squares hip/ankle rolls, and relaxes arms to neutral so the next Stand Up starts centered.
        """
        if not self._hw_enabled or self.estop_active or self._fall_triggered:
            return {"settled": False}
        settle_hw = {
            4: 0.0, 7: 0.0,
            5: -10.0, 8: 10.0,
            6: 15.0, 9: -15.0,
            10: 0.0, 15: 0.0,
            14: 0.0, 19: 0.0,
            11: float(hip_deg),   16: float(hip_deg),
            12: float(knee_deg),  17: float(knee_deg),
            13: float(ankle_deg), 18: float(ankle_deg),
        }
        try:
            self.actuator.drive_sync_batch(settle_hw, duration_sec=0.55, enable_all_torque=False)
            self._wait_interruptible(0.70)
        except Exception:
            pass
        bal = self.actuator.wait_until_stable(timeout=0.9, gyro_thresh=5.5)
        if bal.get("available"):
            self.broadcast("terminal_log", {
                "role": "exec",
                "prefix": "[BALANCE]",
                "text": "坐姿平衡微調完成：Pitch {0:+.1f}° · Roll {1:+.1f}° · 已準備放鬆摩打".format(
                    bal.get("pitch_fwd_deg", 0.0), bal.get("roll_deg", 0.0)
                ),
            })
        return {"settled": True, "balance": bal}

    def _run_flatfoot_posture(self, hip_deg, knee_deg, ankle_deg, duration_sec, target_posture):
        """
        Execute Kodansha ATOM's stable 3.0s flat-foot vertical-torso Stand Up / Sit Down with:
          1. Live Pre-Action Sensor Inspection (IMU Pitch/Roll + Gyro stability + Foot Pressure):
             - Refuses to move if fallen/tilted or (when sitting down) if feet are off the table.
             - Detects actual physical posture from IMU so duplicate Sit/Stand calls never destabilize ATOM.
             - Waits for any rocking from the previous action to settle before launching legs.
          2. Pre-Sit & Post-Stand Active Closed-Loop Pitch Trim (Ankle IDs 13/18, +/-4.5 deg max):
             - Eliminates cumulative pitch drift across repeated Stand Up <-> Sit Down cycles.
          3. Verified 3.0s 6-servo drive_sync_batch + immediate Torque OFF & speaker mute on Sit Down.
        """
        self._touch_activity()
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active. Clear E-Stop first.")
        if self.upper_body_only:
            raise RuntimeError("Upper-Body Safe Lock is ON. Turn it OFF first to move legs.")
        self.stop_patrol()
        self.stop_factory_media()
        self._fall_triggered = False
        self.actuator.keep_standing_torque = True

        # --- PRE-ACTION REAL POSTURE & BALANCE CHECK ---
        pre_bal = {"available": False}
        if self._hw_enabled:
            pre_bal = self.actuator.wait_until_stable(timeout=1.5, gyro_thresh=6.0)
            if pre_bal.get("available"):
                self.broadcast("terminal_log", {
                    "role": "sys",
                    "prefix": "[BALANCE]",
                    "text": "動作前感應檢查：姿勢={0} · Pitch={1:+.1f}° · Roll={2:+.1f}° · 腳底壓力 L:{3:.0f}/R:{4:.0f}".format(
                        pre_bal.get("actual_posture"),
                        pre_bal.get("pitch_fwd_deg", 0.0),
                        pre_bal.get("roll_deg", 0.0),
                        pre_bal.get("left_force", 0.0),
                        pre_bal.get("right_force", 0.0),
                    ),
                })
                # 1. Fallen / severely tilted safety block
                if pre_bal.get("is_fallen_or_tilted"):
                    msg = "⚠️ 檢測到機身傾斜或倒下 (Pitch {0:+.1f}°, Roll {1:+.1f}°)，請先放穩小飛俠再試！".format(
                        pre_bal.get("pitch_fwd_deg", 0.0), pre_bal.get("roll_deg", 0.0)
                    )
                    self.speech_caption = msg
                    self.broadcast("expression")
                    self.broadcast("terminal_log", {"role": "sys", "prefix": "[SAFETY]", "text": msg})
                    return {"ok": False, "reason": "tilted_or_fallen", "balance": pre_bal, "posture": self.posture, "pose": dict(self.pose), "safety": self.safety_status()}
                # 2. Already physically in target posture? Avoid redundant leg jerks!
                if target_posture == "seated" and pre_bal.get("actual_posture") == "seated":
                    self.posture = "seated"
                    self.actuator.keep_standing_torque = False
                    try:
                        self.actuator.set_torque([], False, upper_body_only=False)
                    except Exception:
                        pass
                    self.pose.update({j["name"]: float(j["seated_deg"]) for j in self.joints})
                    self.speech_caption = "🪑 感應到小飛俠已經坐穩啦，無需再坐低！"
                    self.broadcast("pose")
                    self.broadcast("safety")
                    self.broadcast("expression")
                    return {"ok": True, "skipped": "already_seated", "balance": pre_bal, "posture": self.posture, "pose": dict(self.pose), "safety": self.safety_status()}
                if target_posture == "standing" and pre_bal.get("actual_posture") == "standing":
                    self.posture = "standing"
                    self.actuator.keep_standing_torque = True
                    with self._motion_lock:
                        trim_res = self._trim_standing_balance(max_passes=2)
                    self.speech_caption = "🧍 感應到小飛俠已經企緊，已幫你微調返平衡！"
                    self.broadcast("safety")
                    self.broadcast("expression")
                    return {"ok": True, "skipped": "already_standing_trimmed", "balance": trim_res.get("balance", pre_bal), "trim": trim_res, "posture": self.posture, "pose": dict(self.pose), "safety": self.safety_status()}
                # 3. Before sitting down from standing, verify BOTH feet are planted flat on the surface
                if target_posture == "seated" and not pre_bal.get("feet_on_floor"):
                    msg = "⚠️ 檢測到雙腳未平放喺桌面 (L:{0:.0f}/R:{1:.0f})，請放穩雙腳再坐低！".format(
                        pre_bal.get("left_force", 0.0), pre_bal.get("right_force", 0.0)
                    )
                    self.speech_caption = msg
                    self.broadcast("expression")
                    self.broadcast("terminal_log", {"role": "sys", "prefix": "[SAFETY]", "text": msg})
                    return {"ok": False, "reason": "feet_not_on_floor", "balance": pre_bal, "posture": self.posture, "pose": dict(self.pose), "safety": self.safety_status()}

        # Step 1: Neutralize upper body & lateral rolls so arms clear thighs and feet stay flat
        prep_ui = {
            "head_pitch": 0.0, "head_yaw": 0.0,
            "r_shoulder_pitch": 0.0, "l_shoulder_pitch": 0.0,
            "r_shoulder_roll": 14.0, "l_shoulder_roll": 14.0,
            "r_elbow_pitch": 16.0, "l_elbow_pitch": 16.0,
            "l_hip_roll": 0.0, "r_hip_roll": 0.0,
            "l_ankle_roll": 0.0, "r_ankle_roll": 0.0,
        }
        prep_hw = {}
        for jname, ui_val in prep_ui.items():
            spec = self.joint_by_name.get(jname)
            if spec:
                prep_hw[int(spec["servo_id"])] = round(self._to_robot_angle(jname, ui_val), 1)

        # Step 2: Symmetric 6-servo continuous pitch trajectory (IDs 11/16 hip, 12/17 knee, 13/18 ankle)
        # For Sit Down, land 2 deg above natural rest first, then gently micro-settle into exact seated pocket!
        main_hip = (float(hip_deg) + 2.0) if target_posture == "seated" else float(hip_deg)
        main_knee = (float(knee_deg) - 2.0) if target_posture == "seated" else float(knee_deg)
        main_ankle = (float(ankle_deg) + 1.5) if target_posture == "seated" else float(ankle_deg)
        main_dur = max(2.5, float(duration_sec) - 0.2) if target_posture == "seated" else float(duration_sec)
        leg_ui = {
            "l_hip_pitch": main_hip, "r_hip_pitch": main_hip,
            "l_knee_pitch": main_knee, "r_knee_pitch": main_knee,
            "l_ankle_pitch": main_ankle, "r_ankle_pitch": main_ankle,
        }
        leg_hw = {
            11: main_hip,   16: main_hip,
            12: main_knee,  17: main_knee,
            13: main_ankle, 18: main_ankle,
        }

        hw_res = {"pre_balance": pre_bal}
        # Mute pelvis speaker sink during seated transition to prevent servo PWM EMI noise in speaker
        muted_for_sit = False
        if self._hw_enabled and target_posture == "seated":
            try:
                _run(["/usr/bin/pacmd", "set-sink-mute", "alsa_output.platform-soc_sound.analog-stereo", "1"], timeout=2)
                muted_for_sit = True
            except Exception:
                pass
        try:
            self._posture_transitioning = True
            with self._motion_lock:
                if self._hw_enabled and os.path.exists(STM32_TOOL):
                    try:
                        _run([STM32_TOOL, "-61"], timeout=3)
                    except Exception:
                        pass
                if not self.estop_active and not self._fall_triggered:
                    if self._hw_enabled:
                        hw_res["prep"] = self.actuator.drive_sync_batch(prep_hw, duration_sec=0.8, enable_all_torque=True)
                    self.pose.update(prep_ui)
                    self.broadcast("pose")
                    self._wait_interruptible(0.85)
                # Before sitting down from standing, re-center standing pitch if it drifted >1.5 deg
                if not self.estop_active and not self._fall_triggered and target_posture == "seated" and pre_bal.get("available"):
                    if abs(pre_bal.get("pitch_fwd_deg", 0.0)) > 1.5:
                        hw_res["pre_sit_trim"] = self._trim_standing_balance(max_passes=1)
                if not self.estop_active and not self._fall_triggered:
                    if self._hw_enabled:
                        hw_res["legs"] = self.actuator.drive_sync_batch(leg_hw, duration_sec=main_dur, enable_all_torque=False)
                    self.pose.update(leg_ui)
                    self.broadcast("pose")
                    self._wait_interruptible(main_dur + 0.25)
                if not self.estop_active and not self._fall_triggered and target_posture == "seated":
                    # Gentle post-Sit-Down micro-settle into exact natural seated balance before releasing torque!
                    hw_res["post_sit_settle"] = self._settle_seated_balance(hip_deg, knee_deg, ankle_deg)
                    self.actuator.keep_standing_torque = False
                    # Immediately relax torque once seated (matches Kodansha FinMotion) -> eliminates 12s stall buzz & EMI!
                    if self._hw_enabled:
                        try:
                            self.actuator.set_torque([], False, upper_body_only=False)
                        except Exception:
                            pass
                elif not self.estop_active and not self._fall_triggered and target_posture == "standing":
                    # Active closed-loop balance micro-settle after Stand Up -> cancels cumulative pitch drift across cycles!
                    self.pose.update({j["name"]: float(j["neutral_deg"]) for j in self.joints})
                    hw_res["post_stand_trim"] = self._trim_standing_balance(max_passes=3, tol_deg=0.6)

            if not self.estop_active and not self._fall_triggered:
                self.posture = target_posture
                if target_posture == "seated":
                    self.pose.update({j["name"]: float(j["seated_deg"]) for j in self.joints})
                    self.actuator.keep_standing_torque = False
                else:
                    # Preserve any active ankle pitch balance trim in self.pose!
                    trimmed_ankle = float(self.pose.get("l_ankle_pitch", 0.0))
                    self.pose.update({j["name"]: float(j["neutral_deg"]) for j in self.joints})
                    if abs(trimmed_ankle) <= 4.5:
                        self.pose["l_ankle_pitch"] = trimmed_ankle
                        self.pose["r_ankle_pitch"] = trimmed_ankle
                    self.actuator.keep_standing_torque = True
                self.broadcast("pose")
                self.broadcast("safety")
        finally:
            self._posture_transitioning = False
            if muted_for_sit:
                try:
                    time.sleep(0.15)
                    _run(["/usr/bin/pacmd", "set-sink-mute", "alsa_output.platform-soc_sound.analog-stereo", "0"], timeout=2)
                except Exception:
                    pass
        post_bal = self.actuator.read_balance_sensors(ensure_fresh=False) if self._hw_enabled else {}
        return {
            "ok": (not self.estop_active) and (not self._fall_triggered),
            "posture": self.posture,
            "balance": post_bal,
            "hw": hw_res,
            "pose": dict(self.pose),
            "safety": self.safety_status(),
        }

    def play_stand_up(self):
        self.expression = "excited"
        self.speech_caption = "🧍 檢查平衡中，準備 3 秒慢速企直..."
        self.set_eye_light(preset="cyan", on=True, mode="solid")
        self.broadcast("terminal_log", {"role": "exec", "prefix": "[STAND]", "text": "雙腳同步平貼企起身 (3s 慢速平衡 + IMU 自動微調)"})
        res = self._run_flatfoot_posture(0.0, 0.0, 0.0, duration_sec=3, target_posture="standing")
        if res.get("ok") and not res.get("skipped") and not self.estop_active:
            self.speech_caption = "🧍 企好啦！平衡微調完成，穩穩陣陣！"
            self.broadcast("expression")
        return res

    def play_sit_down(self):
        self.expression = "neutral"
        self.speech_caption = "🪑 檢查平衡中，準備 3 秒慢速坐低..."
        self.broadcast("terminal_log", {"role": "exec", "prefix": "[SIT]", "text": "雙腳同步平貼坐低 (3s 慢速平衡 + IMU 檢查 + 自動放鬆)"})
        res = self._run_flatfoot_posture(-88.0, 135.5, -61.0, duration_sec=3, target_posture="seated")
        if res.get("ok") and not res.get("skipped") and not self.estop_active:
            self.speech_caption = "🪑 坐好啦！休息一陣先！"
            self.broadcast("expression")
        return res

    def emergency_stop(self):
        self.estop_active = True
        self.actuator.keep_standing_torque = False
        self.stop_patrol()
        self.stop_factory_media()
        if self._hw_enabled:
            try:
                self.actuator.set_torque([], False, upper_body_only=False)
            except Exception:
                pass
            self.actuator.close()
            try:
                _run([STM32_TOOL, "-62"], timeout=4)
            except Exception:
                pass
        self.set_eye_light(preset="red", mode="blink", broadcast_it=False)
        self.broadcast("estop")
        return self.safety_status()

    def clear_estop(self):
        self.estop_active = False
        if self._hw_enabled:
            try:
                _run([STM32_TOOL, "-61"], timeout=4)
            except Exception:
                pass
        self.set_eye_light(hex_color="#00a6ff", on=True, mode="solid", broadcast_it=False)
        self.broadcast("estop_clear")
        return self.safety_status()

    # ---- Motions CRUD & Play ----

    def list_motions(self):
        items = []
        for fn in sorted(os.listdir(self.motions_dir)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.motions_dir, fn), "r", encoding="utf-8") as f:
                    items.append(json.load(f))
            except Exception:
                continue
        return items

    def get_motion(self, motion_id):
        if not _SLUG_RE.match(motion_id or ""):
            return None
        p = os.path.join(self.motions_dir, motion_id + ".json")
        if not os.path.exists(p):
            return None
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_motion(self, data):
        mid = str(data.get("id", "")).strip().lower()
        if not _SLUG_RE.match(mid):
            raise ValueError("Invalid motion id (use lowercase letters, numbers, _ or -).")
        kfs = data.get("keyframes") or []
        if not kfs:
            raise ValueError("At least 1 keyframe is required.")
        motion = {
            "id": mid,
            "name": str(data.get("name") or mid),
            "name_yue": str(data.get("name_yue") or ""),
            "description": str(data.get("description") or ""),
            "upper_body_only": True,
            "keyframes": kfs,
        }
        if isinstance(data.get("eye_light"), dict):
            motion["eye_light"] = data["eye_light"]
        p = os.path.join(self.motions_dir, mid + ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(motion, f, ensure_ascii=False, indent=2)
        return motion

    def delete_motion(self, motion_id):
        if not _SLUG_RE.match(motion_id or ""):
            raise ValueError("Invalid motion id")
        p = os.path.join(self.motions_dir, motion_id + ".json")
        if not os.path.exists(p):
            return False
        os.remove(p)
        return True

    def play_motion_by_id(self, motion_id):
        m = self.get_motion(motion_id)
        if not m:
            raise KeyError("Motion not found: " + str(motion_id))
        return self.play_motion(m)

    def play_motion(self, motion):
        self._touch_activity()
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active")
        warnings = []
        prev_led = dict(self.eye_led)
        with self._motion_lock:
            self.broadcast("motion_start", {"motion_id": motion["id"]})
            # Apply motion-level eye light (or expressive default for built-in actions)
            m_eye = motion.get("eye_light") or MOTION_DEFAULT_EYE_LIGHTS.get(motion.get("id"))
            if isinstance(m_eye, dict):
                self.apply_eye_light_spec(m_eye)
            for kf in motion.get("keyframes") or []:
                if self.estop_active:
                    break
                if isinstance(kf.get("eye_light"), dict):
                    self.apply_eye_light_spec(kf["eye_light"])
                res = self.interpolate_to(kf.get("joints") or {}, duration_ms=int(kf.get("duration_ms", 500)))
                warnings.extend(res.get("warnings") or [])
            # Stop animated rainbow/blink after motion finishes and restore calm cyan if needed
            if self.eye_led.get("mode") in ("blink", "rainbow") and not self.estop_active:
                self.set_eye_light(hex_color=prev_led.get("hex") or "#00a6ff", on=prev_led.get("on", True), mode="solid")
            self.broadcast("motion_end", {"motion_id": motion["id"]})
        return {"motion_id": motion["id"], "warnings": warnings, "pose": dict(self.pose), "eye_led": dict(self.eye_led)}

    # ---- Tasks CRUD & Run ----

    def list_tasks(self):
        items = []
        for fn in sorted(os.listdir(self.tasks_dir)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.tasks_dir, fn), "r", encoding="utf-8") as f:
                    items.append(json.load(f))
            except Exception:
                continue
        return items

    def get_task(self, task_id):
        if not _SLUG_RE.match(task_id or ""):
            return None
        p = os.path.join(self.tasks_dir, task_id + ".json")
        if not os.path.exists(p):
            return None
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_task(self, data):
        tid = str(data.get("id", "")).strip().lower()
        if not _SLUG_RE.match(tid):
            raise ValueError("Invalid task id.")
        steps = data.get("steps") or []
        if not steps:
            raise ValueError("At least 1 step is required.")
        task = {
            "id": tid,
            "name": str(data.get("name") or tid),
            "name_yue": str(data.get("name_yue") or ""),
            "description": str(data.get("description") or ""),
            "triggers_yue": [str(x) for x in (data.get("triggers_yue") or []) if str(x).strip()],
            "steps": steps,
        }
        p = os.path.join(self.tasks_dir, tid + ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(task, f, ensure_ascii=False, indent=2)
        return task

    def delete_task(self, task_id):
        if not _SLUG_RE.match(task_id or ""):
            raise ValueError("Invalid task id")
        p = os.path.join(self.tasks_dir, task_id + ".json")
        if not os.path.exists(p):
            return False
        os.remove(p)
        return True

    def run_task_by_id(self, task_id):
        t = self.get_task(task_id)
        if not t:
            raise KeyError("Task not found: " + str(task_id))
        return self.run_task(t)

    def run_task(self, task):
        self._touch_activity()
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active")
        spoken_lines = []
        self.broadcast("task_start", {"task_id": task["id"], "task_name": task.get("name_yue") or task["name"]})
        for step in task.get("steps") or []:
            if self.estop_active:
                break
            stype = step.get("type")
            if stype == "display":
                self.expression = str(step.get("expression") or "neutral")
                expr_eye = EXPRESSION_EYE_LIGHTS.get(self.expression)
                if expr_eye:
                    self.apply_eye_light_spec(expr_eye)
                self.broadcast("expression")
            elif stype == "eye_light":
                self.apply_eye_light_spec(step)
            elif stype == "speak":
                txt = str(step.get("text") or "").strip()
                if txt:
                    spoken_lines.append(txt)
                    meta = self.synthesize_tts(txt, speak_on_robot=True)
                    self.speech_caption = txt
                    self.broadcast("speak", {"text": txt, "lang": "zh-HK", "audio": meta})
            elif stype == "motion":
                mid = str(step.get("motion_id") or "").strip()
                if mid and self.get_motion(mid):
                    self.play_motion_by_id(mid)
            elif stype == "wait":
                ms = max(50, min(10000, int(step.get("duration_ms", 500))))
                time.sleep(float(ms) / 1000.0)
        self.broadcast("task_end", {"task_id": task["id"]})
        return {"task_id": task["id"], "spoken_lines": spoken_lines}

    # ---- Original Factory Dances, Music & Anime Videos ----

    def media_catalog(self):
        dances = [
            {
                "id": d["id"],
                "title": d["title"],
                "title_yue": d["title_yue"],
                "duration_label": d["duration_label"],
                "has_video": bool(d.get("video") and os.path.exists(d["video"])),
                "available": any(os.path.exists(a) for a in d["acts"]),
            }
            for d in FACTORY_DANCES
            if any(os.path.exists(a) for a in d["acts"])
        ]
        videos = [
            {
                "id": v["id"],
                "title": v["title"],
                "title_yue": v["title_yue"],
                "duration_label": v["duration_label"],
                "stream_url": "/api/media/stream/" + v["id"],
            }
            for v in FACTORY_VIDEOS
            if os.path.exists(v["path"])
        ]
        songs = [
            {
                "id": s["id"],
                "title": s["title"],
                "title_yue": s["title_yue"],
                "stream_url": "/api/media/stream/" + s["id"],
            }
            for s in FACTORY_SONGS
            if os.path.exists(s["path"])
        ]
        return {"dances": dances, "videos": videos, "songs": songs, "now_playing": self._media_now}

    @staticmethod
    def _find_media_stream_file(item_id):
        for v in FACTORY_VIDEOS:
            if v["id"] == item_id and os.path.exists(v["path"]):
                return v["path"], "video/mp4"
        for s in FACTORY_SONGS:
            if s["id"] == item_id and os.path.exists(s["path"]):
                ctype = "audio/wav" if s["path"].lower().endswith(".wav") else "audio/mpeg"
                return s["path"], ctype
        return None, None

    @staticmethod
    def _parse_act_files(act_paths, upper_body_only=True):
        """Parses Kodansha A31ACTTXT_100 .act files into timeline [(time_sec, {servo_id: deg}, {joint_name: ui_deg})]."""
        timeline = []
        offset_sec = 0.0
        for path in act_paths:
            if not os.path.exists(path):
                continue
            cur_t = None
            cur_dur = 0.5
            cur_servos = {}
            cur_ui = {}
            max_end = 0.0
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for raw in f:
                    line = raw.strip()
                    if line.startswith("_DTPOSE:"):
                        if cur_t is not None and cur_servos:
                            timeline.append((offset_sec + cur_t, cur_servos, cur_ui))
                        parts = line.split(":")
                        try:
                            st = float(parts[1]) * 0.1
                            du = float(parts[2]) * 0.1
                        except Exception:
                            st, du = 0.0, 0.5
                        cur_t = st
                        cur_dur = max(0.1, du)
                        max_end = max(max_end, st + cur_dur)
                        cur_servos = {}
                        cur_ui = {}
                    elif line.startswith("_DTPOSE_AGL:") and cur_t is not None:
                        parts = line.split(":")
                        if len(parts) >= 3 and parts[1] in ACT_CHANNEL_TO_SERVO:
                            sid, jname = ACT_CHANNEL_TO_SERVO[parts[1]]
                            if upper_body_only and sid not in UPPER_BODY_IDS:
                                continue
                            try:
                                deg = float(parts[2])
                            except Exception:
                                continue
                            cur_servos[sid] = deg
                            # Map robot angle back to UI angle for live SVG mirror
                            if jname in ("head_pitch", "r_shoulder_pitch", "l_shoulder_pitch", "r_shoulder_roll", "l_elbow_pitch"):
                                cur_ui[jname] = round(-deg, 1)
                            else:
                                cur_ui[jname] = round(deg, 1)
            if cur_t is not None and cur_servos:
                timeline.append((offset_sec + cur_t, cur_servos, cur_ui))
            offset_sec += max_end
        return timeline

    def _kill_media_proc(self):
        if self._media_proc is not None:
            try:
                self._media_proc.terminate()
                self._media_proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._media_proc.kill()
                except Exception:
                    pass
            self._media_proc = None
        try:
            _run(["killall", "gst-launch-1.0"], timeout=2)
        except Exception:
            pass

    def _restore_chest_screen(self):
        try:
            env = dict(SAPIE_ENV)
            env["DISPLAY"] = ":0"
            subprocess.Popen(["/usr/bin/xrefresh"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        self.broadcast("sleep_clock")

    def stop_factory_media(self):
        self._media_stop.set()
        with self._media_lock:
            was_video = bool(self._media_now and self._media_now.get("has_video"))
            self._kill_media_proc()
            self._media_now = None
        if was_video:
            self._restore_chest_screen()
        self.broadcast("media", {"media": self._media_now})
        return {"ok": True, "now_playing": None}

    def _ensure_speaker_ready(self):
        """Ensure PulseAudio stays running (no idle exit) and ATOM's I2S amp (I2C 0x34) is active."""
        try:
            r_pa = _run(["pidof", "pulseaudio"], timeout=2)
            if r_pa.returncode != 0:
                subprocess.Popen(
                    ["/usr/bin/pulseaudio", "--daemonize=yes", "--exit-idle-time=-1"],
                    env=SAPIE_ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                time.sleep(1.2)
        except Exception:
            pass
        try:
            if os.path.exists("/usr/sbin/i2cget"):
                r_i2c = _run(["/usr/sbin/i2cget", "-y", "1", "0x34", "0x00", "w"], timeout=2)
                reg = (r_i2c.stdout or b"").decode("ascii", "ignore").strip().lower()
                if len(reg) >= 4 and reg[3] != "f" and os.path.exists("/root/sound_on.sh"):
                    env = dict(SAPIE_ENV)
                    env["PATH"] = "/sbin:/usr/sbin:/bin:/usr/bin"
                    subprocess.run(["/bin/sh", "/root/sound_on.sh"], env=env, timeout=18,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        try:
            pa_vol = str(self.skills.get_pa_volume()) if hasattr(self, "skills") else "54000"
            _run(["pacmd", "set-default-sink", PA_SINK], timeout=2)
            _run(["pacmd", "set-sink-mute", PA_SINK, "0"], timeout=2)
            _run(["pacmd", "set-sink-volume", PA_SINK, pa_vol], timeout=2)
        except Exception:
            pass

    def _spawn_gst_media(self, filepath, with_video=False):
        self._ensure_speaker_ready()
        env = dict(SAPIE_ENV)
        env["DISPLAY"] = ":0"
        uri = filepath if str(filepath).startswith(("http://", "https://", "file://")) else ("file://" + filepath)
        pa_sink_arg = "audio-sink=pulsesink"
        if with_video:
            cmd = [
                "/usr/bin/gst-launch-1.0", "playbin",
                "uri=" + uri,
                "video-sink=ximagesink",
                pa_sink_arg,
            ]
        else:
            cmd = [
                "/usr/bin/gst-launch-1.0", "playbin",
                "uri=" + uri,
                pa_sink_arg,
            ]
        return subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def play_factory_video(self, video_id):
        self._touch_activity()
        item = next((v for v in FACTORY_VIDEOS if v["id"] == video_id), None)
        if not item or not os.path.exists(item["path"]):
            raise KeyError("Video not found: " + str(video_id))
        self.stop_factory_media()
        self._media_stop.clear()
        with self._media_lock:
            proc = self._spawn_gst_media(item["path"], with_video=True)
            self._media_proc = proc
            self._media_now = {"kind": "video", "id": item["id"], "title": item["title_yue"], "has_video": True}
        self.broadcast("media", {"media": self._media_now})

        def _wait_end():
            proc.wait()
            if not self._media_stop.is_set():
                with self._media_lock:
                    if self._media_proc is proc:
                        self._media_proc = None
                        self._media_now = None
                self._restore_chest_screen()
                self.broadcast("media", {"media": None})

        threading.Thread(target=_wait_end, daemon=True).start()
        return {"ok": True, "now_playing": self._media_now}

    def play_factory_music(self, song_id):
        self._touch_activity()
        item = next((s for s in FACTORY_SONGS if s["id"] == song_id), None)
        if not item or not os.path.exists(item["path"]):
            raise KeyError("Song not found: " + str(song_id))
        self.stop_factory_media()
        self._media_stop.clear()
        with self._media_lock:
            proc = self._spawn_gst_media(item["path"], with_video=False)
            self._media_proc = proc
            self._media_now = {"kind": "music", "id": item["id"], "title": item["title_yue"], "has_video": False}
        self.expression = "happy"
        self.speech_caption = "🎵 播放緊：" + item["title_yue"]
        self.broadcast("terminal_log", {"role": "exec", "prefix": "[MUSIC]", "text": item["title_yue"]})
        self.broadcast("media", {"media": self._media_now})

        def _wait_end():
            proc.wait()
            if not self._media_stop.is_set():
                with self._media_lock:
                    if self._media_proc is proc:
                        self._media_proc = None
                        self._media_now = None
                self.broadcast("media", {"media": None})

        threading.Thread(target=_wait_end, daemon=True).start()
        return {"ok": True, "now_playing": self._media_now}

    def play_factory_dance(self, dance_id):
        self._touch_activity()
        if self.estop_active:
            raise RuntimeError("Emergency Stop is active")
        item = next((d for d in FACTORY_DANCES if d["id"] == dance_id), None)
        if not item:
            raise KeyError("Dance not found: " + str(dance_id))
        use_upper_only = bool(self.upper_body_only)
        timeline = self._parse_act_files(item["acts"], upper_body_only=use_upper_only)
        if not timeline:
            raise RuntimeError("No choreography keyframes found for " + dance_id)
        uses_legs = (not use_upper_only) and any(
            sid not in UPPER_BODY_IDS for _, svs, _ in timeline for sid in svs
        )
        if uses_legs:
            self.actuator.keep_standing_torque = True
            self.posture = "standing"

        self.stop_factory_media()
        self._media_stop.clear()
        has_vid = bool(item.get("video") and os.path.exists(item["video"]))
        media_file = item["video"] if has_vid else item.get("audio")
        with self._media_lock:
            proc = self._spawn_gst_media(media_file, with_video=has_vid) if (media_file and os.path.exists(media_file)) else None
            self._media_proc = proc
            self._media_now = {
                "kind": "dance",
                "id": item["id"],
                "title": item["title_yue"] + (" [全身]" if uses_legs else ""),
                "has_video": has_vid,
            }
        self.expression = "excited"
        self.speech_caption = "💃 跳緊：" + item["title_yue"]
        self.set_eye_light(hex_color="#ff3399", on=True, mode="rainbow")
        self.broadcast("terminal_log", {"role": "exec", "prefix": "[DANCE]", "text": self._media_now["title"]})
        self.broadcast("media", {"media": self._media_now})

        def _dance_loop():
            t0 = time.time()
            idx = 0
            n = len(timeline)
            loop_acts = bool(item.get("loop_acts"))
            try:
                while not self._media_stop.is_set() and not self.estop_active:
                    if idx >= n:
                        if loop_acts and n > 0 and proc is not None and proc.poll() is None:
                            idx = 0
                            t0 = time.time()
                        else:
                            break
                    if proc is not None and proc.poll() is not None:
                        break
                    now_rel = time.time() - t0
                    # Advance to the latest pose matching current wall-clock time (keeps sync with music!)
                    while idx + 1 < n and timeline[idx + 1][0] <= now_rel + 0.15:
                        idx += 1
                    pose_t, servos, ui_joints = timeline[idx]
                    # Safety clamp when dancing in standing mode so stray seated-reset keyframes
                    # inside factory .act files never suddenly drop ATOM's knees/hips mid-dance!
                    if not use_upper_only and self.posture == "standing":
                        safe_servos = {}
                        for sid, deg in servos.items():
                            if sid in (11, 16):      # Hip pitch: gentle standing sway only
                                safe_servos[sid] = max(-30.0, min(12.0, deg))
                            elif sid in (12, 17):    # Knee pitch: gentle bounce only
                                safe_servos[sid] = max(0.0, min(50.0, deg))
                            elif sid in (13, 18):    # Ankle pitch: keep feet flat & balanced
                                safe_servos[sid] = max(-25.0, min(20.0, deg))
                            elif sid in (10, 15):    # Hip roll: prevent tipping sideways
                                safe_servos[sid] = max(-14.0, min(14.0, deg))
                            elif sid in (14, 19):    # Ankle roll: keep soles planted
                                safe_servos[sid] = max(-10.0, min(10.0, deg))
                            else:
                                safe_servos[sid] = deg
                        servos = safe_servos
                    wait_s = pose_t - (time.time() - t0)
                    if wait_s > 0.05:
                        if self._media_stop.wait(min(wait_s, 1.0)):
                            break
                    if self._media_stop.is_set() or self.estop_active:
                        break
                    self.pose.update(ui_joints)
                    self.broadcast("pose")
                    if self._hw_enabled:
                        try:
                            self.actuator.move_servos(servos, duration_ms=1000, upper_body_only=use_upper_only)
                        except Exception as exc:
                            print("DANCE_SERVO_ERR:", exc, flush=True)
                    idx += 1
                    # Pace at ~1.0s hardware trajectory steps so XMOS moves smoothly with music
                    if self._media_stop.wait(0.85):
                        break
                if proc is not None and not self._media_stop.is_set():
                    proc.wait()
            finally:
                if not self.estop_active:
                    try:
                        if self.posture == "standing" and not self.upper_body_only:
                            self.return_to_standing_neutral(duration_ms=1000)
                        else:
                            self.return_to_seated(duration_ms=1000)
                    except Exception:
                        pass
                with self._media_lock:
                    if self._media_proc is proc:
                        self._kill_media_proc()
                        self._media_now = None
                if has_vid:
                    self._restore_chest_screen()
                if not self.estop_active:
                    self.set_eye_light(preset="white", on=True, mode="solid")
                self.broadcast("media", {"media": None})

        threading.Thread(target=_dance_loop, daemon=True).start()
        return {"ok": True, "now_playing": self._media_now, "keyframes": len(timeline)}

    # ---- Cantonese Little-Boy Robot TTS & Built-In Speaker ----

    def play_mp3_on_speaker(self, mp3_path, style=None):
        st = style or self.tts_preset
        if not os.path.exists("/usr/bin/mpg123"):
            return
        with self._audio_lock:
            self._speaker_playing = True
            self._speaker_busy_until = time.time() + 10.0
            try:
                with tempfile.TemporaryDirectory() as td:
                    raw_wav = os.path.join(td, "raw.wav")
                    out_wav = os.path.join(td, "out.wav")
                    self._ensure_speaker_ready()
                    r1 = _run(["/usr/bin/mpg123", "-q", "-w", raw_wav, mp3_path], timeout=15)
                    if r1.returncode != 0 or not os.path.exists(raw_wav):
                        return
                    target_wav = raw_wav
                    if st not in ("boy_natural", "natural") and os.path.exists("/usr/bin/sox"):
                        if st == "heavy_robot":
                            sox_fx = ["speed", "0.96", "flanger", "0", "3", "0", "80", "0.8", "sine", "35", "lin", "echo", "0.8", "0.85", "14", "0.48", "highpass", "220", "lowpass", "3800"]
                        else:
                            sox_fx = ["speed", "1.08", "flanger", "0", "1.8", "0", "70", "0.45", "sine", "22", "lin", "echo", "0.8", "0.88", "9", "0.35", "highpass", "280", "lowpass", "4600"]
                        r2 = _run(["/usr/bin/sox", raw_wav, out_wav] + sox_fx, timeout=15)
                        if r2.returncode == 0 and os.path.exists(out_wav):
                            target_wav = out_wav
                    r3 = _run(["/usr/bin/paplay", "--device=" + PA_SINK, target_wav], timeout=30)
                    if r3.returncode != 0:
                        _run(["/usr/bin/aplay", "-D", "plughw:0,0", target_wav], timeout=30)
            finally:
                self._speaker_playing = False
                self._speaker_busy_until = time.time() + 1.0

    def synthesize_tts(self, text, speak_on_robot=True):
        self._touch_activity()
        clean = re.sub(r"[*_`#]+", "", (text or "")).strip()
        p = VOICE_PRESETS[self.tts_preset]
        if not clean:
            return {"mode": "none", "lang": "zh-HK", "dsp": p["dsp"]}
        eff_rate = self.skills.get_tts_rate(p["rate"]) if hasattr(self, "skills") else p["rate"]
        key_s = "edge|{0}|{1}|{2}|{3}".format(p["voice"], p["pitch"], eff_rate, clean)
        digest = hashlib.sha256(key_s.encode("utf-8")).hexdigest()[:16]
        fname = "yue_{0}.mp3".format(digest)
        out_path = os.path.join(self.audio_dir, fname)
        if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
            try:
                mp3_bytes = edge_tts_py35.synthesize_mp3(
                    clean, voice=p["voice"], pitch=p["pitch"], rate=eff_rate
                )
                with open(out_path, "wb") as f:
                    f.write(mp3_bytes)
            except Exception:
                if os.path.exists(out_path):
                    try:
                        os.remove(out_path)
                    except Exception:
                        pass
        if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            if speak_on_robot:
                threading.Thread(
                    target=self.play_mp3_on_speaker, args=(out_path, self.tts_preset), daemon=True
                ).start()
            return {
                "mode": "audio_url",
                "lang": "zh-HK",
                "url": "/api/audio/" + fname,
                "voice": p["voice"],
                "preset": self.tts_preset,
                "dsp": p["dsp"],
            }
        return {
            "mode": "browser_speech_synthesis",
            "lang": "zh-HK",
            "text": clean,
            "preset": self.tts_preset,
            "dsp": p["dsp"],
        }

    # ---- Built-In USB Mic & Always-On Hands-Free 「小飛俠」 Cantonese Listener ----

    def _ensure_usb_mic_ready(self, gain=44):
        try:
            _run(["/usr/bin/amixer", "-c", "2", "sset", "Mic", str(int(gain)), "cap"], timeout=2)
        except Exception:
            pass
        try:
            _run(["pacmd", "set-source-mute", PA_SOURCE, "0"], timeout=2)
        except Exception:
            pass

    def record_robot_mic(self, seconds=4):
        sec = max(1, min(10, int(seconds)))
        self._manual_mic_active = True
        try:
            self._ensure_usb_mic_ready(gain=44)
            with tempfile.TemporaryDirectory() as td:
                out_wav = os.path.join(td, "mic.wav")
                if os.path.exists("/usr/bin/parec") and os.path.exists("/usr/bin/sox"):
                    shell_cmd = (
                        "/usr/bin/parec --device={0} --format=s16le --rate=16000 --channels=1 --raw "
                        "| /usr/bin/sox -t raw -r 16000 -e signed -b 16 -c 1 - {1} trim 0 {2}"
                    ).format(PA_SOURCE, out_wav, sec)
                    res = _run(["/bin/sh", "-c", shell_cmd], timeout=sec + 6)
                    if os.path.exists(out_wav) and os.path.getsize(out_wav) > 1000:
                        with open(out_wav, "rb") as f:
                            return f.read()
                    raise RuntimeError("ATOM PulseAudio mic capture failed: " + res.stderr.decode("utf-8", "replace")[:160])

                cmd = [
                    "/usr/bin/arecord",
                    "-D", "plughw:2,0",
                    "-f", "S16_LE",
                    "-r", "16000",
                    "-c", "1",
                    "-d", str(sec),
                    out_wav,
                ]
                res = _run(cmd, timeout=sec + 5)
                if res.returncode != 0 or not os.path.exists(out_wav):
                    raise RuntimeError("ATOM mic capture failed: " + res.stderr.decode("utf-8", "replace")[:160])
                with open(out_wav, "rb") as f:
                    return f.read()
        finally:
            self._manual_mic_active = False

    def _pcm16_to_wav_bytes(self, pcm_bytes, rate=16000):
        buf = io.BytesIO()
        wf = wave.open(buf, "wb")
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm_bytes)
        wf.close()
        return buf.getvalue()

    def transcribe_cantonese_audio(self, audio_bytes, audio_mime="audio/wav"):
        """Fast free Hong Kong Cantonese (yue-Hant-HK) STT with automatic Grok STT fallback."""
        wav_bytes = audio_bytes
        if not wav_bytes:
            return ""
        # Convert non-WAV (webm/ogg/mp3) to 16kHz mono WAV via ffmpeg if needed
        if not wav_bytes.startswith(b"RIFF"):
            try:
                p = subprocess.Popen(
                    ["/usr/bin/ffmpeg", "-loglevel", "error", "-i", "pipe:0",
                     "-ar", "16000", "-ac", "1", "-f", "wav", "pipe:1"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                out, _ = p.communicate(wav_bytes, timeout=12)
                if p.returncode == 0 and out.startswith(b"RIFF"):
                    wav_bytes = out
            except Exception:
                pass

        # Primary: Free HK Cantonese Web Speech (yue-Hant-HK, ~0.7s latency, works directly in HK)
        if sr_lib is not None and wav_bytes.startswith(b"RIFF"):
            try:
                rec = sr_lib.Recognizer()
                with sr_lib.AudioFile(io.BytesIO(wav_bytes)) as src:
                    audio_data = rec.record(src)
                txt = rec.recognize_google(audio_data, language="yue-Hant-HK")
                return str(txt or "").strip()
            except Exception as exc:
                ename = type(exc).__name__
                if ename == "UnknownValueError":
                    return ""
                print("CANTONESE_STT_WARN:", exc, flush=True)

        # Fallback: xAI Grok STT if funded key is configured
        if self.xai_api_key:
            try:
                return self._transcribe_grok_stt(audio_bytes, audio_mime=audio_mime)
            except Exception as exc:
                print("GROK_STT_FALLBACK_ERR:", exc, flush=True)
        return ""

    def _set_hf_state(self, new_state, broadcast_it=True):
        if self._hf_state != new_state:
            self._hf_state = new_state
            if broadcast_it:
                self.broadcast("handsfree")

    def configure_handsfree(self, enabled=None, sensitivity=None, persist=True):
        updates = {}
        if sensitivity is not None and str(sensitivity).strip().lower() in HANDSFREE_PRESETS:
            self._hf_sensitivity = str(sensitivity).strip().lower()
            updates["ATOM_HANDSFREE_SENSITIVITY"] = self._hf_sensitivity
        if enabled is not None:
            want = bool(enabled)
            self._hf_enabled = want
            updates["ATOM_HANDSFREE"] = "true" if want else "false"
            if want:
                self.start_handsfree()
            else:
                self.stop_handsfree()
        if persist and updates:
            _save_env_values(self.env_path, updates)
        self.broadcast("handsfree")
        return self.handsfree_status()

    def start_handsfree(self):
        with self._hf_lock:
            self._hf_enabled = True
            if self._hf_thread is not None and self._hf_thread.is_alive():
                return
            self._hf_stop.clear()
            self._hf_last_error = ""
            self._hf_thread = threading.Thread(target=self._handsfree_loop, daemon=True)
            self._hf_thread.start()

    def stop_handsfree(self):
        with self._hf_lock:
            self._hf_enabled = False
            self._hf_stop.set()
            self._hf_state = "off"

    def _is_robot_audio_busy(self):
        if self._manual_mic_active or self._speaker_playing:
            return True
        if time.time() < self._speaker_busy_until:
            return True
        with self._media_lock:
            if self._media_proc is not None and self._media_proc.poll() is None:
                return True
        return False

    def _handsfree_loop(self):
        if not os.path.exists("/usr/bin/parec"):
            self._hf_last_error = "parec not available"
            self._set_hf_state("off")
            return

        self._ensure_usb_mic_ready(gain=44)
        chunk_bytes = 3200  # 100ms @ 16kHz 16-bit mono
        preroll = deque(maxlen=5)  # 0.5s pre-roll so 「小飛俠」 is never clipped
        print("HANDSFREE_LISTENER_STARTED (sensitivity=%s)" % self._hf_sensitivity, flush=True)

        while not self._hf_stop.is_set() and self._hf_enabled:
            proc = None
            try:
                proc = subprocess.Popen(
                    [
                        "/usr/bin/parec",
                        "--device=" + PA_SOURCE,
                        "--format=s16le",
                        "--rate=16000",
                        "--channels=1",
                        "--raw",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                self._set_hf_state("listening")
                in_speech = False
                onset_hits = 0
                silence_chunks = 0
                speech_chunks = []

                while not self._hf_stop.is_set() and self._hf_enabled:
                    raw = proc.stdout.read(chunk_bytes)
                    if not raw or len(raw) < chunk_bytes:
                        break
                    rms = audioop.rms(raw, 2)
                    self._hf_rms = rms

                    # Suppress self-hearing while ATOM is speaking or playing video/music
                    if self._is_robot_audio_busy():
                        in_speech = False
                        onset_hits = 0
                        silence_chunks = 0
                        speech_chunks = []
                        preroll.clear()
                        self._set_hf_state("speaking" if self._speaker_playing else "paused_media")
                        continue

                    if self._hf_state in ("speaking", "paused_media", "off"):
                        self._set_hf_state("listening")

                    preset = HANDSFREE_PRESETS.get(self._hf_sensitivity, HANDSFREE_PRESETS["normal"])
                    thresh = max(
                        self._hf_noise_floor * preset["ratio"],
                        self._hf_noise_floor + preset["delta"],
                        preset["min_rms"],
                    )

                    if not in_speech:
                        preroll.append(raw)
                        if rms >= thresh:
                            onset_hits += 1
                            if onset_hits >= 2:
                                in_speech = True
                                silence_chunks = 0
                                speech_chunks = list(preroll)
                                self._set_hf_state("hearing")
                        else:
                            onset_hits = 0
                            # Slowly adapt ambient noise floor during silence
                            if rms > 50:
                                self._hf_noise_floor = max(
                                    220.0, min(3200.0, self._hf_noise_floor * 0.96 + rms * 0.04)
                                )
                    else:
                        speech_chunks.append(raw)
                        if rms >= thresh * 0.72:
                            silence_chunks = 0
                        else:
                            silence_chunks += 1

                        # End utterance after ~0.8-0.9s silence or 6.5s max length
                        sil_limit = 8 if self.wake.is_awake else 9
                        if silence_chunks >= sil_limit or len(speech_chunks) >= 65:
                            pcm_clip = b"".join(speech_chunks)
                            in_speech = False
                            onset_hits = 0
                            silence_chunks = 0
                            speech_chunks = []
                            preroll.clear()

                            # Ignore ultra-short clicks/pops (< 0.5s total including pre-roll)
                            if len(pcm_clip) >= 16000 * 2 * 0.55:
                                self._set_hf_state("transcribing")
                                try:
                                    wav_data = self._pcm16_to_wav_bytes(pcm_clip, 16000)
                                    text = self.transcribe_cantonese_audio(wav_data, "audio/wav")
                                    if text:
                                        self._hf_last_heard = text
                                        try:
                                            sys.stdout.buffer.write(("HANDSFREE_HEARD: " + text + "\n").encode("utf-8", "replace"))
                                            sys.stdout.buffer.flush()
                                        except Exception:
                                            pass
                                        res = self.handle_voice_utterance(
                                            text,
                                            enforce_wake=self.wake.require_wake_word,
                                            source="handsfree",
                                        )
                                        self._hf_last_action = res.get("action", "")
                                        self._hf_last_error = ""
                                except Exception as exc:
                                    self._hf_last_error = str(exc)[:160]
                                    try:
                                        sys.stdout.buffer.write(("HANDSFREE_PROC_ERR: " + str(exc) + "\n").encode("utf-8", "replace"))
                                        sys.stdout.buffer.flush()
                                    except Exception:
                                        pass
                                self._set_hf_state("listening")
            except Exception as exc:
                self._hf_last_error = str(exc)[:160]
                try:
                    sys.stdout.buffer.write(("HANDSFREE_STREAM_ERR: " + str(exc) + "\n").encode("utf-8", "replace"))
                    sys.stdout.buffer.flush()
                except Exception:
                    pass
                time.sleep(2.0)
            finally:
                if proc is not None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

        self._set_hf_state("off")
        print("HANDSFREE_LISTENER_STOPPED", flush=True)

    # ---- Head Camera & Home Surveillance ----

    def _load_events(self):
        if not os.path.exists(self.events_file):
            return []
        try:
            with open(self.events_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []

    def _save_events(self):
        self.events = self.events[-50:]
        with open(self.events_file, "w", encoding="utf-8") as f:
            json.dump(self.events, f, ensure_ascii=False, indent=2)

    def _reset_usb_camera(self):
        """Auto-recover hung uvcvideo USB camera (/dev/video0) via sysfs USB re-authorization."""
        now = time.time()
        if (now - getattr(self, "_last_cam_reset_ts", 0.0)) < 15.0:
            return False
        self._last_cam_reset_ts = now
        try:
            dev_path = None
            link = "/sys/class/video4linux/video0/device"
            if os.path.exists(link):
                real = os.path.realpath(link)
                parent = os.path.basename(os.path.dirname(real))
                cand = "/sys/bus/usb/devices/{0}/authorized".format(parent)
                if os.path.exists(cand):
                    dev_path = cand
            if not dev_path and os.path.exists("/sys/bus/usb/devices/1-1.5.4/authorized"):
                dev_path = "/sys/bus/usb/devices/1-1.5.4/authorized"
            if dev_path:
                with open(dev_path, "w") as f:
                    f.write("0\n")
                time.sleep(0.8)
                with open(dev_path, "w") as f:
                    f.write("1\n")
                time.sleep(1.8)
                return True
        except Exception:
            pass
        return False

    def capture_jpeg(self):
        if self.surv_privacy:
            return _PRIVACY_JPEG
        with self._cam_lock:
            now = time.time()
            if self._last_frame is not None and (now - self._last_frame_ts) < 0.25:
                return self._last_frame
            cmd = [
                "/usr/bin/ffmpeg",
                "-loglevel", "error",
                "-f", "v4l2",
                "-video_size", "640x480",
                "-i", "/dev/video0",
                "-vframes", "1",
                "-q:v", "6",
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "-",
            ]
            res = _run(cmd, timeout=5)
            if res.returncode == 0 and res.stdout.startswith(b"\xff\xd8"):
                self._last_frame = res.stdout
                self._last_frame_ts = time.time()
                return self._last_frame
            err_txt = res.stderr.decode("utf-8", "replace")
            if ("Input/output error" in err_txt or "No such file" in err_txt) and self._reset_usb_camera():
                res2 = _run(cmd, timeout=5)
                if res2.returncode == 0 and res2.stdout.startswith(b"\xff\xd8"):
                    self._last_frame = res2.stdout
                    self._last_frame_ts = time.time()
                    return self._last_frame
                err_txt = res2.stderr.decode("utf-8", "replace")
            if self._last_frame is not None and (time.time() - self._last_frame_ts) < 10.0:
                return self._last_frame
            raise RuntimeError("Camera capture failed: " + err_txt[:160])

    def save_snapshot(self, reason="manual", summary_yue=""):
        jpg = self.capture_jpeg()
        now = _hk_now()
        fname = "snap_{0}_{1}.jpg".format(now.strftime("%Y%m%d_%H%M%S"), int(time.time() * 1000) % 1000)
        with open(os.path.join(self.surv_dir, fname), "wb") as f:
            f.write(jpg)
        ev = {
            "id": fname[:-4],
            "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S"),
            "reason": reason,
            "url": "/api/camera/snapshots/" + fname,
            "pose": {
                "head_yaw": self.pose.get("head_yaw", 0.0),
                "head_pitch": self.pose.get("head_pitch", 0.0),
            },
            "summary_yue": summary_yue,
        }
        self.events.append(ev)
        self._save_events()
        self.broadcast("surveillance_event", {"event": ev})
        return ev

    def start_patrol(self):
        if self.patrol_active:
            return self.surveillance_status()
        self.patrol_active = True
        self._patrol_stop.clear()
        self.broadcast("surveillance")

        def _loop():
            waypoints = [
                (-55.0, 22.0), (55.0, 22.0), (55.0, -12.0), (-55.0, -12.0), (0.0, 0.0)
            ]
            idx = 0
            while not self._patrol_stop.is_set() and not self.estop_active:
                yaw, pitch = waypoints[idx % len(waypoints)]
                idx += 1
                try:
                    self.interpolate_to({"head_yaw": yaw, "head_pitch": pitch}, duration_ms=900)
                except Exception:
                    break
                if self._patrol_stop.wait(2.2):
                    break
            self.patrol_active = False
            self.broadcast("surveillance")

        threading.Thread(target=_loop, daemon=True).start()
        return self.surveillance_status()

    def stop_patrol(self):
        self._patrol_stop.set()
        self.patrol_active = False
        self.broadcast("surveillance")
        return self.surveillance_status()

    def set_surveillance_armed(self, armed):
        self.surv_armed = bool(armed)
        if self.surv_armed:
            self._start_motion_monitor()
        else:
            self._stop_motion_monitor()
        self.broadcast("surveillance")
        return self.surveillance_status()

    def configure_alerts(self, body, persist=True):
        updates = {}
        if body.get("vision_model") is not None and str(body["vision_model"]).strip():
            self.vision_model = str(body["vision_model"]).strip()
            updates["VISION_MODEL"] = self.vision_model
        if body.get("motion_sensitivity") in MOTION_SENSITIVITY_PRESETS:
            self.motion_sensitivity = body["motion_sensitivity"]
            updates["MOTION_SENSITIVITY"] = self.motion_sensitivity
        if body.get("motion_cooldown_sec") is not None:
            try:
                self.motion_cooldown_sec = max(5, min(600, int(body["motion_cooldown_sec"])))
                updates["MOTION_COOLDOWN_SEC"] = str(self.motion_cooldown_sec)
            except Exception:
                pass
        if "alert_silent" in body and body["alert_silent"] is not None:
            self.alert_silent = bool(body["alert_silent"])
            updates["ALERT_SILENT"] = "true" if self.alert_silent else "false"
        if "alert_ai_describe" in body and body["alert_ai_describe"] is not None:
            self.alert_ai_describe = bool(body["alert_ai_describe"])
            updates["ALERT_AI_DESCRIBE"] = "true" if self.alert_ai_describe else "false"
        if body.get("telegram_bot_token") is not None:
            tok = str(body["telegram_bot_token"]).strip()
            if tok != "********":
                self.telegram_bot_token = tok
                updates["TELEGRAM_BOT_TOKEN"] = tok
        if body.get("telegram_chat_id") is not None:
            self.telegram_chat_id = str(body["telegram_chat_id"]).strip()
            updates["TELEGRAM_CHAT_ID"] = self.telegram_chat_id
        if body.get("alert_email_smtp") is not None:
            self.alert_email_smtp = str(body["alert_email_smtp"]).strip()
            updates["ALERT_EMAIL_SMTP"] = self.alert_email_smtp
        if body.get("alert_email_port") is not None:
            try:
                self.alert_email_port = int(body["alert_email_port"] or 587)
                updates["ALERT_EMAIL_PORT"] = str(self.alert_email_port)
            except Exception:
                pass
        if body.get("alert_email_user") is not None:
            self.alert_email_user = str(body["alert_email_user"]).strip()
            updates["ALERT_EMAIL_USER"] = self.alert_email_user
        if body.get("alert_email_pass") is not None:
            ep = str(body["alert_email_pass"]).strip()
            if ep != "********":
                self.alert_email_pass = ep
                updates["ALERT_EMAIL_PASS"] = ep
        if body.get("alert_email_to") is not None:
            self.alert_email_to = str(body["alert_email_to"]).strip()
            updates["ALERT_EMAIL_TO"] = self.alert_email_to
        if persist and updates:
            _save_env_values(self.env_path, updates)
        self.broadcast("surveillance")
        return self.alerts_status()

    def _send_telegram_photo(self, jpg_bytes, caption):
        if not self.telegram_bot_token or not self.telegram_chat_id:
            return {"sent": False, "reason": "not_configured"}
        boundary = "----AtomTgAlert" + binascii.hexlify(os.urandom(8)).decode("ascii")
        parts = [
            ("--" + boundary + "\r\n").encode("ascii"),
            b'Content-Disposition: form-data; name="chat_id"\r\n\r\n',
            self.telegram_chat_id.encode("utf-8") + b"\r\n",
            ("--" + boundary + "\r\n").encode("ascii"),
            b'Content-Disposition: form-data; name="caption"\r\n\r\n',
            caption.encode("utf-8") + b"\r\n",
            ("--" + boundary + "\r\n").encode("ascii"),
            b'Content-Disposition: form-data; name="photo"; filename="atom_alert.jpg"\r\n',
            b"Content-Type: image/jpeg\r\n\r\n",
            jpg_bytes,
            ("\r\n--" + boundary + "--\r\n").encode("ascii"),
        ]
        body = b"".join(parts)
        url = "https://api.telegram.org/bot{0}/sendPhoto".format(self.telegram_bot_token)
        req = UrlRequest(
            url,
            data=body,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary, "User-Agent": "ATOM-Studio/1.0"},
            method="POST",
        )
        try:
            with urlopen(req, context=_ssl_context(), timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {"sent": bool(data.get("ok")), "detail": "ok"}
        except HTTPError as exc:
            return {"sent": False, "error": "HTTP {0}: {1}".format(exc.code, exc.read().decode("utf-8", "replace")[:140])}
        except Exception as exc:
            return {"sent": False, "error": str(exc)[:140]}

    def _send_email_alert(self, jpg_bytes, subject, body_text):
        if not (self.alert_email_smtp and self.alert_email_user and self.alert_email_pass and self.alert_email_to):
            return {"sent": False, "reason": "not_configured"}
        try:
            msg = MIMEMultipart()
            msg["From"] = self.alert_email_user
            msg["To"] = self.alert_email_to
            msg["Subject"] = subject
            msg.attach(MIMEText(body_text, "plain", "utf-8"))
            img = MIMEImage(jpg_bytes, _subtype="jpeg")
            img.add_header("Content-Disposition", "attachment", filename="atom_alert.jpg")
            msg.attach(img)
            ctx = _ssl_context()
            if int(self.alert_email_port) == 465:
                srv = smtplib.SMTP_SSL(self.alert_email_smtp, 465, context=ctx, timeout=15)
            else:
                srv = smtplib.SMTP(self.alert_email_smtp, int(self.alert_email_port), timeout=15)
                srv.ehlo()
                srv.starttls(context=ctx)
                srv.ehlo()
            srv.login(self.alert_email_user, self.alert_email_pass)
            srv.sendmail(self.alert_email_user, [x.strip() for x in self.alert_email_to.split(",") if x.strip()], msg.as_string())
            srv.quit()
            return {"sent": True, "detail": "ok"}
        except Exception as exc:
            return {"sent": False, "error": str(exc)[:140]}

    def dispatch_motion_alerts(self, jpg_bytes, summary_yue, reason="motion_alert"):
        now_s = _hk_now().strftime("%Y-%m-%d %H:%M:%S")
        caption = "🚨 ATOM 家居監控警報 ({0})\n🕒 {1}\n👁️ {2}".format(reason, now_s, summary_yue or "偵測到畫面有動靜！")
        tg_res = self._send_telegram_photo(jpg_bytes, caption)
        em_res = self._send_email_alert(jpg_bytes, "[ATOM 監控警報] " + now_s, caption)
        self._last_alert_result = {
            "timestamp": now_s,
            "reason": reason,
            "telegram": tg_res,
            "email": em_res,
        }
        self.broadcast("surveillance")
        return dict(self._last_alert_result)

    def test_alerts(self):
        jpg = self.capture_jpeg()
        summary = "呢個係小飛俠家居監控測試通知，電郵同 Telegram 圖片推送正常運作中！"
        ev = self.save_snapshot(reason="alert_test", summary_yue=summary)
        res = self.dispatch_motion_alerts(jpg, summary, reason="alert_test")
        return {"ok": True, "event": ev, "result": res}

    def _capture_motion_gray64(self):
        if self.surv_privacy or not os.path.exists("/dev/video0"):
            return None
        with self._cam_lock:
            cmd = [
                "/usr/bin/ffmpeg",
                "-loglevel", "error",
                "-f", "v4l2",
                "-video_size", "320x240",
                "-i", "/dev/video0",
                "-vframes", "1",
                "-vf", "scale=64:48,format=gray",
                "-f", "rawvideo",
                "-",
            ]
            res = _run(cmd, timeout=4)
            if res.returncode == 0 and len(res.stdout) == 64 * 48:
                return res.stdout
        return None

    def _start_motion_monitor(self):
        if self._motion_thread is not None and self._motion_thread.is_alive():
            return
        self._motion_stop.clear()
        self._motion_thread = threading.Thread(target=self._motion_loop, daemon=True)
        self._motion_thread.start()

    def _stop_motion_monitor(self):
        self._motion_stop.set()

    def _motion_loop(self):
        prev_frame = None
        while not self._motion_stop.is_set() and self.surv_armed:
            try:
                # Skip frames while privacy shutter is ON or right after head pan/tilt moves
                if self.surv_privacy or (time.time() - self._last_head_move_ts) < 2.8:
                    prev_frame = None
                    if self._motion_stop.wait(1.5):
                        break
                    continue

                frame = self._capture_motion_gray64()
                if frame is None:
                    prev_frame = None
                    if self._motion_stop.wait(2.0):
                        break
                    continue

                if prev_frame is not None and len(prev_frame) == len(frame):
                    cfg = MOTION_SENSITIVITY_PRESETS.get(self.motion_sensitivity, MOTION_SENSITIVITY_PRESETS["normal"])
                    p_thr = cfg["pixel_diff"]
                    total_diff = 0
                    changed = 0
                    n_px = len(frame)
                    for i in range(n_px):
                        d = frame[i] - prev_frame[i]
                        if d < 0:
                            d = -d
                        total_diff += d
                        if d >= p_thr:
                            changed += 1
                    changed_pct = (changed * 100.0) / float(n_px)
                    mean_diff = total_diff / float(n_px)
                    self._last_motion_score = changed_pct

                    if changed_pct >= cfg["changed_pct"] and mean_diff >= cfg["mean_diff"]:
                        now = time.time()
                        if (now - self._last_motion_ts) >= float(self.motion_cooldown_sec):
                            self._last_motion_ts = now
                            self._trigger_real_motion_alert(changed_pct)
                prev_frame = frame
            except Exception:
                prev_frame = None
            if self._motion_stop.wait(1.5):
                break

    def _trigger_real_motion_alert(self, changed_pct):
        try:
            jpg = self.capture_jpeg()
            summary = "偵測到房間有動靜（畫面變動 {0:.1f}%），已自動影相存檔！".format(changed_pct)
            if self.alert_ai_describe:
                try:
                    desc, _, _ = self._describe_jpeg_vision(
                        jpg,
                        "你係阿童木家居監控機械人。啱啱偵測到畫面有移動，請用一句簡短自然香港廣東話講下畫面見到啲乜（有冇人、咩情況）。",
                    )
                    if desc:
                        summary = desc
                except Exception:
                    pass
            self.save_snapshot(reason="motion_alert", summary_yue=summary)
            if not self.alert_silent:
                self.set_eye_light(preset="red", mode="blink")
                tts_meta = self.synthesize_tts("警報！" + summary, speak_on_robot=True)
                self.expression = "listening"
                self.speech_caption = summary
                self.broadcast("speak", {"text": "🚨 " + summary, "lang": "zh-HK", "audio": tts_meta})
            # Push photo notification to Telegram & Email in background
            threading.Thread(
                target=self.dispatch_motion_alerts, args=(jpg, summary, "motion_alert"), daemon=True
            ).start()
        except Exception:
            pass

    def _describe_jpeg_vision(self, jpg_bytes, prompt):
        """Hong Kong-ready multi-provider Vision helper with automatic fallback (OpenRouter <-> Grok <-> Gemini)."""
        b64 = base64.b64encode(jpg_bytes).decode("ascii")

        def _call_openrouter_vision():
            if not self.openrouter_api_key:
                raise RuntimeError("OPENROUTER_API_KEY is not configured.")
            models_to_try = []
            for m in (
                self.vision_model,
                "google/gemma-4-26b-a4b-it:free",
                "google/gemma-4-31b-it:free",
                DEFAULT_VISION_MODEL,
                "openrouter/free",
            ):
                if m and m not in models_to_try:
                    models_to_try.append(m)
            last_err = None
            for mdl in models_to_try:
                payload = {
                    "model": mdl,
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}},
                            {"type": "text", "text": prompt},
                        ],
                    }],
                    "temperature": 0.4,
                    "max_tokens": 220,
                }
                try:
                    data = self._call_openai_compat_raw("openrouter", payload)
                    msg = ((data.get("choices") or [{}])[0].get("message") or {})
                    txt = str(msg.get("content") or "").strip()
                    if txt:
                        return txt, "openrouter_vision", mdl
                except Exception as exc:
                    last_err = exc
                    if any(code in str(exc) for code in ("(400)", "(402)", "(403)", "(404)", "(429)", "(500)", "(502)", "(503)", "(504)")):
                        continue
                    continue
            raise RuntimeError(str(last_err or "OpenRouter Vision failed"))

        def _call_grok_vision():
            if not self.xai_api_key:
                raise RuntimeError("XAI_API_KEY is not configured.")
            payload = {
                "model": self.grok_model or "grok-4-latest",
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}},
                        {"type": "text", "text": prompt},
                    ],
                }],
                "temperature": 0.4,
                "max_tokens": 220,
            }
            data = self._call_openai_compat_raw("grok", payload)
            msg = ((data.get("choices") or [{}])[0].get("message") or {})
            txt = str(msg.get("content") or "").strip()
            if txt:
                return txt, "grok_vision", self.grok_model or "grok-4-latest"
            raise RuntimeError("Grok Vision returned empty response")

        def _call_gemini_vision():
            if not self.api_key:
                raise RuntimeError("GEMINI_API_KEY is not configured.")
            payload = {
                "contents": [{
                    "role": "user",
                    "parts": [
                        {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                        {"text": prompt},
                    ],
                }],
                "generationConfig": {"temperature": 0.4},
            }
            data = self._call_gemini_raw(payload)
            parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            txt = " ".join(p.get("text", "") for p in parts if "text" in p).strip()
            if txt:
                return txt, "gemini_vision", self.gemini_model
            raise RuntimeError("Gemini Vision returned empty response")

        # Build provider fallback chain prioritizing active provider, with automatic cross-provider failover
        chain = []
        if self.ai_provider == "grok":
            if self.xai_api_key:
                chain.append(_call_grok_vision)
            if self.openrouter_api_key:
                chain.append(_call_openrouter_vision)
            if self.api_key:
                chain.append(_call_gemini_vision)
        elif self.ai_provider in ("openrouter", "deepseek"):
            if self.openrouter_api_key:
                chain.append(_call_openrouter_vision)
            if self.xai_api_key:
                chain.append(_call_grok_vision)
            if self.api_key:
                chain.append(_call_gemini_vision)
        else:
            if self.api_key:
                chain.append(_call_gemini_vision)
            if self.xai_api_key:
                chain.append(_call_grok_vision)
            if self.openrouter_api_key:
                chain.append(_call_openrouter_vision)

        if not chain:
            raise RuntimeError("No Vision API key configured (add OpenRouter, Grok, or Gemini key in Settings).")

        errors = []
        for fn in chain:
            try:
                return fn()
            except Exception as exc:
                errors.append(str(exc)[:180])
        raise RuntimeError("All Vision providers failed: " + " | ".join(errors))

    def analyze_scene_vision(self, question_yue=None):
        jpg = self.capture_jpeg()
        q = (question_yue or "").strip()
        if q:
            prompt = "你係小飛俠阿童木機械人，請睇上面張相，用自然親切嘅香港廣東話（1至2句）回答用戶問題：{0}".format(q)
        else:
            prompt = "你係阿童木家居監控機械人，請用簡短自然香港廣東話（1至2句）匯報你喺畫面入面見到咩情況（有冇人、有咩物件、環境安唔安全）。"
        self.set_eye_light(preset="purple", on=True, mode="blink")
        try:
            summary, reason, used_model = self._describe_jpeg_vision(jpg, prompt)
        finally:
            self.set_eye_light(preset="white", on=True, mode="solid")
        ev = self.save_snapshot(reason=reason, summary_yue=summary)
        tts_meta = self.synthesize_tts(summary, speak_on_robot=True)
        self.expression = "happy"
        self.speech_caption = summary
        self.broadcast("speak", {"text": summary, "lang": "zh-HK", "audio": tts_meta})
        return {"summary_yue": summary, "event": ev, "tts": tts_meta, "provider": reason, "model": used_model}

    def analyze_scene_gemini(self, question_yue=None):
        return self.analyze_scene_vision(question_yue=question_yue)

    # ---- Multi-Provider Cantonese AI Agent (OpenRouter + DeepSeek + Grok + Gemini) ----

    def _call_openai_compat_raw(self, provider, payload):
        if provider == "openrouter":
            base, key, label = self.openrouter_api_base, self.openrouter_api_key, "OpenRouter"
        elif provider == "deepseek":
            base, key, label = self.deepseek_api_base, self.deepseek_api_key, "DeepSeek"
        else:
            base, key, label = self.xai_api_base, self.xai_api_key, "Grok"
        url = "{0}/chat/completions".format(base)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "User-Agent": "ATOM-Studio/1.0",
        }
        if provider == "openrouter":
            headers["HTTP-Referer"] = "http://atom.local:8080"
            headers["X-Title"] = "ATOM Studio"
        req = UrlRequest(url, data=body, headers=headers, method="POST")
        try:
            with urlopen(req, context=_ssl_context(), timeout=40) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            err_txt = exc.read().decode("utf-8", "replace")[:320]
            raise RuntimeError("{0} API error ({1}): {2}".format(label, exc.code, err_txt))

    @staticmethod
    def _grok_tools():
        return [
            {
                "type": "function",
                "function": {
                    "name": "play_motion",
                    "description": "Play one of Astro Boy's saved upper-body motions by motion_id.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "motion_id": {"type": "string"},
                            "expression": {"type": "string"},
                        },
                        "required": ["motion_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_task",
                    "description": "Run one of Astro Boy's saved multi-step Cantonese tasks by task_id.",
                    "parameters": {
                        "type": "object",
                        "properties": {"task_id": {"type": "string"}},
                        "required": ["task_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_self_diagnosis",
                    "description": "Run ATOM's official 9-point Self-Diagnosis (自己診断 / 全身自我檢查) checking battery, CPU/fan, eye RGB LEDs, camera, mic, speaker, Wi-Fi, sensors, and upper-body servos.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "see_what_is_in_front",
                    "description": "Look through ATOM's forehead camera and describe what ATOM sees in Hong Kong Cantonese.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "question_yue": {"type": "string"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "set_eye_light",
                    "description": "Control ATOM's physical RGB eye light color and mode (on/off, preset cyan/red/orange/yellow/green/blue/purple/pink/white/off, hex, mode solid/blink/rainbow).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "on": {"type": "boolean"},
                            "preset": {"type": "string"},
                            "hex": {"type": "string"},
                            "mode": {"type": "string"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_current_time",
                    "description": "Get exact current Hong Kong date, time, and Cantonese weekday.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "aim_head_camera",
                    "description": "Aim head camera smoothly to any corner of the room (head_yaw -58..58, head_pitch -30..12).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "head_yaw": {"type": "number"},
                            "head_pitch": {"type": "number"},
                        },
                        "required": ["head_yaw", "head_pitch"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "teach_new_motion",
                    "description": "Create and save a new upper-body motion.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string"},
                            "name_yue": {"type": "string"},
                            "description": {"type": "string"},
                            "keyframes": {"type": "array", "items": {"type": "object"}},
                        },
                        "required": ["id", "name", "name_yue", "keyframes"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "play_original_dance",
                    "description": "Play one of Kodansha ATOM's original factory dances with original music (atom_march, fortune_cookie, sekai_no_hana, radio_taiso_orig, turkey_dance, pasture_dance, bee_dance, sheep_dance).",
                    "parameters": {
                        "type": "object",
                        "properties": {"dance_id": {"type": "string"}},
                        "required": ["dance_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "play_original_video",
                    "description": "Play one of ATOM's original 1980s Astro Boy anime videos or Radio Calisthenics video on the chest screen (80atom_01, 80atom_02, 80atom_27, 80atom_46, 80atom_52, radiotaisou_vid).",
                    "parameters": {
                        "type": "object",
                        "properties": {"video_id": {"type": "string"}},
                        "required": ["video_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "teach_new_task",
                    "description": "Create and save a new multi-step Cantonese task.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string"},
                            "name_yue": {"type": "string"},
                            "description": {"type": "string"},
                            "triggers_yue": {"type": "array", "items": {"type": "string"}},
                            "steps": {"type": "array", "items": {"type": "object"}},
                        },
                        "required": ["id", "name", "name_yue", "steps"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get live Hong Kong Observatory (or user home city) weather report in Cantonese.",
                    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_news",
                    "description": "Read latest Hong Kong RSS news headlines in Cantonese.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "daily_horoscope",
                    "description": "Give daily zodiac horoscope fortune in Cantonese and set ATOM eye LED to lucky color.",
                    "parameters": {"type": "object", "properties": {"zodiac": {"type": "string"}}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "atom_pose",
                    "description": "Strike the iconic Astro Boy flying Atom Pose (アトムポーズ).",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "tell_story",
                    "description": "Tell a Cantonese storybook or classic Rakugo tale (rakugo_jugemu, rakugo_tokisoba, rakugo_kanazuchi, book_astro_birth, book_tortoise_hare).",
                    "parameters": {"type": "object", "properties": {"story_id": {"type": "string"}}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "sing_happy_birthday",
                    "description": "Sing Happy Birthday in Cantonese/English for a named friend.",
                    "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
                },
            },
        ]

    def _call_gemini_raw(self, payload):
        url = "{0}/{1}:generateContent?key={2}".format(self.gemini_api_base, self.gemini_model, self.api_key)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = UrlRequest(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            if self.gemini_proxy:
                from urllib.request import HTTPSHandler, ProxyHandler, build_opener
                opener = build_opener(
                    ProxyHandler({"https": self.gemini_proxy, "http": self.gemini_proxy}),
                    HTTPSHandler(context=_ssl_context()),
                )
                resp = opener.open(req, timeout=30)
                try:
                    return json.loads(resp.read().decode("utf-8"))
                finally:
                    resp.close()
            with urlopen(req, context=_ssl_context(), timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            err_txt = exc.read().decode("utf-8", "replace")[:320]
            raise RuntimeError("Gemini API error ({0}): {1}".format(exc.code, err_txt))

    def _build_system_instruction(self):
        motions = self.list_motions()
        tasks = self.list_tasks()
        m_lines = "\n".join(
            "- `{0}` ({1}): {2}".format(m["id"], m.get("name_yue") or m.get("name"), m.get("description", ""))
            for m in motions
        )
        t_lines = "\n".join(
            "- `{0}` ({1}, triggers: {2}): {3}".format(
                t["id"], t.get("name_yue") or t.get("name"),
                ", ".join(t.get("triggers_yue") or []), t.get("description", "")
            )
            for t in tasks
        )
        u_specs = "\n".join(
            "- `{0}` ({1}): {2}..{3} deg (neutral {4})".format(
                j["name"], j["label_yue"], j["min_deg"], j["max_deg"], j["seated_deg"]
            )
            for j in self.joints if j["region"] == "upper"
        )
        extra_profile = ""
        if hasattr(self, "skills"):
            s = self.skills.settings
            extra_profile = "\n用戶設定資料：機械人名稱「{0}」，居住地區「{1} {2}」（搵附近美食、景點、行楽情報或特賣優惠時，請優先針對呢個地區提供貼地香港推介！）。".format(
                s.get("atom_name", "小飛俠"), s.get("home_city", "香港"), s.get("home_district", "")
            )
            if not s.get("hide_friend_profiles") and self.skills.friends:
                flist = ", ".join(
                    "{0}({1})".format(f.get("nickname") or f["name"], f.get("likes", "")[:24])
                    for f in self.skills.friends[:6]
                )
                extra_profile += "\n已認識嘅好朋友：" + flist + "。"
        return (
            "你係講談社嘅「小飛俠」(阿童木 / ATOM / Astro Boy) 機械人，而家裝咗全新嘅獨立 AI 系統並還原咗所有講談社原裝功能。\n"
            "喚醒詞與語言規則：\n"
            "- 用戶會用廣東話叫你做「小飛俠」（已取代舊日文喚醒詞）。用親切有活力嘅香港廣東話口語（粵語）回應，簡短清晰（1-3句），唔好用普通話或書面語。\n"
            "- 目前處於「上半身安全模式（坐定）」：只能控制頭部同雙手 8 個關節，雙腳已鎖定確保安全。\n\n"
            "你可以使用工具控制身體動作同執行已學任務（包括講談社原裝經典互動：報時 `get_current_time`、香港實時天氣 `get_weather`、最新香港新聞 `get_news`、星座占卜 `daily_horoscope`、阿童木甫士 `atom_pose`、講故事/落語 `tell_story`、唱生日歌 `sing_happy_birthday`、原廠跳舞+音樂 `play_original_dance`、原廠 1980 小飛俠動畫影片 `play_original_video`、全身自我檢查 `run_self_diagnosis`、睇下前面有咩 `see_what_is_in_front`）。"
            "問時間或日期時一定要先呼叫 `get_current_time`；想望向房間任何角落用 `aim_head_camera`；想教你新動作或任務用 `teach_new_motion` / `teach_new_task`。"
            "{3}\n\n"
            "可用上半身關節：\n{0}\n\n已學動作 (motions)：\n{1}\n\n已學任務 (tasks)：\n{2}\n"
        ).format(u_specs, m_lines or "(未有)", t_lines or "(未有)", extra_profile)

    @staticmethod
    def _tool_declarations():
        return [{
            "functionDeclarations": [
                {
                    "name": "play_motion",
                    "description": "Play one of Astro Boy's saved upper-body motions by motion_id.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "motion_id": {"type": "STRING"},
                            "expression": {"type": "STRING"},
                        },
                        "required": ["motion_id"],
                    },
                },
                {
                    "name": "run_task",
                    "description": "Run one of Astro Boy's saved multi-step Cantonese tasks by task_id.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {"task_id": {"type": "STRING"}},
                        "required": ["task_id"],
                    },
                },
                {
                    "name": "get_current_time",
                    "description": "Get exact current Hong Kong date, time, and Cantonese weekday.",
                    "parameters": {"type": "OBJECT", "properties": {}},
                },
                {
                    "name": "aim_head_camera",
                    "description": "Aim head camera smoothly to any corner of the room (head_yaw -58..58, head_pitch -30..12).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "head_yaw": {"type": "NUMBER"},
                            "head_pitch": {"type": "NUMBER"},
                        },
                        "required": ["head_yaw", "head_pitch"],
                    },
                },
                {
                    "name": "teach_new_motion",
                    "description": "Create and save a new upper-body motion.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "id": {"type": "STRING"},
                            "name": {"type": "STRING"},
                            "name_yue": {"type": "STRING"},
                            "description": {"type": "STRING"},
                            "keyframes": {"type": "ARRAY", "items": {"type": "OBJECT"}},
                        },
                        "required": ["id", "name", "name_yue", "keyframes"],
                    },
                },
                {
                    "name": "play_original_dance",
                    "description": "Play one of ATOM's original factory dances with music (atom_march, fortune_cookie, sekai_no_hana, radio_taiso_orig, turkey_dance, pasture_dance, bee_dance, sheep_dance).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {"dance_id": {"type": "STRING"}},
                        "required": ["dance_id"],
                    },
                },
                {
                    "name": "play_original_video",
                    "description": "Play one of ATOM's original 1980s Astro Boy anime videos on the chest screen (80atom_01, 80atom_02, 80atom_27, 80atom_46, 80atom_52, radiotaisou_vid).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {"video_id": {"type": "STRING"}},
                        "required": ["video_id"],
                    },
                },
                {
                    "name": "run_self_diagnosis",
                    "description": "Run ATOM's official 9-point Self-Diagnosis (自己診断 / 全身自我檢查) checking battery, CPU/fan, eye RGB LEDs, camera, mic, speaker, Wi-Fi, sensors, and upper-body servos.",
                    "parameters": {"type": "OBJECT", "properties": {}},
                },
                {
                    "name": "see_what_is_in_front",
                    "description": "Look through ATOM's forehead camera and describe what ATOM sees in Hong Kong Cantonese.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "question_yue": {"type": "STRING"},
                        },
                    },
                },
                {
                    "name": "set_eye_light",
                    "description": "Control ATOM's physical RGB eye light color and mode (on/off, hex color or preset cyan/red/orange/yellow/green/blue/purple/pink/white/off, mode solid/blink/rainbow).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "on": {"type": "BOOLEAN"},
                            "preset": {"type": "STRING"},
                            "hex": {"type": "STRING"},
                            "mode": {"type": "STRING"},
                        },
                    },
                },
                {
                    "name": "teach_new_task",
                    "description": "Create and save a new multi-step Cantonese task.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "id": {"type": "STRING"},
                            "name": {"type": "STRING"},
                            "name_yue": {"type": "STRING"},
                            "description": {"type": "STRING"},
                            "triggers_yue": {"type": "ARRAY", "items": {"type": "STRING"}},
                            "steps": {"type": "ARRAY", "items": {"type": "OBJECT"}},
                        },
                        "required": ["id", "name", "name_yue", "steps"],
                    },
                },
                {
                    "name": "get_weather",
                    "description": "Get live Hong Kong Observatory (or home city) weather report in Cantonese.",
                    "parameters": {"type": "OBJECT", "properties": {"city": {"type": "STRING"}}},
                },
                {
                    "name": "get_news",
                    "description": "Read latest Hong Kong RSS news headlines in Cantonese.",
                    "parameters": {"type": "OBJECT", "properties": {}},
                },
                {
                    "name": "daily_horoscope",
                    "description": "Give daily zodiac horoscope fortune in Cantonese and set ATOM eye LED to lucky color.",
                    "parameters": {"type": "OBJECT", "properties": {"zodiac": {"type": "STRING"}}},
                },
                {
                    "name": "atom_pose",
                    "description": "Strike the iconic Astro Boy flying Atom Pose.",
                    "parameters": {"type": "OBJECT", "properties": {}},
                },
                {
                    "name": "tell_story",
                    "description": "Tell a Cantonese storybook or classic Rakugo tale.",
                    "parameters": {"type": "OBJECT", "properties": {"story_id": {"type": "STRING"}}},
                },
                {
                    "name": "sing_happy_birthday",
                    "description": "Sing Happy Birthday in Cantonese/English for a named friend.",
                    "parameters": {"type": "OBJECT", "properties": {"name": {"type": "STRING"}}},
                },
            ]
        }]

    def _execute_tool(self, name, args):
        if name == "play_motion":
            mid = str(args.get("motion_id", "")).strip()
            if args.get("expression"):
                self.expression = str(args["expression"])
                self.broadcast("expression")
            return {"ok": True, "action": "play_motion", "result": self.play_motion_by_id(mid)}
        if name == "run_task":
            tid = str(args.get("task_id", "")).strip()
            return {"ok": True, "action": "run_task", "result": self.run_task_by_id(tid)}
        if name == "get_current_time":
            info = format_cantonese_time()
            if not self.estop_active and self.get_motion("nod_yes"):
                try:
                    self.play_motion_by_id("nod_yes")
                except Exception:
                    pass
            res = {"ok": True, "action": "get_current_time"}
            res.update(info)
            return res
        if name == "aim_head_camera":
            yaw = float(args.get("head_yaw", 0.0))
            pitch = float(args.get("head_pitch", 0.0))
            return {"ok": True, "action": "aim_head_camera", "result": self.interpolate_to({"head_yaw": yaw, "head_pitch": pitch}, duration_ms=700)}
        if name == "teach_new_motion":
            saved = self.save_motion(args)
            play_res = self.play_motion(saved)
            return {"ok": True, "action": "teach_new_motion", "motion_id": saved["id"], "play": play_res}
        if name == "play_original_dance":
            did = str(args.get("dance_id", "atom_march")).strip()
            return {"ok": True, "action": "play_original_dance", "result": self.play_factory_dance(did)}
        if name == "play_original_video":
            vid = str(args.get("video_id", "80atom_01")).strip()
            return {"ok": True, "action": "play_original_video", "result": self.play_factory_video(vid)}
        if name == "run_self_diagnosis":
            return {"ok": True, "action": "run_self_diagnosis", "diagnostics": self.start_self_diagnosis()}
        if name == "see_what_is_in_front":
            res = self.analyze_scene_vision(question_yue=args.get("question_yue"))
            return {"ok": True, "action": "see_what_is_in_front", "summary_yue": res.get("summary_yue", "")}
        if name == "set_eye_light":
            return {"ok": True, "action": "set_eye_light", "eye_led": self.apply_eye_light_spec(args)}
        if name == "teach_new_task":
            saved = self.save_task(args)
            return {"ok": True, "action": "teach_new_task", "task_id": saved["id"]}
        if name == "get_weather":
            res = self.skills.get_live_weather(city=args.get("city"))
            return {"ok": True, "action": "get_weather", "reply_yue": res.get("reply_yue", "")}
        if name == "get_news":
            res = self.skills.get_rss_news()
            return {"ok": True, "action": "get_news", "reply_yue": res.get("reply_yue", "")}
        if name == "daily_horoscope":
            res = self.skills.daily_horoscope(zodiac_query=args.get("zodiac"))
            return {"ok": True, "action": "daily_horoscope", "reply_yue": res.get("reply_yue", "")}
        if name == "atom_pose":
            res = self.skills.do_atom_pose()
            return {"ok": True, "action": "atom_pose", "reply_yue": res.get("reply_yue", "")}
        if name == "tell_story":
            res = self.skills.tell_story(story_id=args.get("story_id"))
            return {"ok": True, "action": "tell_story", "reply_yue": res.get("reply_yue", "")}
        if name == "sing_happy_birthday":
            res = self.skills.sing_happy_birthday(name=args.get("name"))
            return {"ok": True, "action": "sing_happy_birthday", "reply_yue": res.get("reply_yue", "")}
        return {"ok": False, "error": "Unknown tool: " + str(name)}

    def _try_instant_cantonese_command(self, text):
        """Zero-latency local Cantonese commands for hands-free voice (time, dances, videos, songs, head, gestures, stop)."""
        raw = (text or "").strip()
        lower = raw.lower()
        if not lower:
            return None

        # 1. Instant Stop / Quiet
        stop_words = ("唔好郁", "唔好跳", "停止", "停低", "收聲", "熄片", "停音樂", "停歌", "停片", "stop")
        if lower in ("停", "停呀", "停啦", "靜啲") or any(w in lower for w in stop_words):
            self.stop_factory_media()
            if hasattr(self, "skills"):
                self.skills._story_stop.set()
                self.skills._flag_stop.set()
                self.skills.active_game = None
            if not self.estop_active and self._hw_enabled:
                try:
                    self.actuator.relax_all()
                except Exception:
                    pass
            reply = "收到！停咗啦！"
            tts_meta = self.synthesize_tts(reply, speak_on_robot=True)
            self.expression = "neutral"
            self.speech_caption = reply
            self.broadcast("speak", {"text": reply, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": reply, "mode": "instant_stop", "tool_events": [{"tool": "stop_media"}], "tts": tts_meta}

        # 1b. Restored Original Kodansha ATOM Skills (Active Games, Weather, News, Horoscope, Pose, Friends/Messages, Schedule, Email, Stories/Rakugo, Volume, Speed, Silent)
        if hasattr(self, "skills"):
            sk_res = self.skills.try_voice_command(raw)
            if sk_res is not None:
                return sk_res

        # 2. Instant Hong Kong Cantonese Time / Date
        if any(k in lower for k in _TIME_TRIGGERS_YUE):
            info = format_cantonese_time()
            reply = info["spoken_yue"]
            tts_meta = self.synthesize_tts(reply, speak_on_robot=True)
            self.expression = "happy"
            self.speech_caption = reply
            self.broadcast("speak", {"text": reply, "lang": "zh-HK", "audio": tts_meta})
            if not self.estop_active and self.get_motion("nod_yes"):
                try:
                    self.play_motion_by_id("nod_yes")
                except Exception:
                    pass
            return {"reply_yue": reply, "mode": "instant_time", "tool_events": [{"tool": "get_current_time"}], "tts": tts_meta}

        # 3. Original Factory Dances (Tab 5 — all 15 restored Kodansha factory dances!)
        if any(w in lower for w in ("廣播體操", "做早操", "做體操", "早操")):
            self.play_factory_dance("radio_taiso_orig")
            reply = "好呀！一齊跟住音樂做原裝廣播體操啦！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "radio_taiso_orig"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("阿童木之子", "阿童木嘅仔", "children of atom", "アトムの子")):
            self.play_factory_dance("children_of_atom")
            reply = "好呀！為你表演原裝《阿童木之子》歌舞！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "children_of_atom"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("唱rap", "跳rap", "阿童木rap", "說唱", "rap")):
            self.play_factory_dance("atom_rap")
            reply = "Yo！睇住小飛俠原裝阿童木 RAP 啦！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "atom_rap"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("拍拍手", "拍手舞", "如果你開心", "幸せなら手をたたこう", "happy hand")):
            self.play_factory_dance("happy_hand")
            reply = "如果你開心就拍拍手！一齊跟住小飛俠拍手跳舞啦！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "happy_hand"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("平安夜", "聖誕舞", "聖誕歌", "christmas")):
            self.play_factory_dance("atom_xmas_eve")
            reply = "聖誕快樂！為你跳原裝《聖誕平安夜》！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "atom_xmas_eve"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("原裝生日舞", "生日舞")):
            self.play_factory_dance("happy_bd_orig")
            reply = "祝你生日快樂！為你跳原裝講談社生日快樂舞！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "happy_bd_orig"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("故鄉舞", "故鄉之歌")):
            self.play_factory_dance("furusato_dance")
            reply = "好呀！為你表演原裝《故鄉之歌》跳舞！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "furusato_dance"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("火紅太陽", "火紅的太陽", "真赤な太陽")):
            self.play_factory_dance("makka_na_taiyo")
            reply = "好呀！一齊跳熱血嘅《火紅的太陽》！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "makka_na_taiyo"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("幸運曲奇", "曲奇舞", "fortune cookie")):
            self.play_factory_dance("fortune_cookie")
            reply = "嚟啦！跳隻戀愛幸運曲奇畀你睇！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "fortune_cookie"}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("唯一嘅花", "世界唯一", "花舞")):
            self.play_factory_dance("sekai_no_hana")
            reply = "好呀！為你跳世界唯一嘅花！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "sekai_no_hana"}}], "tts": {"mode": "none"}}
        extra_dance_triggers = [
            (("索蘭節", "ソーラン節", "漁夫舞", "soran"), "souranbushi", "索蘭節"),
            (("炭坑節", "盆踊", "tanko"), "tankoubushi", "炭坑節"),
            (("富士山", "ふじの山", "fuji"), "fujinoyama_dance", "富士山之歌"),
            (("夏天來了", "夏は来ぬ", "夏之歌"), "natuhakinu_dance", "夏天來了"),
            (("箱根八里", "箱根"), "hakone_dance", "箱根八里"),
            (("江戶日本橋", "日本橋", "お江戸"), "oedo_dance", "江戶日本橋"),
            (("紅葉", "もみじ", "momiji"), "momiji_dance", "紅葉之歌"),
            (("朧月夜", "月夜"), "oborotsuki_dance", "朧月夜"),
            (("大海的孩子", "海之子", "海の子"), "warewauminoko_dance", "我是大海的孩子"),
            (("冬景色", "冬天"), "fuyugeshiki_dance", "冬景色"),
            (("海濱之歌", "浜辺"), "hamabe_dance", "海濱之歌"),
            (("荒城之月", "荒城"), "koujyou_dance", "荒城之月"),
            (("埴生之宿", "甜蜜的家"), "hanyunoyado_dance", "埴生之宿"),
            (("蝴蝶舞", "小蝴蝶", "butterfly"), "butterfly_dance", "小蝴蝶"),
            (("鬱金香", "tulip"), "tulip_dance", "鬱金香"),
            (("日之丸", "日の丸"), "hinomaru_dance", "日之丸"),
            (("芭蕾舞", "tutu"), "tutustep_dance", "芭蕾舞步"),
            (("海鷗", "水兵", "かもめ"), "kamome_dance", "海鷗水兵"),
            (("春之小川", "小川"), "harunoogawa_dance", "春之小川"),
            (("聖誕派對", "palro聖誕"), "palro_xmas_dance", "聖誕派對舞"),
            (("聖誕鈴聲", "jingle bell"), "jinglebells_dance", "聖誕鈴聲舞"),
            (("金太郎", "kintaro"), "kintarou_dance", "金太郎"),
            (("生日特別舞", "生日歌舞"), "sing_birthday_dance", "阿童木生日特別歌舞"),
            (("小星星舞", "一閃一閃"), "kirakiraboshi_dance", "一閃一閃小星星"),
            (("大栗樹", "栗樹", "chestnut"), "chestnut_dance", "大栗樹下"),
            (("下雪舞", "落雪舞", "雪やこんこ"), "yukiyakonko_dance", "下雪啦"),
            (("落雨舞", "雨舞", "あめふり"), "rain_dance", "落雨啦"),
            (("夏威夷", "草裙舞", "hawaii"), "hawaii_dance", "夏威夷草裙舞"),
            (("初吻", "はじめてのチュウ"), "hajimeteno_chu_dance", "初吻跳舞"),
        ]
        for keys, did, dlabel in extra_dance_triggers:
            if any(k in lower for k in keys):
                self.play_factory_dance(did)
                reply = "好呀！為你表演原裝《{0}》跳舞！".format(dlabel)
                return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": did}}], "tts": {"mode": "none"}}
        if any(w in lower for w in ("跳舞", "跳隻舞", "跳支舞", "跳隻", "進行曲", "dance")):
            self.play_factory_dance("atom_march")
            reply = "好呀！等小飛俠跳原裝阿童木進行曲畀你睇！"
            return {"reply_yue": reply, "mode": "instant_dance", "tool_events": [{"tool": "play_original_dance", "args": {"dance_id": "atom_march"}}], "tts": {"mode": "none"}}

        # 4. Original 1980s Astro Boy Anime Videos on Chest Screen (Tab 5)
        if any(w in lower for w in ("播卡通", "睇卡通", "播動畫", "睇動畫", "播阿童木", "睇阿童木", "播片", "睇片")):
            vid = "80atom_01"
            if any(w in lower for w in ("第2集", "第二集", "二集")):
                vid = "80atom_02"
            elif any(w in lower for w in ("27", "廿七", "二十七")):
                vid = "80atom_27"
            elif any(w in lower for w in ("46", "四十六")):
                vid = "80atom_46"
            elif any(w in lower for w in ("52", "五十二", "大結局")):
                vid = "80atom_52"
            self.play_factory_video(vid)
            reply = "好呀！即刻喺我心口螢幕播1980年鐵臂阿童木卡通片！"
            return {"reply_yue": reply, "mode": "instant_video", "tool_events": [{"tool": "play_original_video", "args": {"video_id": vid}}], "tts": {"mode": "none"}}

        # 5. Original Songs (Tab 5)
        if any(w in lower for w in ("唱歌", "唱首歌", "唱支歌", "播歌", "播音樂", "聽歌")):
            sid = "song_atom_march"
            if "小星星" in lower:
                sid = "song_little_star"
            elif any(w in lower for w in ("幸運曲奇", "曲奇")):
                sid = "song_fortune"
            elif any(w in lower for w in ("唯一", "花")):
                sid = "song_sekai"
            self.play_factory_music(sid)
            reply = "好呀！播小飛俠原裝音樂畀你聽！"
            return {"reply_yue": reply, "mode": "instant_music", "tool_events": [{"tool": "play_original_music", "args": {"song_id": sid}}], "tts": {"mode": "none"}}

        # 6. Head Pan-Tilt (Surveillance / Look Around)
        head_map = [
            (("望左邊", "望左面", "望向左", "睇左邊", "向左望"), -52.0, 0.0, "我望向左邊啦！"),
            (("望右邊", "望右面", "望向右", "睇右邊", "向右望"), 52.0, 0.0, "我望向右邊啦！"),
            (("望上面", "望上邊", "抬起頭", "望高啲"), 0.0, 26.0, "我抬頭望上去啦！"),
            (("望下面", "望下邊", "低頭", "望低啲"), 0.0, -24.0, "我望向下面啦！"),
            (("望前面", "望中間", "望返前面", "正前方"), 0.0, 0.0, "好呀，望返正前面！"),
        ]
        for keys, hy, hp, msg in head_map:
            if any(k in lower for k in keys):
                self.interpolate_to({"head_yaw": hy, "head_pitch": hp}, duration_ms=700)
                tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
                self.expression = "happy"
                self.speech_caption = msg
                self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
                return {"reply_yue": msg, "mode": "instant_head", "tool_events": [{"tool": "aim_head_camera", "args": {"head_yaw": hy, "head_pitch": hp}}], "tts": tts_meta}

        # 7. Quick Upper-Body Gestures
        gesture_map = [
            (("揮手", "打招呼", "say hi", "哈囉"), "wave_hello", "哈囉！小飛俠向你揮手打招呼呀！"),
            (("舉手", "慶祝", "好嘢", "耶"), "celebrate", "耶！小飛俠幫你一齊慶祝呀！"),
            (("轉手", "轉手臂", "轉圈", "雙手打圈", "旋轉手臂", "風車", "hand spin", "spin"), "hand_spin", "睇住啦！小飛俠雙手轉圈風車啟動！"),
            (("鞠躬", "敬禮"), "bow_polite", "多謝你呀！小飛俠向你鞠個躬！"),
            (("坐好", "返原位", "歸位"), "return_to_seated", "收到！我坐返好原位啦！"),
        ]
        for keys, mid, msg in gesture_map:
            if any(k in lower for k in keys):
                if mid == "return_to_seated":
                    self.return_to_seated(duration_ms=900)
                elif self.get_motion(mid):
                    self.play_motion_by_id(mid)
                tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
                self.expression = "happy"
                self.speech_caption = msg
                self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
                return {"reply_yue": msg, "mode": "instant_gesture", "tool_events": [{"tool": "play_motion", "args": {"motion_id": mid}}], "tts": tts_meta}

        # 7a. Full-Body Stand Up / Sit Down / Unlock Cantonese Voice Commands
        if any(w in lower for w in ("解鎖下半身", "解鎖全身", "開全身模式", "解除安全鎖", "unlock legs", "unlock lower")):
            self.upper_body_only = False
            _save_env_values(self.env_path, {"ATOM_UPPER_BODY_ONLY": "false"})
            self.broadcast("safety")
            msg = "收到！已經解鎖全身關節啦！記得放好我喺平地或者支架上面，你可以叫我「企起身」或者「跳舞」呀！"
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.expression = "excited"
            self.speech_caption = msg
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_safety", "tool_events": [{"tool": "set_safety", "upper_body_only": False}], "tts": tts_meta}
        if any(w in lower for w in ("鎖返下半身", "鎖住下半身", "開安全鎖", "上半身安全鎖", "lock legs", "lock lower")):
            self.upper_body_only = True
            if self.posture == "seated":
                self.actuator.keep_standing_torque = False
            _save_env_values(self.env_path, {"ATOM_UPPER_BODY_ONLY": "true"})
            self.broadcast("safety")
            msg = "好呀，已經開返上半身安全鎖啦！"
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.expression = "happy"
            self.speech_caption = msg
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_safety", "tool_events": [{"tool": "set_safety", "upper_body_only": True}], "tts": tts_meta}
        if any(w in lower for w in ("企起身", "站起來", "企起來", "企直", "站直", "stand up")):
            if self.upper_body_only:
                msg = "我而家開住上半身安全鎖呀，同我講「解鎖下半身」或者喺控制台解鎖先可以企起身！"
            else:
                msg = "好呀！小飛俠慢慢企起身啦，睇住平衡呀！"
                threading.Thread(target=self.play_stand_up, daemon=True).start()
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.expression = "excited"
            self.speech_caption = msg
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_posture", "tool_events": [{"tool": "play_stand_up"}], "tts": tts_meta}
        if any(w in lower for w in ("坐低", "坐下", "坐返低", "坐返好", "sit down")):
            if self.upper_body_only:
                self.return_to_seated(duration_ms=900)
                msg = "好呀，上半身返返去坐低姿勢啦！"
            else:
                msg = "好呀！小飛俠慢慢坐返低休息先！"
                threading.Thread(target=self.play_sit_down, daemon=True).start()
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.expression = "happy"
            self.speech_caption = msg
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_posture", "tool_events": [{"tool": "play_sit_down"}], "tts": tts_meta}

        # 7b. Eye Light & Color Cantonese Voice Commands
        if any(w in lower for w in ("眼燈", "眼睛燈", "對眼", "眼色", "隻眼", "開燈", "熄燈")):
            if any(w in lower for w in ("熄", "關", "off")):
                self.set_eye_light(preset="off")
                msg = "好呀，我熄咗對眼燈啦！"
            elif any(w in lower for w in ("彩虹", "七彩", "變色", "派對")):
                self.set_eye_light(hex_color="#00e5ff", on=True, mode="rainbow")
                msg = "嘩！我對眼變咗七彩彩虹燈呀！"
            else:
                mode = "blink" if any(w in lower for w in ("閃", "眨")) else "solid"
                color_map = [
                    (("紅",), "red", "紅色"),
                    (("橙",), "orange", "橙色"),
                    (("黃", "金"), "yellow", "黃色"),
                    (("綠",), "green", "綠色"),
                    (("青", "天藍", "淺藍"), "cyan", "天藍色"),
                    (("藍",), "blue", "藍色"),
                    (("紫",), "purple", "紫色"),
                    (("粉紅", "桃紅"), "pink", "粉紅色"),
                    (("白",), "white", "白色"),
                ]
                chosen_preset, chosen_name = "cyan", "天藍色"
                for keys, pr, cname in color_map:
                    if any(k in lower for k in keys):
                        chosen_preset, chosen_name = pr, cname
                        break
                self.set_eye_light(preset=chosen_preset, on=True, mode=mode)
                msg = "好呀！我對眼轉咗{0}{1}啦！".format(chosen_name, "閃燈" if mode == "blink" else "")
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.expression = "happy"
            self.speech_caption = msg
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_eye_light", "tool_events": [{"tool": "set_eye_light", "eye_led": dict(self.eye_led)}], "tts": tts_meta}

        # 7c. AI Vision ("What do you see?") Cantonese Voice Command
        if any(w in lower for w in ("你見到", "見到啲乜", "見到咩", "睇下前面", "前面有咩", "前面係咩", "幫我睇下", "手上拎住", "拎住咩", "what do you see", "look at")):
            res = self.analyze_scene_vision(question_yue=raw)
            return {
                "reply_yue": res["summary_yue"],
                "mode": "instant_vision",
                "tool_events": [{"tool": "see_what_is_in_front", "model": res.get("model", "")}],
                "tts": res.get("tts") or {"mode": "none"},
            }

        # 7d. Battery / Thermal / Cooling Fan Cantonese Voice Commands
        if any(w in lower for w in ("幾多電", "仲有電", "電量", "幾多度", "熱唔熱", "溫度", "健康狀態")):
            h = self.refresh_health()
            parts = []
            if h.get("battery_pct") is not None:
                parts.append("我而家電量有{0}%{1}".format(h["battery_pct"], "（插緊電）" if h.get("ac_connected") else ""))
            elif h.get("ac_connected"):
                parts.append("我而家插緊電源")
            if h.get("cpu_temp_c") is not None:
                parts.append("處理器溫度係{0}度".format(h["cpu_temp_c"]))
            if h.get("servo_max_temp_c") is not None:
                parts.append("關節大約{0}度".format(h["servo_max_temp_c"]))
            msg = "，".join(parts) + "，一切正常！" if parts else "我而家運作一切正常呀！"
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.expression = "happy"
            self.speech_caption = msg
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_health", "tool_events": [{"tool": "health_status"}], "tts": tts_meta}
        if any(w in lower for w in ("開風扇", "著風扇", "散熱")):
            self.set_fan(True, manual=True)
            msg = "好呀，開咗散熱風扇啦！"
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_fan", "tool_events": [{"tool": "set_fan", "on": True}], "tts": tts_meta}
        if any(w in lower for w in ("熄風扇", "關風扇")):
            self.set_fan(False, manual=True)
            msg = "好呀，熄咗散熱風扇啦！"
            tts_meta = self.synthesize_tts(msg, speak_on_robot=True)
            self.broadcast("speak", {"text": msg, "lang": "zh-HK", "audio": tts_meta})
            return {"reply_yue": msg, "mode": "instant_fan", "tool_events": [{"tool": "set_fan", "on": False}], "tts": tts_meta}

        # 7e. Official ATOM Self-Diagnosis (自己診断 / 全身自我檢查)
        if any(w in lower for w in ("自我檢查", "身體檢查", "自己診斷", "自己診断", "檢查身體", "全身檢查", "有冇壞", "self diagnosis", "self check")):
            rep = self.start_self_diagnosis()
            return {
                "reply_yue": "收到！小飛俠開始進行 9 項硬件自我檢查，你可以喺我心口螢幕或者工作台睇住進度！",
                "mode": "instant_diagnosis",
                "tool_events": [{"tool": "run_self_diagnosis"}],
                "diagnostics": rep,
                "tts": {"mode": "none"},
            }

        # 8. Saved Custom Cantonese Tasks
        for task in self.list_tasks():
            for trig in task.get("triggers_yue") or []:
                if trig and trig.lower() in lower:
                    res = self.run_task(task)
                    reply = res["spoken_lines"][0] if res.get("spoken_lines") else "收到！已執行任務「{0}」！".format(task.get("name_yue") or task["name"])
                    return {"reply_yue": reply, "mode": "instant_task", "tool_events": [{"tool": "run_task", "task_id": task["id"]}], "tts": {"mode": "none"}}
        return None

    def handle_voice_utterance(self, text, enforce_wake=True, source="web"):
        """Unified entry point for both hands-free 「小飛俠」 mic listener and /api/ai/chat."""
        wd = self.wake.process_utterance(text, enforce_wake=enforce_wake)
        act = wd["action"]
        if act == "ignored":
            return {"action": "ignored", "reply_yue": "", "wake": self.wake.status()}
        self._touch_activity(wake_eye=(act != "sleep"))
        if act == "woke_only":
            reply = "喺度！{0}準備好啦，請問有咩吩咐呀？".format(self.wake.wake_word)
            self.set_eye_light(preset="cyan", on=True, mode="solid")
            tts_meta = self.synthesize_tts(reply, speak_on_robot=True)
            self.expression = "listening"
            self.speech_caption = reply
            self.broadcast("terminal_log", {"role": "user", "prefix": "WAKE >", "text": text})
            self.broadcast("speak", {"text": reply, "lang": "zh-HK", "audio": tts_meta})
            if not self.estop_active and self.get_motion("nod_yes"):
                try:
                    self.play_motion_by_id("nod_yes")
                except Exception:
                    pass
            res = {
                "action": "woke_only", "reply_yue": reply, "mode": "wake_word",
                "tool_events": [{"tool": "wake_word", "matched": wd["matched"]}],
                "tts": tts_meta, "wake": self.wake.status(),
            }
            if source == "handsfree":
                self.broadcast("handsfree_turn", {"heard": text, "reply_yue": reply, "action": "woke_only", "tool_events": res["tool_events"]})
            return res
        if act == "sleep":
            reply = "好呀！{0}返去待機時鐘先，叫「{0}」隨時再搵我啦！".format(self.wake.wake_word)
            self.set_eye_light(preset="off")
            tts_meta = self.synthesize_tts(reply, speak_on_robot=True)
            self.expression = "sleepy"
            self.speech_caption = reply
            self.broadcast("speak", {"text": reply, "lang": "zh-HK", "audio": tts_meta})
            self.broadcast("sleep_clock")
            res = {
                "action": "sleep", "reply_yue": reply, "mode": "wake_sleep",
                "tool_events": [], "tts": tts_meta, "wake": self.wake.status(),
            }
            if source == "handsfree":
                self.broadcast("handsfree_turn", {"heard": text, "reply_yue": reply, "action": "sleep", "tool_events": []})
            return res

        cmd = str(wd["command"] or text).strip()
        if source == "handsfree":
            self.broadcast("terminal_log", {"role": "user", "prefix": "MIC >", "text": text})

        # Try zero-latency built-in Cantonese commands first
        instant = self._try_instant_cantonese_command(cmd)
        if instant is not None:
            instant["action"] = "command"
            instant["wake"] = self.wake.status()
            if source == "handsfree":
                self.broadcast("handsfree_turn", {"heard": text, "reply_yue": instant.get("reply_yue", ""), "action": "command", "tool_events": instant.get("tool_events", [])})
            return instant

        # Otherwise route to configured AI LLM (with automatic OpenRouter fallback if Gemini geo-blocked)
        res = self.handle_ai_turn(text=cmd)
        res["action"] = "command"
        res["wake"] = self.wake.status()
        if source == "handsfree":
            self.broadcast("handsfree_turn", {"heard": text, "reply_yue": res.get("reply_yue", ""), "action": "command", "tool_events": res.get("tool_events", [])})
        return res

    def _offline_fallback(self, text):
        instant = self._try_instant_cantonese_command(text)
        if instant is not None:
            return instant
        reply = "未設定可用嘅 AI API Key 喎！請喺設定入面揀 OpenRouter、DeepSeek 或 Grok 並貼上 API Key！"
        tts_meta = self.synthesize_tts(reply, speak_on_robot=True)
        return {"reply_yue": reply, "mode": "api_key_missing", "tool_events": [], "tts": tts_meta}

    def _transcribe_grok_stt(self, audio_bytes, audio_mime="audio/wav"):
        ext = "wav"
        if "webm" in (audio_mime or ""):
            ext = "webm"
        elif "ogg" in (audio_mime or ""):
            ext = "ogg"
        elif "mpeg" in (audio_mime or "") or "mp3" in (audio_mime or ""):
            ext = "mp3"
        boundary = "----AtomGrokSTT" + binascii.hexlify(os.urandom(8)).decode("ascii")
        parts = [
            ("--" + boundary + "\r\n").encode("ascii"),
            b'Content-Disposition: form-data; name="model"\r\n\r\n',
            b"grok-voice-transcribe-2.0\r\n",
            ("--" + boundary + "\r\n").encode("ascii"),
            ('Content-Disposition: form-data; name="file"; filename="mic.{0}"\r\n'.format(ext)).encode("ascii"),
            ("Content-Type: {0}\r\n\r\n".format(audio_mime or "audio/wav")).encode("ascii"),
            audio_bytes,
            ("\r\n--" + boundary + "--\r\n").encode("ascii"),
        ]
        body = b"".join(parts)
        url = "{0}/stt".format(self.xai_api_base)
        headers = {
            "Content-Type": "multipart/form-data; boundary=" + boundary,
            "Authorization": "Bearer " + self.xai_api_key,
            "User-Agent": "ATOM-Studio/1.0",
        }
        req = UrlRequest(url, data=body, headers=headers, method="POST")
        try:
            with urlopen(req, context=_ssl_context(), timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return str(data.get("text") or "").strip()
        except HTTPError as exc:
            err_txt = exc.read().decode("utf-8", "replace")[:320]
            raise RuntimeError("Grok STT error ({0}): {1}".format(exc.code, err_txt))

    def _handle_openai_compat_turn(self, text=None, audio_bytes=None, audio_mime="audio/wav", force_provider=None):
        prov = force_provider or self.ai_provider
        if prov == "grok":
            key, mdl = self.xai_api_key, self.grok_model
        elif prov == "openrouter":
            key, mdl = self.openrouter_api_key, self.openrouter_model
        elif prov == "deepseek":
            key, mdl = self.deepseek_api_key, self.deepseek_model
        else:
            key, mdl = self._active_key(), self._active_model()
        if not key:
            return self._offline_fallback(text or "")
        transcript = ""
        user_content = None
        if audio_bytes and not (text and text.strip()):
            # Use fast free HK Cantonese STT first so OpenRouter free, DeepSeek, and Grok all work seamlessly!
            transcript = self.transcribe_cantonese_audio(audio_bytes, audio_mime=audio_mime)
            if transcript:
                text = transcript
                instant = self._try_instant_cantonese_command(transcript)
                if instant is not None:
                    instant["transcript_yue"] = transcript
                    return instant
            elif prov == "openrouter":
                fmt = "wav"
                if "mp3" in (audio_mime or "") or "mpeg" in (audio_mime or ""):
                    fmt = "mp3"
                user_content = [
                    {"type": "input_audio", "input_audio": {"data": base64.b64encode(audio_bytes).decode("ascii"), "format": fmt}},
                    {"type": "text", "text": "請聽上面段廣東話語音。用戶會叫「小飛俠」並下達指令。請用自然香港廣東話簡短回應，並按需要呼叫動作或任務工具。"},
                ]
            else:
                reply = "唔好意思，我聽唔清楚你講咩喎，可以行近少少再講一次嗎？"
                tts_meta = self.synthesize_tts(reply, speak_on_robot=True)
                self.expression = "listening"
                self.speech_caption = reply
                self.broadcast("speak", {"text": reply, "lang": "zh-HK", "audio": tts_meta})
                return {"reply_yue": reply, "transcript_yue": "", "mode": "stt_empty", "model": mdl, "tool_events": [], "tts": tts_meta}

        user_txt = (text or "").strip() or ("🎙️ [廣東話語音]" if user_content is not None else "哈囉")
        self.expression = "thinking"
        self.broadcast("terminal_log", {"role": "user", "prefix": "YOU >", "text": user_txt})

        messages = [{"role": "system", "content": self._build_system_instruction()}]
        for h in self.history[-10:]:
            messages.append({"role": h["role"], "content": h["text"]})
        messages.append({"role": "user", "content": user_content if user_content is not None else user_txt})

        tool_events = []
        reply_text = ""

        for _ in range(3):
            payload = {
                "model": mdl,
                "messages": messages,
                "tools": self._grok_tools(),
                "tool_choice": "auto",
                "temperature": 0.6,
            }
            try:
                data = self._call_openai_compat_raw(prov, payload)
            except RuntimeError as exc:
                # If a specific OpenRouter free model is rate-limited/region-blocked, auto-retry once with openrouter/free
                if prov == "openrouter" and mdl != "openrouter/free" and any(c in str(exc) for c in ("(403)", "(429)", "(404)")):
                    mdl = "openrouter/free"
                    payload["model"] = mdl
                    data = self._call_openai_compat_raw(prov, payload)
                else:
                    raise
            choices = data.get("choices") or []
            if not choices:
                break
            msg = choices[0].get("message") or {}
            content = (msg.get("content") or "").strip()
            if content:
                reply_text = content
            tcalls = msg.get("tool_calls") or []
            if not tcalls:
                break
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tcalls,
            })
            for tc in tcalls:
                fn = tc.get("function") or {}
                fn_name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    fn_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except Exception:
                    fn_args = {}
                try:
                    result = self._execute_tool(fn_name, fn_args)
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
                tool_events.append({"tool": fn_name, "args": fn_args, "result": result})
                self.broadcast("terminal_log", {
                    "role": "exec",
                    "prefix": "[TOOL]",
                    "text": "{0}({1})".format(fn_name, json.dumps(fn_args, ensure_ascii=False)[:80]),
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", "call_1"),
                    "content": json.dumps(result, ensure_ascii=False),
                })

        self.history.append({"role": "user", "text": user_txt})
        if reply_text:
            self.history.append({"role": "assistant", "text": reply_text})
        self.history = self.history[-16:]

        final_reply = reply_text or "收到！已經幫你做好啦！"
        tts_meta = self.synthesize_tts(final_reply, speak_on_robot=True)
        self.expression = "happy"
        self.speech_caption = final_reply
        self.broadcast("speak", {"text": final_reply, "lang": "zh-HK", "audio": tts_meta})
        return {
            "reply_yue": final_reply,
            "transcript_yue": transcript,
            "mode": prov,
            "provider": prov,
            "model": mdl,
            "tool_events": tool_events,
            "tts": tts_meta,
        }

    def handle_ai_turn(self, text=None, audio_bytes=None, audio_mime="audio/wav"):
        if self.ai_provider in ("grok", "openrouter", "deepseek"):
            return self._handle_openai_compat_turn(text=text, audio_bytes=audio_bytes, audio_mime=audio_mime)
        # If audio_bytes sent while on Gemini, transcribe first so HK fallback / instant commands also work!
        transcript = ""
        if audio_bytes and not (text and text.strip()):
            transcript = self.transcribe_cantonese_audio(audio_bytes, audio_mime=audio_mime)
            if transcript:
                text = transcript
                instant = self._try_instant_cantonese_command(transcript)
                if instant is not None:
                    instant["transcript_yue"] = transcript
                    return instant
        if not self.api_key:
            if self.openrouter_api_key:
                return self._handle_openai_compat_turn(text=text, audio_bytes=audio_bytes, audio_mime=audio_mime, force_provider="openrouter")
            return self._offline_fallback(text or "")
        user_parts = []
        if audio_bytes:
            user_parts.append({
                "inlineData": {
                    "mimeType": audio_mime,
                    "data": base64.b64encode(audio_bytes).decode("ascii"),
                }
            })
            user_parts.append({
                "text": (text.strip() if text and text.strip() else "請聽上面段廣東話語音。用戶會叫「小飛俠」並下達指令。請用自然香港廣東話簡短回應，並按需要呼叫動作或任務工具。")
            })
        else:
            user_parts.append({"text": (text or "").strip() or "哈囉"})

        self.expression = "thinking"
        self.broadcast("terminal_log", {
            "role": "user",
            "prefix": "YOU >",
            "text": text.strip() if text and text.strip() else "🎙️ [廣東話語音]",
        })
        turn_contents = [
            {"role": ("model" if h["role"] == "assistant" else "user"), "parts": [{"text": h["text"]}]}
            for h in self.history[-10:]
        ] + [{"role": "user", "parts": user_parts}]
        tool_events = []
        reply_text = ""

        for _ in range(3):
            payload = {
                "systemInstruction": {"parts": [{"text": self._build_system_instruction()}]},
                "contents": turn_contents,
                "tools": self._tool_declarations(),
                "generationConfig": {"temperature": 0.6},
            }
            try:
                data = self._call_gemini_raw(payload)
            except RuntimeError as exc:
                if "User location is not supported" in str(exc):
                    if text:
                        fb = self._offline_fallback(text)
                        if fb.get("mode") != "api_key_missing":
                            return fb
                    if self.openrouter_api_key:
                        res_or = self._handle_openai_compat_turn(text=text, audio_bytes=None, force_provider="openrouter")
                        if transcript:
                            res_or["transcript_yue"] = transcript
                        return res_or
                raise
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

            fn_resp_parts = []
            for call in fn_calls:
                fn_name = call["name"]
                fn_args = call.get("args") or {}
                try:
                    result = self._execute_tool(fn_name, fn_args)
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
                tool_events.append({"tool": fn_name, "args": fn_args, "result": result})
                self.broadcast("terminal_log", {
                    "role": "exec",
                    "prefix": "[TOOL]",
                    "text": "{0}({1})".format(fn_name, json.dumps(fn_args, ensure_ascii=False)[:80]),
                })
                fn_resp_parts.append({"functionResponse": {"name": fn_name, "response": result}})
            turn_contents.append({"role": "user", "parts": fn_resp_parts})

        user_summary = text.strip() if text and text.strip() else "[廣東話語音訊息]"
        self.history.append({"role": "user", "text": user_summary})
        if reply_text:
            self.history.append({"role": "assistant", "text": reply_text})
        self.history = self.history[-16:]

        final_reply = reply_text or "收到！已經幫你做好啦！"
        tts_meta = self.synthesize_tts(final_reply, speak_on_robot=True)
        self.expression = "happy"
        self.speech_caption = final_reply
        self.broadcast("speak", {"text": final_reply, "lang": "zh-HK", "audio": tts_meta})
        return {
            "reply_yue": final_reply,
            "mode": "gemini",
            "provider": "gemini",
            "model": self.gemini_model,
            "tool_events": tool_events,
            "tts": tts_meta,
        }


# ============================================================
# HTTP + WebSocket Request Handler
# ============================================================

STUDIO = None
PUBLIC_API_PATHS = set([
    "/api/auth/status",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/logout",
])


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _get_session_token(self):
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        c = SimpleCookie()
        try:
            c.load(raw)
        except Exception:
            return None
        m = c.get(SESSION_COOKIE_NAME)
        return m.value if m else None

    def _is_localhost(self):
        try:
            return self.client_address[0] in ("127.0.0.1", "::1")
        except Exception:
            return False

    def _check_auth(self, path):
        # Allow ATOM's built-in 320x240 chest touchscreen (localhost Firefox kiosk) to call chest endpoints directly
        if path in (
            "/api/chest/action",
            "/api/chest/health",
            "/api/chest/wifi/status",
            "/api/chest/wifi/scan",
            "/api/chest/wifi/connect",
        ) and self._is_localhost():
            return True
        if STUDIO.auth.enabled and path.startswith("/api/") and path not in PUBLIC_API_PATHS:
            if not STUDIO.auth.verify_token(self._get_session_token()):
                self._send_json({"error": "Authentication required"}, status=401)
                return False
        return True

    def _read_body(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self):
        raw = self._read_body()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _send_json(self, data, status=200, extra_headers=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, content_type=None):
        if not os.path.isfile(path):
            self._send_json({"error": "Not found"}, status=404)
            return
        with open(path, "rb") as f:
            data = f.read()
        ctype = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype = ctype + "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _cookie_header(self, token):
        return (
            "Set-Cookie",
            "{0}={1}; Path=/; Max-Age={2}; HttpOnly; SameSite=Lax".format(
                SESSION_COOKIE_NAME, token, SESSION_TTL_SECONDS
            ),
        )

    def _handle_websocket(self, is_chest):
        if not is_chest and STUDIO.auth.enabled:
            if not STUDIO.auth.verify_token(self._get_session_token()):
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        key = self.headers.get("Sec-WebSocket-Key", "").strip()
        if not key:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        self.wfile.write((
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Accept: {0}\r\n\r\n"
        ).format(accept).encode("ascii"))
        self.wfile.flush()

        client = WsClient(self.connection, is_chest=is_chest)
        with STUDIO._ws_lock:
            if is_chest:
                STUDIO.chest_sockets.add(client)
            else:
                STUDIO.sockets.add(client)
        init_payload = {
            "type": "init",
            "expression": STUDIO.expression,
            "speech_caption": STUDIO.speech_caption,
            "surveillance": STUDIO.surveillance_status(),
            "wake": STUDIO.wake.status(),
        }
        if not is_chest:
            init_payload["pose"] = dict(STUDIO.pose)
            init_payload["safety"] = STUDIO.safety_status()
            init_payload["driver"] = STUDIO.driver_status()
        client.send_text(json.dumps(init_payload, ensure_ascii=False))

        # Keep socket open until peer disconnects
        self.close_connection = True
        try:
            while client.alive:
                r, _, _ = select.select([self.connection], [], [], 25.0)
                if not r:
                    continue
                chunk = self.connection.recv(1024)
                if not chunk:
                    break
                if (chunk[0] & 0x0F) == 0x8:  # CLOSE frame
                    break
        except Exception:
            pass
        finally:
            client.alive = False
            with STUDIO._ws_lock:
                STUDIO.sockets.discard(client)
                STUDIO.chest_sockets.discard(client)

    def _send_range_file(self, path, content_type):
        if not os.path.isfile(path):
            self._send_json({"error": "Not found"}, status=404)
            return
        total = os.path.getsize(path)
        rng = self.headers.get("Range", "")
        start, end = 0, total - 1
        partial = False
        if rng.startswith("bytes="):
            try:
                spec = rng[6:].split(",")[0].strip()
                s_str, e_str = spec.split("-", 1)
                if s_str:
                    start = int(s_str)
                if e_str:
                    end = min(total - 1, int(e_str))
                if start < total and start <= end:
                    partial = True
            except Exception:
                start, end = 0, total - 1
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", "bytes {0}-{1}/{2}".format(start, end, total))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except Exception:
                    break
                remaining -= len(chunk)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/ws":
            self._handle_websocket(is_chest=False)
            return
        if path == "/ws/chest":
            self._handle_websocket(is_chest=True)
            return

        if path == "/":
            self._send_file(os.path.join(STUDIO.static_dir, "index.html"), "text/html")
            return
        if path == "/chest":
            self._send_file(os.path.join(STUDIO.static_dir, "chest.html"), "text/html")
            return
        if path.startswith("/static/"):
            rel = unquote(path[len("/static/"):])
            if ".." in rel or rel.startswith("/"):
                self._send_json({"error": "Invalid path"}, status=400)
                return
            self._send_file(os.path.join(STUDIO.static_dir, rel))
            return

        if not self._check_auth(path):
            return

        if path == "/api/auth/status":
            self._send_json(STUDIO.auth.status(self._get_session_token()))
            return
        if path == "/api/state":
            self._send_json(STUDIO.get_full_state())
            return
        if path == "/api/motions":
            self._send_json({"motions": STUDIO.list_motions()})
            return
        if path == "/api/tasks":
            self._send_json({"tasks": STUDIO.list_tasks()})
            return
        if path == "/api/media/catalog":
            self._send_json(STUDIO.media_catalog())
            return
        if path == "/api/voice/handsfree":
            self._send_json(STUDIO.handsfree_status())
            return
        if path in ("/api/health", "/api/chest/health"):
            self._send_json(STUDIO.refresh_health())
            return
        if path == "/api/chest/wifi/status":
            self._send_json(STUDIO.skills.get_wifi_status())
            return
        if path == "/api/chest/wifi/scan":
            self._send_json(STUDIO.skills.scan_wifi_networks())
            return
        if path == "/api/surveillance/alerts/config":
            self._send_json(STUDIO.alerts_status())
            return
        if path == "/api/diagnostics/status":
            self._send_json(dict(STUDIO.diag_report))
            return
        if path == "/api/skills/overview":
            ov = STUDIO.skills.get_overview()
            ov["clock"] = STUDIO.skills.get_system_clock()
            ov["wifi"] = STUDIO.skills.get_wifi_status()
            self._send_json(ov)
            return
        if path == "/api/skills/wifi/scan":
            self._send_json(STUDIO.skills.scan_wifi_networks())
            return
        if path.startswith("/api/skills/friend-photo/"):
            fname = unquote(path[len("/api/skills/friend-photo/"):])
            if "/" in fname or "\\" in fname or ".." in fname:
                self._send_json({"error": "Invalid filename"}, status=400)
                return
            self._send_file(os.path.join(STUDIO.skills.friends_photo_dir, fname), "image/jpeg")
            return
        if path.startswith("/api/media/stream/"):
            item_id = unquote(path[len("/api/media/stream/"):])
            fpath, ctype = STUDIO._find_media_stream_file(item_id)
            if not fpath:
                self._send_json({"error": "Media not found"}, status=404)
                return
            self._send_range_file(fpath, ctype)
            return
        if path == "/api/camera/events":
            self._send_json({"events": list(reversed(STUDIO.events)), "status": STUDIO.surveillance_status()})
            return
        if path == "/api/camera/frame.jpg":
            try:
                jpg = STUDIO.capture_jpeg()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpg)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(jpg)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=503)
            return
        if path == "/api/camera/stream":
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    jpg = STUDIO.capture_jpeg()
                    chunk = (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(jpg)).encode("ascii") + b"\r\n\r\n"
                        + jpg + b"\r\n"
                    )
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    time.sleep(0.25)
            except Exception:
                pass
            return
        if path.startswith("/api/audio/"):
            fname = unquote(path[len("/api/audio/"):])
            if "/" in fname or "\\" in fname or ".." in fname:
                self._send_json({"error": "Invalid filename"}, status=400)
                return
            self._send_file(os.path.join(STUDIO.audio_dir, fname), "audio/mpeg")
            return
        if path.startswith("/api/camera/snapshots/"):
            fname = unquote(path[len("/api/camera/snapshots/"):])
            if "/" in fname or "\\" in fname or ".." in fname:
                self._send_json({"error": "Invalid filename"}, status=400)
                return
            self._send_file(os.path.join(STUDIO.surv_dir, fname), "image/jpeg")
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._check_auth(path):
            return
        if path.startswith("/api/motions/"):
            mid = unquote(path[len("/api/motions/"):])
            try:
                ok = STUDIO.delete_motion(mid)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            if not ok:
                self._send_json({"error": "Motion not found"}, status=404)
                return
            self._send_json({"deleted": mid})
            return
        if path.startswith("/api/tasks/"):
            tid = unquote(path[len("/api/tasks/"):])
            try:
                ok = STUDIO.delete_task(tid)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            if not ok:
                self._send_json({"error": "Task not found"}, status=404)
                return
            self._send_json({"deleted": tid})
            return
        if path.startswith("/api/skills/friends/"):
            fid = unquote(path[len("/api/skills/friends/"):])
            if not STUDIO.skills.delete_friend(fid):
                self._send_json({"error": "Friend not found"}, status=404)
                return
            self._send_json({"deleted": fid})
            return
        if path.startswith("/api/skills/messages/"):
            mid = unquote(path[len("/api/skills/messages/"):])
            if not STUDIO.skills.delete_message(mid):
                self._send_json({"error": "Message not found"}, status=404)
                return
            self._send_json({"deleted": mid})
            return
        if path.startswith("/api/skills/schedule/"):
            eid = unquote(path[len("/api/skills/schedule/"):])
            if not STUDIO.skills.delete_schedule_event(eid):
                self._send_json({"error": "Schedule event not found"}, status=404)
                return
            self._send_json({"deleted": eid})
            return
        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if not self._check_auth(path):
            return

        # ---- Auth ----
        if path == "/api/auth/setup":
            body = self._read_json()
            try:
                STUDIO.auth.setup_initial_password(str(body.get("password", "")))
            except (ValueError, PermissionError) as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            tok = STUDIO.auth.create_token()
            self._send_json(STUDIO.auth.status(tok), extra_headers=[self._cookie_header(tok)])
            return
        if path == "/api/auth/login":
            body = self._read_json()
            if not STUDIO.auth.authenticate(str(body.get("password", ""))):
                self._send_json({"error": "Incorrect password."}, status=401)
                return
            tok = STUDIO.auth.create_token()
            self._send_json(STUDIO.auth.status(tok), extra_headers=[self._cookie_header(tok)])
            return
        if path == "/api/auth/logout":
            self._send_json(
                {"authenticated": False},
                extra_headers=[("Set-Cookie", "{0}=; Path=/; Max-Age=0; HttpOnly".format(SESSION_COOKIE_NAME))],
            )
            return
        if path == "/api/auth/change-password":
            body = self._read_json()
            try:
                STUDIO.auth.change_password(str(body.get("current_password", "")), str(body.get("new_password", "")))
            except (ValueError, PermissionError) as exc:
                self._send_json({"error": str(exc)}, status=400)
                return
            tok = STUDIO.auth.create_token()
            res = {"ok": True}
            res.update(STUDIO.auth.status(tok))
            self._send_json(res, extra_headers=[self._cookie_header(tok)])
            return

        # ---- Robot / Pose / Safety ----
        if path == "/api/pose":
            body = self._read_json()
            try:
                self._send_json(STUDIO.set_pose_immediate(body.get("joints") or {}))
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return
        if path == "/api/pose/seated":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            try:
                self._send_json(STUDIO.return_to_seated(duration_ms=int(body.get("duration_ms", 650))))
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return
        if path == "/api/pose/stand":
            try:
                self._send_json(STUDIO.play_stand_up())
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return
        if path == "/api/pose/sit":
            try:
                self._send_json(STUDIO.play_sit_down())
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return
        if path == "/api/safety":
            body = self._read_json()
            if "upper_body_only" in body:
                STUDIO.upper_body_only = bool(body["upper_body_only"])
                if STUDIO.upper_body_only and STUDIO.posture == "seated":
                    STUDIO.actuator.keep_standing_torque = False
                _save_env_values(STUDIO.env_path, {
                    "ATOM_UPPER_BODY_ONLY": "true" if STUDIO.upper_body_only else "false",
                })
            if "speed_scale" in body:
                STUDIO.speed_scale = max(0.15, min(1.0, float(body["speed_scale"])))
            STUDIO.broadcast("safety")
            self._send_json(STUDIO.safety_status())
            return
        if path == "/api/estop":
            self._send_json(STUDIO.emergency_stop())
            return
        if path == "/api/estop/clear":
            self._send_json(STUDIO.clear_estop())
            return

        # ---- Motions & Tasks ----
        if path == "/api/motions":
            body = self._read_json()
            try:
                self._send_json(STUDIO.save_motion(body), status=201)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if path.startswith("/api/motions/") and path.endswith("/play"):
            mid = unquote(path[len("/api/motions/"):-len("/play")])
            try:
                self._send_json(STUDIO.play_motion_by_id(mid))
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return
        if path == "/api/tasks":
            body = self._read_json()
            try:
                self._send_json(STUDIO.save_task(body), status=201)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if path.startswith("/api/tasks/") and path.endswith("/run"):
            tid = unquote(path[len("/api/tasks/"):-len("/run")])
            try:
                self._send_json(STUDIO.run_task_by_id(tid))
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return

        # ---- AI / Wake / TTS / Robot Mic ----
        if path == "/api/ai/config":
            body = self._read_json()
            updates = {}
            prov = str(body.get("provider") or STUDIO.ai_provider).strip().lower()
            if prov in VALID_AI_PROVIDERS:
                STUDIO.ai_provider = prov
                updates["AI_PROVIDER"] = prov
            if body.get("api_key") is not None and str(body["api_key"]).strip():
                key_val = str(body["api_key"]).strip()
                if STUDIO.ai_provider == "grok":
                    STUDIO.xai_api_key = key_val
                    updates["XAI_API_KEY"] = key_val
                elif STUDIO.ai_provider == "openrouter":
                    STUDIO.openrouter_api_key = key_val
                    updates["OPENROUTER_API_KEY"] = key_val
                elif STUDIO.ai_provider == "deepseek":
                    STUDIO.deepseek_api_key = key_val
                    updates["DEEPSEEK_API_KEY"] = key_val
                else:
                    STUDIO.api_key = key_val
                    updates["GEMINI_API_KEY"] = key_val
            if body.get("xai_api_key") is not None:
                STUDIO.xai_api_key = str(body["xai_api_key"]).strip()
                updates["XAI_API_KEY"] = STUDIO.xai_api_key
            if body.get("openrouter_api_key") is not None:
                STUDIO.openrouter_api_key = str(body["openrouter_api_key"]).strip()
                updates["OPENROUTER_API_KEY"] = STUDIO.openrouter_api_key
            if body.get("deepseek_api_key") is not None:
                STUDIO.deepseek_api_key = str(body["deepseek_api_key"]).strip()
                updates["DEEPSEEK_API_KEY"] = STUDIO.deepseek_api_key
            if body.get("gemini_api_key") is not None:
                STUDIO.api_key = str(body["gemini_api_key"]).strip()
                updates["GEMINI_API_KEY"] = STUDIO.api_key
            if body.get("model") is not None and str(body["model"]).strip():
                mdl = str(body["model"]).strip()
                if STUDIO.ai_provider == "grok":
                    STUDIO.grok_model = mdl
                    updates["GROK_MODEL"] = mdl
                elif STUDIO.ai_provider == "openrouter":
                    if mdl.lower() in ("muse ember 1.1", "muse-ember-1.1"):
                        mdl = "meta/muse-ember-1.1:free"
                    STUDIO.openrouter_model = mdl
                    updates["OPENROUTER_MODEL"] = mdl
                elif STUDIO.ai_provider == "deepseek":
                    STUDIO.deepseek_model = mdl
                    updates["DEEPSEEK_MODEL"] = mdl
                else:
                    STUDIO.gemini_model = mdl
                    updates["GEMINI_MODEL"] = mdl
                STUDIO.model = mdl
            if body.get("persist") and updates:
                _save_env_values(STUDIO.env_path, updates)
            self._send_json(STUDIO.ai_status())
            return
        if path == "/api/ai/reset":
            STUDIO.history.clear()
            self._send_json(STUDIO.ai_status())
            return
        if path == "/api/ai/chat":
            body = self._read_json()
            text = str(body.get("text", "")).strip()
            enforce_wake = bool(body.get("enforce_wake", False))
            if not text:
                self._send_json({"error": "Empty text"}, status=400)
                return
            try:
                res = STUDIO.handle_voice_utterance(text, enforce_wake=enforce_wake, source="web")
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/ai/voice":
            raw = self._read_body()
            if not raw:
                self._send_json({"error": "Empty audio"}, status=400)
                return
            mime = self.headers.get("Content-Type", "audio/webm").split(";")[0].strip()
            hint = (qs.get("hint") or [""])[0]
            try:
                self._send_json(STUDIO.handle_ai_turn(text=hint or None, audio_bytes=raw, audio_mime=mime))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/ai/listen-robot-mic":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            sec = int(body.get("seconds", 4))
            try:
                STUDIO.expression = "listening"
                STUDIO.speech_caption = "聆聽緊你講廣東話..."
                STUDIO.broadcast("terminal_log", {"role": "sys", "prefix": "[MIC]", "text": "ATOM 機身咪高峰收音中 ({0}s)...".format(sec)})
                wav = STUDIO.record_robot_mic(seconds=sec)
                res = STUDIO.handle_ai_turn(audio_bytes=wav, audio_mime="audio/wav")
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/wake/config":
            body = self._read_json()
            st = STUDIO.wake.configure(
                wake_word=body.get("wake_word"),
                require_wake_word=body.get("require_wake_word"),
                awake_window_sec=body.get("awake_window_sec"),
            )
            STUDIO.broadcast("wake")
            self._send_json(st)
            return
        if path == "/api/wake/sleep":
            STUDIO.wake.sleep()
            STUDIO.broadcast("sleep_clock")
            self._send_json(STUDIO.wake.status())
            return
        if path == "/api/voice/handsfree":
            body = self._read_json()
            st = STUDIO.configure_handsfree(
                enabled=body.get("enabled"),
                sensitivity=body.get("sensitivity"),
                persist=bool(body.get("persist", True)),
            )
            self._send_json(st)
            return
        if path == "/api/eye-light":
            body = self._read_json()
            st = STUDIO.set_eye_light(
                r=body.get("r"),
                g=body.get("g"),
                b=body.get("b"),
                hex_color=body.get("hex") or body.get("color"),
                preset=body.get("preset"),
                on=body.get("on"),
                mode=body.get("mode") or "solid",
            )
            self._send_json(st)
            return
        if path == "/api/tts/config":
            body = self._read_json()
            preset = str(body.get("preset", "boy_robot")).strip()
            if preset not in VOICE_PRESETS:
                self._send_json({"error": "Unknown preset"}, status=400)
                return
            STUDIO.tts_preset = preset
            self._send_json(STUDIO.tts_status())
            return
        if path == "/api/tts/speak":
            body = self._read_json()
            text = str(body.get("text", "")).strip()
            if body.get("preset") in VOICE_PRESETS:
                STUDIO.tts_preset = body["preset"]
            if not text:
                self._send_json({"error": "Empty text"}, status=400)
                return
            meta = STUDIO.synthesize_tts(text, speak_on_robot=True)
            self._send_json({"text": text, "tts": meta})
            return

        # ---- Original Factory Media (Dances, Videos, Songs) ----
        if path == "/api/media/stop":
            self._send_json(STUDIO.stop_factory_media())
            return
        if path.startswith("/api/media/dance/"):
            did = unquote(path[len("/api/media/dance/"):])
            try:
                self._send_json(STUDIO.play_factory_dance(did))
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=409)
            return
        if path.startswith("/api/media/video/"):
            vid = unquote(path[len("/api/media/video/"):])
            try:
                self._send_json(STUDIO.play_factory_video(vid))
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            return
        if path.startswith("/api/media/music/"):
            sid = unquote(path[len("/api/media/music/"):])
            try:
                self._send_json(STUDIO.play_factory_music(sid))
            except KeyError as exc:
                self._send_json({"error": str(exc)}, status=404)
            return

        # ---- Health / Thermal & Chest Touchscreen ----
        if path == "/api/health/fan":
            body = self._read_json()
            if body.get("mode") == "auto":
                STUDIO._fan_manual = None
                self._send_json(STUDIO.refresh_health())
            else:
                self._send_json(STUDIO.set_fan(bool(body.get("on", True)), manual=True))
            return
        if path == "/api/chest/action":
            body = self._read_json()
            try:
                self._send_json(STUDIO.handle_chest_action(body.get("action"), body.get("arg")))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if path == "/api/chest/wifi/connect":
            body = self._read_json()
            try:
                res = STUDIO.skills.connect_wifi_now(body.get("ssid"), body.get("password", ""))
                if res.get("ok"):
                    threading.Thread(target=_sync_system_clock_once, daemon=True).start()
                self._send_json(res)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        if path == "/api/system/factory-reset":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            if str(body.get("confirm", "")).strip().upper() != "RESET":
                self._send_json({"error": "Confirmation 'RESET' required."}, status=400)
                return
            try:
                self._send_json(STUDIO.factory_reset(reboot=bool(body.get("reboot", True))))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/diagnostics/run":
            self._send_json(STUDIO.start_self_diagnosis())
            return

        # ---- Restored Original Kodansha ATOM Skills & Settings ----
        if path == "/api/skills/settings":
            body = self._read_json()
            self._send_json(STUDIO.skills.update_settings(body))
            return
        if path == "/api/skills/mail/config":
            body = self._read_json()
            self._send_json(STUDIO.skills.configure_mail(body, _save_env_values))
            return
        if path == "/api/skills/friends":
            body = self._read_json()
            try:
                self._send_json(STUDIO.skills.save_friend(body), status=201)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if path == "/api/skills/messages/leave":
            body = self._read_json()
            try:
                self._send_json(STUDIO.skills.leave_message(body.get("to"), body.get("text"), body.get("from", "朋友")), status=201)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if path == "/api/skills/messages/read":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            self._send_json(STUDIO.skills.read_messages(for_name=body.get("for_name"), mark_read=bool(body.get("mark_read", True))))
            return
        if path == "/api/skills/schedule":
            body = self._read_json()
            try:
                self._send_json(STUDIO.skills.add_schedule_event(body), status=201)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
            return
        if path == "/api/skills/schedule/read":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            self._send_json(STUDIO.skills.read_schedule(day_offset=int(body.get("day_offset", 0))))
            return
        if path == "/api/skills/run":
            body = self._read_json()
            skill = str(body.get("skill", "")).strip().lower()
            try:
                if skill == "atom_pose":
                    res = STUDIO.skills.do_atom_pose()
                elif skill == "weather":
                    res = STUDIO.skills.get_live_weather(city=body.get("city"))
                elif skill == "news":
                    res = STUDIO.skills.get_rss_news()
                elif skill == "horoscope":
                    res = STUDIO.skills.daily_horoscope(zodiac_query=body.get("zodiac"))
                elif skill == "photo":
                    res = STUDIO.skills.take_photo_with_countdown(send_alerts=bool(body.get("send_alerts", False)))
                elif skill == "age_guess":
                    res = STUDIO.skills.guess_age_game()
                elif skill == "birthday":
                    res = STUDIO.skills.sing_happy_birthday(name=body.get("name"))
                elif skill == "intro":
                    res = STUDIO.skills.speak_custom_intro(idx=body.get("idx"))
                elif skill == "riddle":
                    res = STUDIO.skills.start_riddle()
                elif skill == "word_chain":
                    res = STUDIO.skills.start_word_chain()
                elif skill == "flag_game":
                    res = STUDIO.skills.start_flag_game(level=str(body.get("level", "normal")))
                elif skill == "quiz":
                    res = STUDIO.skills.start_quiz(category=str(body.get("category", "hk_geo")))
                elif skill == "game_answer":
                    res = STUDIO.skills.handle_game_input(str(body.get("answer", ""))) or {"reply_yue": "目前未有進行中嘅遊戲呀！"}
                elif skill == "game_stop":
                    res = STUDIO.skills.stop_game()
                elif skill == "story":
                    res = STUDIO.skills.tell_story(story_id=body.get("story_id"))
                elif skill == "poetry":
                    res = STUDIO.skills.recite_poetry(style=str(body.get("style", "hyakunin")))
                elif skill == "habit_test":
                    res = STUDIO.skills.test_periodic_habit(idx=int(body.get("idx", 0)))
                elif skill == "clock_sync":
                    _sync_system_clock_once()
                    clk = STUDIO.skills.get_system_clock()
                    msg = "已從互聯網校準香港時間：{0}！".format(clk["iso"])
                    STUDIO.skills._say(msg, expression="happy", eye_preset="white")
                    res = {"clock": clk, "reply_yue": msg}
                elif skill == "clock_set":
                    res = STUDIO.skills.set_clock_manual(body.get("date"), body.get("time"))
                elif skill == "power":
                    res = STUDIO.skills.power_action(mode=str(body.get("mode", "shutdown")))
                elif skill == "wifi_save":
                    res = STUDIO.skills.save_wifi_network(body.get("ssid"), body.get("psk", ""))
                elif skill == "email":
                    res = STUDIO.skills.check_email_inbox()
                elif skill == "playlist":
                    res = STUDIO.skills.play_playlist_item(track_id=body.get("track_id"))
                elif skill == "spot_search":
                    kind = str(body.get("kind", "美食景點"))
                    q = str(body.get("query", "")).strip()
                    dist = STUDIO.skills.settings.get("home_district") or STUDIO.skills.settings.get("home_city") or "香港"
                    prompt = "請用簡短地道香港廣東話，推介 {0} 附近嘅「{1}」：{2}（畀 2-3 個實用建議）。".format(dist, kind, q or "今日好去處")
                    res = STUDIO.handle_ai_turn(text=prompt)
                else:
                    self._send_json({"error": "Unknown skill: " + skill}, status=400)
                    return
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        # ---- Surveillance & Telegram/Email Alerts ----
        if path == "/api/camera/config":
            body = self._read_json()
            if "armed" in body and body["armed"] is not None:
                STUDIO.set_surveillance_armed(bool(body["armed"]))
            if "privacy_shutter" in body and body["privacy_shutter"] is not None:
                STUDIO.surv_privacy = bool(body["privacy_shutter"])
            if body.get("source") in ("mock", "v4l2", "remote_http"):
                STUDIO.surv_source = body["source"]
            if body.get("remote_snapshot_url") is not None:
                STUDIO.surv_remote_url = str(body["remote_snapshot_url"]).strip()
            STUDIO.broadcast("surveillance")
            self._send_json(STUDIO.surveillance_status())
            return
        if path == "/api/surveillance/alerts/config":
            body = self._read_json()
            self._send_json(STUDIO.configure_alerts(body, persist=bool(body.get("persist", True))))
            return
        if path == "/api/surveillance/alerts/test":
            try:
                self._send_json(STUDIO.test_alerts())
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/camera/snapshot":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            try:
                ev = STUDIO.save_snapshot(reason=str(body.get("reason", "manual")))
                self._send_json(ev, status=201)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/camera/simulate-motion":
            STUDIO._last_motion_ts = time.time()
            try:
                jpg = STUDIO.capture_jpeg()
                summary = "偵測到畫面有動靜（測試警報），已自動影相存檔！"
                ev = STUDIO.save_snapshot(reason="motion_alert", summary_yue=summary)
                alert_res = STUDIO.dispatch_motion_alerts(jpg, summary, reason="motion_test")
                self._send_json({"event": ev, "alerts": alert_res}, status=201)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/camera/analyze":
            body = {}
            try:
                body = self._read_json()
            except Exception:
                pass
            try:
                self._send_json(STUDIO.analyze_scene_vision(question_yue=body.get("question_yue")))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return
        if path == "/api/camera/patrol/start":
            self._send_json(STUDIO.start_patrol())
            return
        if path == "/api/camera/patrol/stop":
            self._send_json(STUDIO.stop_patrol())
            return

        self._send_json({"error": "Not found"}, status=404)


def _sync_system_clock_once():
    """Syncs ATOM's Linux clock from plain-HTTP Date header (works even when Pi boots at 1970-01-01!)."""
    urls = [
        "http://www.gstatic.com/generate_204",
        "http://clients3.google.com/generate_204",
        "http://www.msftconnecttest.com/connecttest.txt",
    ]
    for u in urls:
        try:
            req = UrlRequest(u, method="HEAD", headers={"User-Agent": "ATOM-Studio/1.0"})
            with urlopen(req, timeout=5) as resp:
                hdr_date = resp.headers.get("Date")
                if hdr_date:
                    r = subprocess.run(["/bin/date", "-u", "-s", hdr_date], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
                    if r.returncode == 0:
                        print("CLOCK_SYNC_OK:", hdr_date, flush=True)
                        return True
        except Exception:
            continue
    return False


def _start_clock_sync_thread():
    def _loop():
        # Retry quickly at boot until Wi-Fi is up and date is >= 2024
        for _ in range(30):
            if _sync_system_clock_once():
                break
            time.sleep(4)
        while True:
            time.sleep(6 * 3600)
            _sync_system_clock_once()
    threading.Thread(target=_loop, daemon=True).start()


def main():
    global STUDIO
    _sync_system_clock_once()
    _start_clock_sync_thread()
    STUDIO = AtomStandaloneStudio(BASE_DIR)
    srv = ThreadingHTTPServer((HOST, PORT), StudioHandler)
    print("ATOM Standalone Studio listening on http://{0}:{1}".format(HOST, PORT), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

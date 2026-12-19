#!/usr/bin/env python3
"""
Original Kodansha ATOM Full Feature Restoration Module (Hong Kong Cantonese Edition).
Zero third-party dependencies — strict Python 3.5.2+ stdlib only.

Restores all features from Kodansha's official ATOM guide (atom_kurashi.pdf):
- Profile & Rules (情報・やくそくごと): ATOM Name, Home City/District, Volume, Speech Speed,
  Silent Mode, Talkativeness, Operating Hours, Nap Time, Head Touch (POT) Mode,
  3 Custom Self-Introductions, Periodic Daily Habits/Reminders, Servo Trim Calibration
- Friends & Messages (ともだち・伝言): Up to 12 friends with photo, birthday, likes,
  intimacy score, leave/read messages, and personalized Happy Birthday song
- Live Hong Kong Weather (Hong Kong Observatory Open Data API + wttr.in fallback)
- Live RSS News Reader (RTHK / HK RSS presets + custom RSS URLs via xml.etree.ElementTree)
- Personal Schedule & iCal (.ics) Calendar Reader + Advance Voice Reminders
- Email Inbox Reader (stdlib IMAP4_SSL / POP3_SSL)
- Classic Special Skills (特技):
  * Atom Pose (アトムポーズ)
  * Daily Horoscope / Fortune Telling (占い + lucky color eye LED!)
  * Age Guessing Game via Forehead Camera + AI Vision (年齢当てゲーム)
  * Photo Countdown with Flash Eye LED + optional Telegram/Email send (写真を撮る)
  * Cantonese Riddles (なぞなぞ) with hints
  * Cantonese Word Chain (しりとり / 詞語接龍) with high-score tracker
  * Physical Arm Flag-Raising Game (旗上げゲーム: Easy / Normal / Hard)
  * HK Geography, Sports & Astro Boy Trivia Quiz (クイズ)
  * Cantonese Storybooks & 3 Classic Rakugo Tales (壽限無, 時蕎麥麵, 孤寒鬼嘅鐵鎚)
  * Local Spot / Outing / Deals Search (スポット・行楽・特売)
  * Custom Music / Radio Stream Playlist (音楽をかける)
"""

import datetime
import email
import email.header
import hashlib
import imaplib
import json
import os
import poplib
import random
import re
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote
from urllib.request import Request as UrlRequest, urlopen

HK_TZ = datetime.timezone(datetime.timedelta(hours=8))

SPEECH_SPEED_RATES = {
    "slow": "-12%",
    "normal": "+6%",
    "fast": "+24%",
}

DEFAULT_RSS_FEEDS = [
    {"name": "香港電台 本地新聞 (RTHK Local)", "url": "https://rthk.hk/rthk/news/rss/c_expressnews_clocal.xml"},
    {"name": "香港電台 國際新聞 (RTHK World)", "url": "https://rthk.hk/rthk/news/rss/c_expressnews_cinternational.xml"},
    {"name": "香港電台 財經新聞 (RTHK Finance)", "url": "https://rthk.hk/rthk/news/rss/c_expressnews_cfinance.xml"},
]

ZODIAC_SIGNS = [
    {"id": "aries",       "name": "白羊座", "aliases": ("白羊", "牡羊", "aries")},
    {"id": "taurus",      "name": "金牛座", "aliases": ("金牛", "taurus")},
    {"id": "gemini",      "name": "雙子座", "aliases": ("雙子", "双子", "gemini")},
    {"id": "cancer",      "name": "巨蟹座", "aliases": ("巨蟹", "cancer")},
    {"id": "leo",         "name": "獅子座", "aliases": ("獅子", "狮子", "leo")},
    {"id": "virgo",       "name": "處女座", "aliases": ("處女", "处女", "virgo")},
    {"id": "libra",       "name": "天秤座", "aliases": ("天秤", "天平", "libra")},
    {"id": "scorpio",     "name": "天蠍座", "aliases": ("天蠍", "天蝎", "scorpio")},
    {"id": "sagittarius", "name": "人馬座", "aliases": ("人馬", "射手", "sagittarius")},
    {"id": "capricorn",   "name": "山羊座", "aliases": ("山羊", "摩羯", "capricorn")},
    {"id": "aquarius",    "name": "水瓶座", "aliases": ("水瓶", "寶瓶", "aquarius")},
    {"id": "pisces",      "name": "雙魚座", "aliases": ("雙魚", "双鱼", "pisces")},
]

LUCKY_COLORS = [
    ("天藍色", "cyan", "#00e5ff"),
    ("陽光黃", "yellow", "#ffe600"),
    ("翡翠綠", "green", "#00e640"),
    ("粉紅色", "pink", "#ff3399"),
    ("熱情紅", "red", "#ff2222"),
    ("活力橙", "orange", "#ff6b00"),
    ("神秘紫", "purple", "#b400ff"),
    ("海洋藍", "blue", "#0044ff"),
    ("純潔白", "white", "#ffffff"),
]

LUCKY_ITEMS = [
    "凍檸茶", "鎖匙扣", "筆記簿", "耳機", "手錶", "雨傘", "微笑", "環保袋",
    "原子筆", "太陽眼鏡", "水樽", "八達通", "朱古力", "波鞋", "音樂盒",
]

FORTUNE_ADVICE = [
    "今日精神特別爽利，有咩想做就大膽試下啦！",
    "貴人就喺身邊，多啲同朋友傾計會有意外驚喜呀！",
    "今日適合放慢腳步，飲杯好嘢獎勵下自己！",
    "靈感爆棚嘅一日，試下用新方法解決問題會事半功倍！",
    "笑多啲好運就會自然跟住你，今日人緣超旺呀！",
    "做決定前諗多兩秒，穩打穩紮就會好順利！",
    "今日財運同小確幸都唔錯，可能會遇到心頭好！",
    "記得早啲休息補充能量，聽日會更加精彩！",
]

RIDDLE_BANK = [
    {"q": "乜嘢動物最鍾意問「點解」？", "hint": "用英文諗下「豬」或者「為甚麼」同邊種動物似音？係一種鳥類呀！", "a": "貓頭鷹（Why? 唔係，係「豬」？唔係，係「點解」— 其實係「海豚」定「企鵝」？哈哈開玩笑！正答係「貓頭鷹」因為佢成日叫 Who Who！）", "keys": ("貓頭鷹", "owl")},
    {"q": "乜嘢門永遠都推唔開，亦都拉唔開？", "hint": "踢波會見到佢！", "a": "球門！", "keys": ("球門", "龍門")},
    {"q": "有一樣嘢，你越洗佢就越污糟，係咩嚟㗎？", "hint": "每日沖涼同洗手都會用到佢！", "a": "水！", "keys": ("水",)},
    {"q": "乜嘢書喺書店一定買唔到？", "hint": "唔係睇故仔嘅書，係用嚟寄信或者寫畀人嘅！", "a": "秘書（或者情書／遺書）！", "keys": ("秘書", "情書", "遺書")},
    {"q": "乜嘢車有轆但係冇人坐得入去？", "hint": "去公園或者海邊吹吹風就見到佢轉！", "a": "風車！", "keys": ("風車",)},
    {"q": "一個字，人人見到都會讀錯，係咩字？", "hint": "好直接㗎，唔好諗太複雜！", "a": "「錯」字！", "keys": ("錯",)},
    {"q": "乜嘢瓜唔食得，但係好多人鍾意睇？", "hint": "唔係水果，係講緊蠢蠢地或者戲劇！唔，其實係「傻瓜」！", "a": "傻瓜！", "keys": ("傻瓜", "木瓜")},
    {"q": "點解長頸鹿條頸咁長？", "hint": "諗下佢個頭生喺邊度！", "a": "因為佢個頭生得好高呀嘛！", "keys": ("頭", "高")},
    {"q": "乜嘢海一滴水都冇？", "hint": "好多人喺書本或者人山人海度見過！", "a": "辭海（或者人海、花海）！", "keys": ("辭海", "人海", "花海")},
    {"q": "有一種布，剪極都剪唔斷，係咩布？", "hint": "喺大自然高山流水度見到！", "a": "瀑布！", "keys": ("瀑布",)},
    {"q": "乜嘢鼠用兩隻腳行路？", "hint": "迪士尼最出名嗰隻！", "a": "米奇老鼠！（順便問，乜嘢鴨用兩隻腳行？全部鴨都係用兩隻腳行㗎哈哈！）", "keys": ("米奇", "米老鼠")},
    {"q": "乜嘢馬唔食草，又唔會跑？", "hint": "喺海裡面住，或者過馬路踩住佢！", "a": "海馬（或者斑馬線／木馬）！", "keys": ("海馬", "木馬", "斑馬線")},
    {"q": "有嘴唔識講嘢，有肚唔識食飯，日日幫你裝水，係咩？", "hint": "沖茶煲水必備！", "a": "茶壺（或者水壺）！", "keys": ("茶壺", "水壺")},
    {"q": "乜嘢燈著咗都唔會發光？", "hint": "係一種交通規則或者燈謎！唔，其實係「紅綠燈」？唔係，係「燈謎」或者「盲燈」— 正答係「登」山嘅「登」？唔，其實係「電梯唔著燈」！好啦正答係「熄咗嘅燈」！", "a": "壞咗嘅燈（或者熄咗嘅燈）！", "keys": ("壞", "熄", "關")},
    {"q": "邊個地方嘅人永遠唔會覺得凍？", "hint": "試下用廣東話諧音諗下邊種「山」或者「港」！", "a": "暖爐旁邊（或者赤道）！", "keys": ("赤道", "暖爐", "太陽")},
    {"q": "乜嘢醫生唔使開藥，淨係幫你剪嘢？", "hint": "唔係醫院，係幫樹或者頭毛！", "a": "髮型師（或者樹醫生）！", "keys": ("髮型", "樹")},
    {"q": "太陽公公最怕乜嘢？", "hint": "落雨之前成日出現！", "a": "烏雲（或者夜晚）！", "keys": ("烏雲", "雲", "夜晚")},
    {"q": "乜嘢鐘永遠唔會行，但係一日有兩次準時？", "hint": "佢冇電或者停咗！", "a": "壞咗嘅鐘！", "keys": ("壞", "停", "冇電")},
]

WORD_CHAIN_DICT = [
    "阿童木", "木瓜", "瓜子", "子彈", "彈琴", "琴鍵", "鍵盤", "盤子",
    "香港", "港口", "口罩", "太陽", "陽光", "光明", "明天", "天氣",
    "氣球", "球場", "場地", "地球", "球迷", "迷宮", "宮殿", "殿堂",
    "天空", "空氣", "氣溫", "溫泉", "泉水", "水果", "果汁", "汁液",
    "朋友", "友誼", "音樂", "樂園", "園丁", "開心", "心情", "情歌",
    "歌唱", "唱片", "片段", "段落", "落葉", "葉子", "小鳥", "鳥巢",
    "早餐", "餐廳", "廳堂", "糖果", "果醬", "蛋糕", "糕點", "點心",
    "心臟", "月亮", "亮光", "光陰", "星星", "星球", "咖啡", "奶茶",
    "茶樓", "樓梯", "梯級", "學校", "校長", "長城", "城市", "市場",
    "電影", "影相", "相機", "機械", "機器", "電話", "話題", "題目",
    "海邊", "邊境", "風景", "景色", "色彩", "彩虹", "紅色", "藍色",
    "綠色", "黃色", "白色", "夜晚", "晚安", "安全", "全家", "家人",
    "人民", "民主", "主人", "雪糕", "冬天", "夏天", "春天", "秋天",
    "火車", "車站", "站牌", "飛機", "機場", "巴士", "電車", "渡輪",
    "花園", "蜜蜂", "蜂蜜", "熊貓", "貓咪", "小狗", "金魚", "魚蛋",
    "菠蘿", "麵包", "包子", "燒賣", "蝦餃", "叉燒", "飯盒", "盒仔",
]

QUIZ_BANKS = {
    "hk_geo": {
        "title": "香港及世界地理問答 (地區クイズ)",
        "questions": [
            {"q": "香港最高嘅山峰係邊一座？", "choices": ["太平山", "大帽山", "獅子山"], "ans": 1, "explain": "大帽山海拔 957 米，係香港最高峰！"},
            {"q": "連接香港島同九龍最歷史悠久嘅過海渡輪叫咩名？", "choices": ["天星小輪", "噴射飛航", "富裕小輪"], "ans": 0, "explain": "天星小輪由 1888 年開始服務，係香港經典標誌！"},
            {"q": "香港面積最大嘅離島係邊一個？", "choices": ["長洲", "南丫島", "大嶼山"], "ans": 2, "explain": "大嶼山係香港最大島嶼，比香港島仲大接近一倍！"},
            {"q": "日本富士山位於本州邊兩個縣之間？", "choices": ["靜岡縣同山梨縣", "東京都同千葉縣", "大阪府同京都府"], "ans": 0, "explain": "富士山橫跨靜岡縣同山梨縣，海拔 3776 米！"},
            {"q": "世界上最大嘅海洋係邊一個？", "choices": ["大西洋", "印度洋", "太平洋"], "ans": 2, "explain": "太平洋覆蓋咗地球接近三分之一表面積！"},
            {"q": "香港邊一個區以「女人街」同「波鞋街」聞名？", "choices": ["旺角", "銅鑼灣", "赤柱"], "ans": 0, "explain": "旺角嘅通菜街（女人街）同花園街（波鞋街）係香港必去地標！"},
            {"q": "邊一個國家被稱為「楓葉之國」？", "choices": ["澳洲", "加拿大", "瑞士"], "ans": 1, "explain": "加拿大國旗正中間就有一塊紅色楓葉！"},
        ],
    },
    "sports": {
        "title": "運動同常識問答 (スポーツクイズ)",
        "questions": [
            {"q": "標準足球比賽，每隊場上同時有幾多位球員（連守門員）？", "choices": ["9 位", "11 位", "12 位"], "ans": 1, "explain": "標準十一人制足球每隊有 10 名外場球員加 1 名守門員！"},
            {"q": "2020 東京奧運會幫香港奪得歷史性男子花劍金牌嘅劍擊運動員係邊位？", "choices": ["張家朗", "何詩蓓", "李慧詩"], "ans": 0, "explain": "「劍神」張家朗連續喺東京同巴黎奧運奪得男子花劍金牌！"},
            {"q": "籃球比賽入面，喺三分線外面射入一球有幾多分？", "choices": ["2 分", "3 分", "4 分"], "ans": 1, "explain": "三分線外射入可得 3 分！"},
            {"q": "羽毛球比賽通常係邊個分數先贏一局？", "choices": ["15 分", "21 分", "25 分"], "ans": 1, "explain": "現行羽毛球採用 21 分每球得分制！"},
            {"q": "奧林匹克五環旗有邊五隻顏色？", "choices": ["藍、黃、黑、綠、紅", "紅、橙、黃、綠、藍", "白、藍、紅、綠、紫"], "ans": 0, "explain": "奧運五環由藍、黃、黑、綠、紅組成，代表五大洲團結！"},
            {"q": "馬拉松長跑嘅標準距離大約係幾多公里？", "choices": ["21.1 公里", "42.195 公里", "50 公里"], "ans": 1, "explain": "全馬拉松標準距離係 42.195 公里！"},
        ],
    },
    "astro": {
        "title": "小飛俠阿童木粉絲問答 (アトムクイズ)",
        "questions": [
            {"q": "小飛俠阿童木嘅作者「漫畫之神」係邊位？", "choices": ["藤子・F・不二雄", "手塚治虫", "鳥山明"], "ans": 1, "explain": "手塚治虫老師喺 1952 年創作咗《鐵臂阿童木》！"},
            {"q": "小飛俠阿童木擁有幾多馬力嘅超強動力？", "choices": ["一萬馬力", "十萬馬力", "五十萬馬力"], "ans": 1, "explain": "十萬馬力就係阿童木最經典嘅七大威力之一！"},
            {"q": "阿童木嘅妹妹叫咩名？", "choices": ["烏蘭 (Uran)", "靜香", "小丸子"], "ans": 0, "explain": "阿童木嘅妹妹叫烏蘭（ウラン），同樣係五萬馬力嘅可愛機械人！"},
            {"q": "創造阿童木嘅科學省長官係邊位博士？", "choices": ["天馬博士", "大木博士", "茶水博士"], "ans": 0, "explain": "天馬博士創造咗阿童木，後來由茶水博士收養同照顧！"},
            {"q": "阿童木嘅生日係漫畫設定嘅幾月幾號？", "choices": ["1 月 1 號", "4 月 7 號", "12 月 25 號"], "ans": 1, "explain": "4 月 7 號就係阿童木嘅官方誕生紀念日！"},
        ],
    },
}

STORIES_AND_RAKUGO = {
    "rakugo_jugemu": {
        "id": "rakugo_jugemu",
        "category": "rakugo",
        "title": "經典落語：《壽限無》(寿限無)",
        "title_short": "落語・壽限無",
        "segments": [
            ("bow_polite", "cyan", "各位觀眾大家好！今日小飛俠為大家講一段日本最經典嘅搞笑落語——《壽限無》！"),
            ("wave_hello", "yellow", "從前有兩公婆生咗個好得意嘅BB仔，想幫佢改個最長命百歲、大吉大利嘅名，於是去搵廟裡面嘅住持大師請教。"),
            ("nod_yes", "green", "大師講咗一大堆好意頭嘅詞語：壽限無、五劫之擦切、海砂利水魚、水行末、雲來末、風來末、食寢處住處、藪柑子、長久命、長助！"),
            ("celebrate", "pink", "點知爸爸樣樣都鍾意，唔想揀，乾脆將全部字夾埋一齊做個仔嘅全名！於是每次叫佢食飯，由朝早叫到晏晝先叫完！"),
            ("dance_groove", "orange", "有一日，壽限無同朋友玩嗰陣撞親額頭腫咗一嚿，朋友衝返去搵佢媽媽求救：『伯母呀！壽限無壽限無五劫之擦切海砂利水魚……佢撞親個頭呀！』"),
            ("bow_polite", "cyan", "等到個朋友終於氣喘喘講完個全名，媽媽問：『咁佢而家點呀？』朋友話：『講講下……佢額頭嗰嚿腫已經好返晒啦！』哈哈，多謝各位捧場！"),
        ],
    },
    "rakugo_tokisoba": {
        "id": "rakugo_tokisoba",
        "category": "rakugo",
        "title": "經典落語：《時蕎麥麵》(時そば)",
        "title_short": "落語・時蕎麥麵",
        "segments": [
            ("bow_polite", "cyan", "各位街坊大家好！今日小飛俠講第二段經典落語——《時蕎麥麵》！"),
            ("wave_hello", "yellow", "話說一個凍冰冰嘅夜晚，有個好鬼醒目嘅大叔去街邊檔食一碗熱辣辣嘅蕎麥麵，一碗賣十六文錢。"),
            ("nod_yes", "green", "佢一路食一路讚：『嘩！你隻碗好靚、條麵好彈牙、塊竹輪又大又甜！』讚到老闆心花怒放。"),
            ("hero_pose", "orange", "到埋單嗰陣，大叔拎住一文錢逐個數落老闆隻手：『一、二、三、四、五、六、七、八……唔該老闆，而家幾點呀？』老闆答：『九點！』大叔順住數：『十、十一、十二、十三、十四、十五、十六，啱啱好，多謝！』呃咗老闆一文錢！"),
            ("shake_no", "red", "隔籬有個笨笨地嘅阿叔睇到晒，第二晚想照辦煮碗，點知佢早咗去，食完一碗難食嘅麵，數到八就問：『老闆而家幾點？』"),
            ("celebrate", "pink", "點知老闆答：『而家四點！』阿叔傻下傻下順住數：『五、六、七、八、九、十……十六！』結果唔單止冇慳到，仲畀多咗四文錢添！哈哈，做人真係唔好貪小便宜呀！"),
        ],
    },
    "rakugo_kanazuchi": {
        "id": "rakugo_kanazuchi",
        "category": "rakugo",
        "title": "經典落語：《孤寒鬼嘅鐵鎚》(ケチの金槌)",
        "title_short": "落語・孤寒鬼鐵鎚",
        "segments": [
            ("bow_polite", "cyan", "各位朋友，今日小飛俠為大家講第三段搞笑落語——《孤寒鬼嘅鐵鎚》！"),
            ("wave_hello", "yellow", "話說街尾住咗個全村最孤寒嘅老爺，連一粒米跌落地都要執返起吹乾淨食。"),
            ("nod_yes", "green", "有一日老爺屋企要釘一粒釘，但係佢連自己把鐵鎚都唔捨得用，怕用蝕咗個鎚頭，於是叫個仔過隔籬鄰居借鐵鎚。"),
            ("shake_no", "orange", "點知隔籬位鄰居更加孤寒！鄰居問：『你哋釘木釘定鐵釘呀？』個仔答：『鐵釘呀！』鄰居即刻話：『嘩！釘鐵釘會整花我把鐵鎚，唔借！』"),
            ("hero_pose", "red", "個仔行返屋企同老爺報告，老爺嬲到跳起話：『乜呢個世界有人孤寒到咁㗎！釘一粒鐵釘都唔肯借把鎚！』"),
            ("celebrate", "cyan", "老爺深吸一口氣講：『好！冇計啦，今日就唯有破例……用我自己嗰把鐵鎚啦！』哈哈，兩個都係孤寒界冠軍呀！多謝收聽！"),
        ],
    },
    "book_astro_birth": {
        "id": "book_astro_birth",
        "category": "storybook",
        "title": "廣東話繪本：《十萬馬力小飛俠的誕生》",
        "title_short": "繪本・阿童木誕生",
        "segments": [
            ("wave_hello", "cyan", "歡迎嚟到小飛俠故事時間！今日講嘅繪本係《十萬馬力小飛俠的誕生》。"),
            ("nod_yes", "blue", "喺未來科技好發達嘅都市裡面，茶水博士同科學家一齊照顧住一位特別嘅機械男仔，佢擁有十萬馬力、識飛天，仲有一顆好溫柔嘅心。"),
            ("hero_pose", "yellow", "小飛俠最鍾意幫人，無論係幫小朋友搵返走失嘅貓仔，定係保護城市嘅安全，佢都會笑住話：交畀我啦！"),
            ("celebrate", "green", "而家小飛俠嚟到你屋企，陪你傾廣東話、報天氣、講故事、睇屋企，希望成為你最貼心嘅機械人好朋友！晚安或者加油呀！"),
        ],
    },
    "book_tortoise_hare": {
        "id": "book_tortoise_hare",
        "category": "storybook",
        "title": "廣東話繪本：《龜兔賽跑新編》",
        "title_short": "繪本・龜兔賽跑",
        "segments": [
            ("wave_hello", "green", "小飛俠繪本時間開始啦！今日我哋講《龜兔賽跑》！"),
            ("nod_yes", "yellow", "森林裡面有隻跑得好快嘅白兔，日日笑烏龜行路慢吞吞。烏龜唔嬲，淨係笑笑口話：不如我哋由山腳賽跑上山頂啦！"),
            ("dance_groove", "orange", "比賽開始，白兔一眨眼就跑得好遠，佢見烏龜仲喺後面，心諗：我瞓一陣晏覺先都贏硬啦！於是喺樹底呼呼大睡。"),
            ("celebrate", "cyan", "烏龜一步一步唔放棄，唔理幾攰都堅持行上去，最後竟然比白兔早到終點！呢個故事教曉我哋：只要有恆心唔驕傲，一定會成功！"),
        ],
    },
}

ATOM_POSE_JOINTS = {
    "head_pitch": -14.0,
    "head_yaw": 12.0,
    "r_shoulder_pitch": -145.0,
    "r_shoulder_roll": -12.0,
    "r_elbow_pitch": 10.0,
    "l_shoulder_pitch": 18.0,
    "l_shoulder_roll": 18.0,
    "l_elbow_pitch": -25.0,
}

PROACTIVE_REMARKS_YUE = [
    "哈囉！你忙緊啲乜呀？有咩需要隨時叫「小飛俠」呀！",
    "飲多啲水休息下呀！需要嘅話我可以同你玩猜謎語或者跳隻舞㗎！",
    "今日精神點呀？想聽香港天氣或者新聞可以同我講呀！",
    "小飛俠喺度陪緊你！不如我擺個阿童木甫士畀你睇？",
]

HYAKUNIN_ISSHU = [
    {
        "num": 1, "author": "天智天皇",
        "jp": "秋の田の かりほの庵の 苫をあらみ わが衣手は 露にぬれつつ",
        "yue": "第一首，天智天皇《百人一首》名句：秋收稻田旁邊嘅簡陋草屋，屋頂編得疏疏落落，夜晚露水滲入嚟整濕晒我隻衣袖。呢首詩表達君主體恤農民收割辛勞嘅溫暖心情！",
    },
    {
        "num": 2, "author": "持統天皇",
        "jp": "春すぎて 夏来にけらし 白妙の 衣ほすてふ 天の香具山",
        "yue": "第二首，持統天皇《百人一首》：春天啱啱過去，夏天已經靜靜嚟到啦！遠望天香具山，見到白雪雪嘅夏衣曬滿山頭，真係清爽又充滿生氣！",
    },
    {
        "num": 9, "author": "小野小町",
        "jp": "花の色は うつりにけりな いたづらに わが身よにふる ながめせしまに",
        "yue": "第九首，小野小町《百人一首》名句：櫻花美麗嘅顏色喺連綿春雨之中悄悄褪色，就好似我望住雨景發呆之間，青春光陰亦都靜靜流逝。提醒我哋要珍惜每一日呀！",
    },
    {
        "num": 17, "author": "在原業平",
        "jp": "ちはやぶる 神代もきかず 竜田川 からくれなゐに 水くくるとは",
        "yue": "第十七首，在原業平《百人一首》名句：連神話時代都未聽過咁震撼嘅靚景——龍田川上面飄滿火紅楓葉，好似幫成條河染咗一片鮮紅紮染一樣！",
    },
    {
        "num": 33, "author": "紀友則",
        "jp": "ひさかたの 光のどけき 春の日に しづ心なく 花の散るらむ",
        "yue": "第三十三首，紀友則《百人一首》：喺陽光咁和煦溫柔嘅春日裡面，點解櫻花花瓣好似心急咁紛紛飄落呢？好有詩意呀！",
    },
    {
        "num": 77, "author": "崇德院",
        "jp": "瀬をはやみ 岩にせかるる 滝川の われても末に あはむとぞ思ふ",
        "yue": "第七十七首，崇德院《百人一首》浪漫名句：湍急嘅溪水撞到大石頭雖然暫時一分為二，但係流到最後始終會再次匯合！寓意有緣人點都會重逢！",
    },
]

TANG_POEMS = [
    {"title": "靜夜思", "author": "李白", "lines": "床前明月光，疑是地上霜。舉頭望明月，低頭思故鄉。", "note": "李白最經典嘅思鄉詩，望住月亮就會諗起屋企人！"},
    {"title": "春曉", "author": "孟浩然", "lines": "春眠不覺曉，處處聞啼鳥。夜來風雨聲，花落知多少。", "note": "春天瞓到自然醒，聽到雀仔吱吱叫，真係好寫意！"},
    {"title": "登鸛雀樓", "author": "王之渙", "lines": "白日依山盡，黃河入海流。欲窮千里目，更上一層樓。", "note": "想睇得更遠，就要繼續努力更上一層樓！小飛俠同你一齊加油！"},
    {"title": "憫農", "author": "李紳", "lines": "鋤禾日當午，汗滴禾下土。誰知盤中餐，粒粒皆辛苦。", "note": "每一粒飯都係農夫辛辛苦苦種出嚟，食飯要珍惜唔好浪費呀！"},
    {"title": "詠鵝", "author": "駱賓王", "lines": "鵝，鵝，鵝，曲項向天歌。白毛浮綠水，紅掌撥清波。", "note": "白鵝彎住條頸向天唱歌，畫面好生動可愛！"},
    {"title": "江雪", "author": "柳宗元", "lines": "千山鳥飛絕，萬徑人蹤滅。孤舟簑笠翁，獨釣寒江雪。", "note": "大雪紛飛嘅江面上面，只有一位漁翁靜靜垂釣，意境好清靜！"},
]


def _hk_now():
    return datetime.datetime.now(HK_TZ)


def _ssl_ctx():
    ctx = ssl.create_default_context()
    if os.path.exists("/etc/ssl/certs/ca-certificates.crt"):
        ctx.load_verify_locations("/etc/ssl/certs/ca-certificates.crt")
    return ctx


def _http_get_bytes(url, timeout=10, headers=None):
    hdrs = {"User-Agent": "Mozilla/5.0 (ATOM-Studio-HK/1.0)"}
    if headers:
        hdrs.update(headers)
    req = UrlRequest(url, headers=hdrs)
    try:
        with urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
            return resp.read()
    except Exception as exc:
        # ATOM's 2017 Yocto CA bundle lacks newer ISRG/Sectigo roots for some public HK feeds
        if "CERTIFICATE_VERIFY_FAILED" in str(exc) or isinstance(exc, ssl.SSLError):
            with urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as resp:
                return resp.read()
        raise


def _decode_mime_header(raw_val):
    if not raw_val:
        return ""
    parts = []
    try:
        for chunk, enc in email.header.decode_header(raw_val):
            if isinstance(chunk, bytes):
                parts.append(chunk.decode(enc or "utf-8", "replace"))
            else:
                parts.append(str(chunk))
        return "".join(parts).strip()
    except Exception:
        return str(raw_val).strip()


def _clean_slug(raw, prefix="item"):
    s = re.sub(r"[^a-z0-9_-]+", "_", (raw or "").strip().lower()).strip("_")
    if not s:
        s = "{0}_{1}".format(prefix, int(time.time() * 1000) % 1000000)
    return s[:48]


class AtomSkillsManager(object):
    """Manages all restored original Kodansha ATOM skills, friends, settings, games & scheduler."""

    def __init__(self, studio):
        self.studio = studio
        self.data_dir = os.path.join(studio.root_dir, "data")
        self.friends_photo_dir = os.path.join(self.data_dir, "friends_photos")
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.friends_photo_dir, exist_ok=True)

        self.settings_path = os.path.join(self.data_dir, "atom_settings.json")
        self.friends_path = os.path.join(self.data_dir, "friends.json")
        self.messages_path = os.path.join(self.data_dir, "messages.json")
        self.schedule_path = os.path.join(self.data_dir, "schedule.json")
        self.games_path = os.path.join(self.data_dir, "games_state.json")

        self._lock = threading.RLock()
        self.settings = self._load_settings()
        self.friends = self._load_json(self.friends_path, [])
        self.messages = self._load_json(self.messages_path, [])
        self.schedule = self._load_json(self.schedule_path, [])
        self.games_persist = self._load_json(self.games_path, {"word_chain_best": 0, "quiz_best": 0})

        # Active in-memory interactive game / storytelling state
        self.active_game = None
        self._story_stop = threading.Event()
        self._flag_stop = threading.Event()
        self._sched_stop = threading.Event()
        self._last_fired_keys = {}
        self._last_proactive_ts = time.time()
        self._last_pot_ts = 0.0
        self._boot_day = _hk_now().strftime("%Y-%m-%d")
        self._boot_ts = time.time()

        # Email inbox credentials (stored in .env, never serialized in plaintext)
        self.mail_protocol = (studio.env.get("ATOM_MAIL_PROTOCOL", "imap") or "imap").strip().lower()
        self.mail_host = studio.env.get("ATOM_MAIL_HOST", "").strip()
        try:
            self.mail_port = int(studio.env.get("ATOM_MAIL_PORT", "993") or "993")
        except Exception:
            self.mail_port = 993
        self.mail_user = studio.env.get("ATOM_MAIL_USER", "").strip()
        self.mail_pass = studio.env.get("ATOM_MAIL_PASS", "").strip()

        # Apply saved volume & start background scheduler + POT watcher
        self.apply_volume(self.settings.get("volume", 82))
        self._start_background_workers()

    # ---- Persistence helpers ----

    def _load_json(self, path, default):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return json.loads(json.dumps(default))

    def _save_json(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def _default_settings(self):
        return {
            "atom_name": "小飛俠",
            "home_city": "香港",
            "home_district": "九龍",
            "volume": 82,
            "speech_speed": "normal",       # slow | normal | fast
            "silent_mode": False,           # サイレントモード
            "talkativeness": "normal",      # high | normal | low
            "active_start": "08:00",        # 稼働時間 start
            "active_end": "22:30",          # 稼働時間 end
            "nap_enabled": False,           # お昼寝の時間
            "nap_start": "13:30",
            "nap_end": "14:30",
            "auto_shutdown_enabled": False, # 起動・OFF設定 (自動關機時間)
            "auto_shutdown_time": "23:30",
            "hide_friend_profiles": False,  # ともだちのプロフィールを内緒にする
            "head_touch_mode": "pet",       # pet | cancel | silent
            "custom_intros": [
                "哈囉大家好！我係十萬馬力嘅小飛俠阿童木！我聽得明廣東話，仲識報香港天氣、講新聞、講故事、跳舞同幫你睇屋企㗎！",
                "",
                "",
            ],
            "periodic_tasks": [
                {
                    "id": "morning_radio_taiso",
                    "enabled": False,
                    "time": "08:30",
                    "days": "daily",
                    "label": "早晨提醒做廣播體操",
                    "action": "speak",
                    "text": "早晨呀！係時候伸展下筋骨做廣播體操啦！",
                },
            ],
            "rss_feeds": list(DEFAULT_RSS_FEEDS),
            "ical_url": "",
            "playlist": [
                {"id": "song_atom_march", "name": "小飛俠阿童木進行曲 (原廠)", "type": "factory", "target": "song_atom_march"},
                {"id": "song_fortune", "name": "戀愛幸運曲奇 (原廠)", "type": "factory", "target": "song_fortune"},
                {"id": "song_sekai", "name": "世界上唯一的花 (原廠)", "type": "factory", "target": "song_sekai"},
                {"id": "song_little_star", "name": "一閃一閃小星星 (原廠)", "type": "factory", "target": "song_little_star"},
            ],
            "servo_trims": {},  # joint_name -> float offset (-10..+10 deg)
        }

    def _load_settings(self):
        base = self._default_settings()
        saved = self._load_json(self.settings_path, {})
        if isinstance(saved, dict):
            base.update(saved)
        if not isinstance(base.get("custom_intros"), list):
            base["custom_intros"] = self._default_settings()["custom_intros"]
        while len(base["custom_intros"]) < 3:
            base["custom_intros"].append("")
        base["custom_intros"] = base["custom_intros"][:3]
        if not isinstance(base.get("rss_feeds"), list) or not base["rss_feeds"]:
            base["rss_feeds"] = list(DEFAULT_RSS_FEEDS)
        if not isinstance(base.get("periodic_tasks"), list):
            base["periodic_tasks"] = []
        if not isinstance(base.get("playlist"), list):
            base["playlist"] = self._default_settings()["playlist"]
        if not isinstance(base.get("servo_trims"), dict):
            base["servo_trims"] = {}
        return base

    def save_settings(self):
        with self._lock:
            self._save_json(self.settings_path, self.settings)

    # ---- Speech / Volume / Rule Helpers ----

    def get_tts_rate(self, default_rate="+6%"):
        sp = str(self.settings.get("speech_speed", "normal")).lower()
        return SPEECH_SPEED_RATES.get(sp, default_rate)

    def get_pa_volume(self):
        vol = max(0, min(100, int(self.settings.get("volume", 82))))
        return int(round(vol * 65536.0 / 100.0))

    def apply_volume(self, volume_pct):
        vol = max(0, min(100, int(volume_pct)))
        with self._lock:
            self.settings["volume"] = vol
            self.save_settings()
        pa_val = str(self.get_pa_volume())
        try:
            import subprocess
            subprocess.run(
                ["pacmd", "set-sink-volume", "alsa_output.platform-soc_sound.analog-stereo", pa_val],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2,
            )
        except Exception:
            pass
        return vol

    def _say(self, text, expression="happy", eye_preset=None, eye_mode="solid", motion_id=None, speak_on_robot=True):
        st = self.studio
        if eye_preset:
            try:
                st.set_eye_light(preset=eye_preset, on=(eye_preset != "off"), mode=eye_mode)
            except Exception:
                pass
        if motion_id and not st.estop_active:
            try:
                if st.get_motion(motion_id):
                    threading.Thread(target=st.play_motion_by_id, args=(motion_id,), daemon=True).start()
            except Exception:
                pass
        tts_meta = st.synthesize_tts(text, speak_on_robot=speak_on_robot)
        st.expression = expression
        st.speech_caption = text
        st.broadcast("speak", {"text": text, "lang": "zh-HK", "audio": tts_meta})
        return tts_meta

    def _in_time_window(self, now_hm, start_hm, end_hm):
        if not start_hm or not end_hm:
            return True
        if start_hm <= end_hm:
            return start_hm <= now_hm <= end_hm
        return now_hm >= start_hm or now_hm <= end_hm

    def is_within_active_hours(self):
        now_hm = _hk_now().strftime("%H:%M")
        if self.settings.get("nap_enabled"):
            if self._in_time_window(now_hm, self.settings.get("nap_start", "13:30"), self.settings.get("nap_end", "14:30")):
                return False
        return self._in_time_window(now_hm, self.settings.get("active_start", "08:00"), self.settings.get("active_end", "22:30"))

    # ---- 1. ATOM Info & Settings (情報・やくそくごと) ----

    def get_overview(self):
        with self._lock:
            free_mb = None
            total_mb = None
            try:
                sv = os.statvfs(self.studio.root_dir)
                free_mb = int((sv.f_bavail * sv.f_frsize) / (1024 * 1024))
                total_mb = int((sv.f_blocks * sv.f_frsize) / (1024 * 1024))
            except Exception:
                pass
            today = _hk_now().strftime("%Y-%m-%d")
            if today != self._boot_day:
                self._boot_day = today
                self._boot_ts = time.time()
            used_min = int((time.time() - self._boot_ts) / 60.0)
            remain_min = max(0, 12 * 60 - used_min)
            unread_msgs = sum(1 for m in self.messages if not m.get("read"))
            return {
                "settings": json.loads(json.dumps(self.settings)),
                "info": {
                    "atom_name": self.settings.get("atom_name", "小飛俠"),
                    "home_city": self.settings.get("home_city", "香港"),
                    "home_district": self.settings.get("home_district", "九龍"),
                    "free_storage_mb": free_mb,
                    "total_storage_mb": total_mb,
                    "daily_used_min": used_min,
                    "daily_remaining_min": remain_min,
                    "friends_count": len(self.friends),
                    "unread_messages": unread_msgs,
                    "schedule_count": len(self.schedule),
                    "within_active_hours": self.is_within_active_hours(),
                    "mail_configured": bool(self.mail_host and self.mail_user and self.mail_pass),
                    "mail_protocol": self.mail_protocol,
                    "mail_host": self.mail_host,
                    "mail_port": self.mail_port,
                    "mail_user": self.mail_user,
                },
                "friends": list(self.friends),
                "messages": list(self.messages),
                "schedule": list(self.schedule),
                "games": {
                    "active": self._public_game_state(),
                    "word_chain_best": self.games_persist.get("word_chain_best", 0),
                    "quiz_best": self.games_persist.get("quiz_best", 0),
                },
                "stories": [
                    {"id": v["id"], "category": v["category"], "title": v["title"], "title_short": v["title_short"]}
                    for v in STORIES_AND_RAKUGO.values()
                ],
                "zodiacs": [{"id": z["id"], "name": z["name"]} for z in ZODIAC_SIGNS],
            }

    def update_settings(self, body):
        with self._lock:
            s = self.settings
            if "atom_name" in body and str(body["atom_name"]).strip():
                s["atom_name"] = str(body["atom_name"]).strip()[:24]
            if "home_city" in body and str(body["home_city"]).strip():
                s["home_city"] = str(body["home_city"]).strip()[:32]
            if "home_district" in body:
                s["home_district"] = str(body["home_district"]).strip()[:32]
            if "volume" in body and body["volume"] is not None:
                self.apply_volume(int(body["volume"]))
            if body.get("speech_speed") in SPEECH_SPEED_RATES:
                s["speech_speed"] = body["speech_speed"]
            if "silent_mode" in body and body["silent_mode"] is not None:
                s["silent_mode"] = bool(body["silent_mode"])
            if body.get("talkativeness") in ("high", "normal", "low"):
                s["talkativeness"] = body["talkativeness"]
            for tk in ("active_start", "active_end", "nap_start", "nap_end", "auto_shutdown_time"):
                if tk in body and re.match(r"^\d{2}:\d{2}$", str(body[tk]).strip()):
                    s[tk] = str(body[tk]).strip()
            if "nap_enabled" in body and body["nap_enabled"] is not None:
                s["nap_enabled"] = bool(body["nap_enabled"])
            if "auto_shutdown_enabled" in body and body["auto_shutdown_enabled"] is not None:
                s["auto_shutdown_enabled"] = bool(body["auto_shutdown_enabled"])
            if "hide_friend_profiles" in body and body["hide_friend_profiles"] is not None:
                s["hide_friend_profiles"] = bool(body["hide_friend_profiles"])
            if body.get("head_touch_mode") in ("pet", "cancel", "silent"):
                s["head_touch_mode"] = body["head_touch_mode"]
            if isinstance(body.get("custom_intros"), list):
                intros = [str(x or "").strip()[:240] for x in body["custom_intros"][:3]]
                while len(intros) < 3:
                    intros.append("")
                s["custom_intros"] = intros
            if isinstance(body.get("rss_feeds"), list):
                cleaned = []
                for rf in body["rss_feeds"][:10]:
                    if isinstance(rf, dict) and str(rf.get("url", "")).strip().startswith(("http://", "https://")):
                        cleaned.append({
                            "name": str(rf.get("name", "RSS")).strip()[:48] or "RSS",
                            "url": str(rf["url"]).strip()[:300],
                        })
                if cleaned:
                    s["rss_feeds"] = cleaned
            if "ical_url" in body:
                url_v = str(body.get("ical_url") or "").strip()
                if not url_v or url_v.startswith(("http://", "https://")):
                    s["ical_url"] = url_v[:400]
            if isinstance(body.get("periodic_tasks"), list):
                pts = []
                for pt in body["periodic_tasks"][:12]:
                    if not isinstance(pt, dict):
                        continue
                    tm = str(pt.get("time", "08:30")).strip()
                    if not re.match(r"^\d{2}:\d{2}$", tm):
                        tm = "08:30"
                    pts.append({
                        "id": _clean_slug(pt.get("id") or pt.get("label") or tm, "habit"),
                        "enabled": bool(pt.get("enabled", True)),
                        "time": tm,
                        "days": str(pt.get("days", "daily")) if pt.get("days") in ("daily", "weekdays", "weekends") else "daily",
                        "label": str(pt.get("label", "定時提醒")).strip()[:48] or "定時提醒",
                        "action": str(pt.get("action", "speak")) if pt.get("action") in ("speak", "weather", "news", "radio_taiso", "atom_pose") else "speak",
                        "text": str(pt.get("text", "")).strip()[:200],
                    })
                s["periodic_tasks"] = pts
            if isinstance(body.get("playlist"), list):
                pl = []
                for it in body["playlist"][:20]:
                    if isinstance(it, dict) and str(it.get("target", "")).strip():
                        pl.append({
                            "id": _clean_slug(it.get("id") or it.get("name"), "track"),
                            "name": str(it.get("name", "Track")).strip()[:64],
                            "type": "stream" if it.get("type") == "stream" else "factory",
                            "target": str(it["target"]).strip()[:300],
                        })
                s["playlist"] = pl
            if isinstance(body.get("servo_trims"), dict):
                trims = {}
                for jname, val in body["servo_trims"].items():
                    if jname in self.studio.joint_by_name:
                        try:
                            trims[jname] = max(-10.0, min(10.0, round(float(val), 1)))
                        except Exception:
                            pass
                s["servo_trims"] = trims

            self.save_settings()
        return self.get_overview()

    def configure_mail(self, body, env_saver):
        updates = {}
        proto = str(body.get("protocol") or self.mail_protocol or "imap").strip().lower()
        if proto not in ("imap", "pop3"):
            proto = "imap"
        self.mail_protocol = proto
        updates["ATOM_MAIL_PROTOCOL"] = proto
        if "host" in body:
            self.mail_host = str(body.get("host") or "").strip()
            updates["ATOM_MAIL_HOST"] = self.mail_host
        if "port" in body and str(body.get("port") or "").strip():
            try:
                self.mail_port = int(body["port"])
            except Exception:
                self.mail_port = 993 if proto == "imap" else 995
            updates["ATOM_MAIL_PORT"] = str(self.mail_port)
        if "user" in body:
            self.mail_user = str(body.get("user") or "").strip()
            updates["ATOM_MAIL_USER"] = self.mail_user
        if body.get("password") is not None and str(body.get("password")).strip():
            self.mail_pass = str(body["password"]).strip()
            updates["ATOM_MAIL_PASS"] = self.mail_pass
        if env_saver and updates:
            env_saver(self.studio.env_path, updates)
        return self.get_overview()["info"]

    # ---- 2. Friends, Intimacy, Messages & Happy Birthday (ともだち・伝言) ----

    def save_friend(self, body):
        with self._lock:
            name = str(body.get("name", "")).strip()
            if not name:
                raise ValueError("Friend name is required")
            fid = str(body.get("id", "")).strip()
            existing = None
            for f in self.friends:
                if fid and f["id"] == fid:
                    existing = f
                    break
            if not existing and len(self.friends) >= 12:
                raise ValueError("Maximum 12 friends supported (like original ATOM)")
            bday = str(body.get("birthday", "")).strip()
            if bday and not re.match(r"^\d{2}-\d{2}$", bday):
                m = re.search(r"(\d{1,2})\D+(\d{1,2})", bday)
                if m:
                    bday = "{0:02d}-{1:02d}".format(int(m.group(1)), int(m.group(2)))
                else:
                    bday = ""
            if existing:
                existing["name"] = name[:32]
                existing["nickname"] = str(body.get("nickname", existing.get("nickname", name))).strip()[:32] or name[:32]
                existing["birthday"] = bday
                existing["gender"] = str(body.get("gender", existing.get("gender", ""))).strip()[:16]
                existing["likes"] = str(body.get("likes", existing.get("likes", ""))).strip()[:200]
                if "intimacy" in body and body["intimacy"] is not None:
                    existing["intimacy"] = max(1, min(100, int(body["intimacy"])))
                if body.get("capture_photo"):
                    existing["photo"] = self._capture_friend_photo(existing["id"])
                item = existing
            else:
                new_id = _clean_slug(name, "friend")
                used_ids = set(x["id"] for x in self.friends)
                if new_id in used_ids:
                    new_id = "{0}_{1}".format(new_id, len(self.friends) + 1)
                item = {
                    "id": new_id,
                    "name": name[:32],
                    "nickname": str(body.get("nickname", "")).strip()[:32] or name[:32],
                    "birthday": bday,
                    "gender": str(body.get("gender", "")).strip()[:16],
                    "likes": str(body.get("likes", "")).strip()[:200],
                    "intimacy": max(1, min(100, int(body.get("intimacy", 25)))),
                    "photo": self._capture_friend_photo(new_id) if body.get("capture_photo") else "",
                    "created_at": _hk_now().strftime("%Y-%m-%d"),
                }
                self.friends.append(item)
            self._save_json(self.friends_path, self.friends)
            return item

    def _capture_friend_photo(self, fid):
        try:
            jpg = self.studio.capture_jpeg()
            fname = "friend_{0}_{1}.jpg".format(fid, int(time.time()))
            fpath = os.path.join(self.friends_photo_dir, fname)
            with open(fpath, "wb") as f:
                f.write(jpg)
            return "/api/skills/friend-photo/" + fname
        except Exception:
            return ""

    def delete_friend(self, fid):
        with self._lock:
            before = len(self.friends)
            self.friends = [f for f in self.friends if f["id"] != fid]
            if len(self.friends) == before:
                return False
            self._save_json(self.friends_path, self.friends)
            return True

    def bump_friend_intimacy(self, name_or_id, delta=3):
        with self._lock:
            low = (name_or_id or "").strip().lower()
            for f in self.friends:
                if f["id"].lower() == low or f["name"].lower() == low or f.get("nickname", "").lower() == low:
                    f["intimacy"] = max(1, min(100, int(f.get("intimacy", 20)) + delta))
                    self._save_json(self.friends_path, self.friends)
                    return f
        return None

    def find_friend_in_text(self, text):
        low = (text or "").lower()
        for f in self.friends:
            for k in (f.get("nickname"), f.get("name")):
                if k and k.lower() in low:
                    return f
        return None

    def leave_message(self, to_name, content, from_name="朋友"):
        to_clean = str(to_name or "大家").strip()[:32] or "大家"
        body_clean = str(content or "").strip()[:300]
        if not body_clean:
            raise ValueError("Message content is empty")
        with self._lock:
            msg = {
                "id": "msg_{0}".format(int(time.time() * 1000)),
                "to": to_clean,
                "from": str(from_name or "朋友").strip()[:32] or "朋友",
                "text": body_clean,
                "created_at": _hk_now().strftime("%Y-%m-%d %H:%M"),
                "read": False,
            }
            self.messages.insert(0, msg)
            self.messages = self.messages[:40]
            self._save_json(self.messages_path, self.messages)
        reply = "收到！我已經幫你記低留畀{0}嘅口訊：「{1}」。佢一問我，我就會幫你傳話！".format(to_clean, body_clean)
        tts = self._say(reply, expression="happy", eye_preset="cyan", motion_id="nod_yes")
        return {"message": msg, "reply_yue": reply, "tts": tts}

    def read_messages(self, for_name=None, mark_read=True):
        with self._lock:
            target = (for_name or "").strip().lower()
            matched = []
            for m in self.messages:
                if target:
                    if target in m.get("to", "").lower() or m.get("to", "") == "大家":
                        if not m.get("read"):
                            matched.append(m)
                else:
                    if not m.get("read"):
                        matched.append(m)
            if not matched:
                reply = "目前未有{0}嘅新口訊呀！你可以同我講「幫我留口訊畀邊個」嚟留言㗎！".format(for_name or "未讀")
                tts = self._say(reply, expression="neutral", eye_preset="cyan")
                return {"messages": [], "reply_yue": reply, "tts": tts}
            parts = []
            for idx, m in enumerate(matched[:5], 1):
                parts.append("第{0}個，{1}留畀{2}話：{3}".format(idx, m.get("from", "朋友"), m.get("to", "你"), m.get("text", "")))
                if mark_read:
                    m["read"] = True
            if mark_read:
                self._save_json(self.messages_path, self.messages)
            reply = "你有{0}個新口訊！".format(len(matched)) + "。".join(parts) + "。"
            tts = self._say(reply, expression="happy", eye_preset="yellow", motion_id="wave_hello")
            return {"messages": matched[:5], "reply_yue": reply, "tts": tts}

    def delete_message(self, mid):
        with self._lock:
            before = len(self.messages)
            self.messages = [m for m in self.messages if m["id"] != mid]
            if len(self.messages) == before:
                return False
            self._save_json(self.messages_path, self.messages)
            return True

    def sing_happy_birthday(self, name=None):
        who = (name or "").strip()
        if not who:
            today_md = _hk_now().strftime("%m-%d")
            for f in self.friends:
                if f.get("birthday") == today_md:
                    who = f.get("nickname") or f.get("name")
                    break
        if not who:
            who = "壽星公"
        else:
            self.bump_friend_intimacy(who, delta=5)
        reply = (
            "祝你生日快樂！祝你生日快樂！祝親愛嘅{0}生日快樂！祝你生日快樂！"
            "Happy Birthday to you! Happy Birthday dear {0}! 祝你日日開心、身體健康、心想事成呀！"
        ).format(who)
        tts = self._say(reply, expression="excited", eye_preset="pink", eye_mode="rainbow", motion_id="celebrate")
        return {"name": who, "reply_yue": reply, "tts": tts}

    # ---- 3. Classic Special Skills (アトムポーズ / 天氣 / 新聞 / 占卜 / 影相 / 估年齡) ----

    def do_atom_pose(self):
        st = self.studio
        if not st.estop_active:
            try:
                st.set_eye_light(preset="cyan", on=True, mode="blink")
                st.interpolate_to(ATOM_POSE_JOINTS, duration_ms=900)
            except Exception:
                pass
        reply = "十萬馬力！小飛俠阿童木，準備起飛！呢個原裝阿童木甫士係咪好有型呢？"
        tts = self._say(reply, expression="excited", eye_preset="cyan", eye_mode="blink")
        return {"reply_yue": reply, "tts": tts}

    def get_live_weather(self, city=None):
        target_city = (city or self.settings.get("home_city") or "香港").strip()
        district = (self.settings.get("home_district") or "").strip()
        is_hk = any(k in target_city.lower() for k in ("香港", "hong kong", "hk", "九龍", "新界", "港島"))

        if is_hk:
            try:
                rhr = json.loads(_http_get_bytes(
                    "https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=rhrread&lang=tc",
                    timeout=8,
                ).decode("utf-8", "replace"))
                flw = json.loads(_http_get_bytes(
                    "https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=flw&lang=tc",
                    timeout=8,
                ).decode("utf-8", "replace"))

                temps = (rhr.get("temperature") or {}).get("data") or []
                picked_temp = None
                picked_place = "香港天文台"
                for item in temps:
                    pl = str(item.get("place", ""))
                    if district and district in pl:
                        picked_temp = item.get("value")
                        picked_place = pl
                        break
                if picked_temp is None:
                    for item in temps:
                        if "香港天文台" in str(item.get("place", "")):
                            picked_temp = item.get("value")
                            picked_place = "香港天文台"
                            break
                if picked_temp is None and temps:
                    picked_temp = temps[0].get("value")
                    picked_place = temps[0].get("place", "香港")

                hum_list = (rhr.get("humidity") or {}).get("data") or []
                hum_val = hum_list[0].get("value") if hum_list else None
                warnings = rhr.get("warningMessage") or []
                forecast_desc = str(flw.get("forecastDesc") or flw.get("generalSituation") or "").strip()
                outlook = str(flw.get("outlook") or "").strip()

                eye = "cyan"
                if warnings:
                    eye = "orange"
                elif any(w in forecast_desc for w in ("雨", "雷", "驟雨")):
                    eye = "blue"
                elif any(w in forecast_desc for w in ("晴", "陽光")):
                    eye = "yellow"

                parts = ["香港實時天氣報告：{0}現時氣溫大約{1}度".format(picked_place, picked_temp)]
                if hum_val is not None:
                    parts.append("相對濕度{0}%".format(hum_val))
                if forecast_desc:
                    parts.append("預測：" + forecast_desc[:90])
                elif outlook:
                    parts.append("展望：" + outlook[:80])
                if warnings and isinstance(warnings, list):
                    w0 = str(warnings[0]).strip()
                    if w0:
                        parts.append("特別提醒：" + w0[:60])
                reply = "，".join(parts) + "。"
                tts = self._say(reply, expression="happy", eye_preset=eye, motion_id="nod_yes")
                return {
                    "source": "HKO",
                    "place": picked_place,
                    "temp_c": picked_temp,
                    "humidity": hum_val,
                    "forecast": forecast_desc,
                    "warnings": warnings if isinstance(warnings, list) else [],
                    "reply_yue": reply,
                    "tts": tts,
                }
            except Exception:
                pass

        # Fallback: wttr.in JSON for custom city or if HKO temporarily unreachable
        try:
            url = "https://wttr.in/{0}?format=j1".format(quote(target_city))
            data = json.loads(_http_get_bytes(url, timeout=8).decode("utf-8", "replace"))
            cc = (data.get("current_condition") or [{}])[0]
            temp_c = cc.get("temp_C", "?")
            feels = cc.get("FeelsLikeC", temp_c)
            hum = cc.get("humidity", "?")
            desc_list = cc.get("weatherDesc") or [{}]
            desc = desc_list[0].get("value", "")
            reply = "{0}而家氣溫係{1}度，體感大約{2}度，濕度{3}%，天氣狀況係{4}。出街記得留意天氣呀！".format(
                target_city, temp_c, feels, hum, desc
            )
            tts = self._say(reply, expression="happy", eye_preset="cyan", motion_id="nod_yes")
            return {"source": "wttr.in", "place": target_city, "temp_c": temp_c, "humidity": hum, "reply_yue": reply, "tts": tts}
        except Exception as exc:
            reply = "唔好意思，暫時連唔到天氣伺服器，請檢查下 Wi-Fi 再試下呀！"
            tts = self._say(reply, expression="neutral", eye_preset="orange")
            return {"error": str(exc), "reply_yue": reply, "tts": tts}

    def get_rss_news(self, max_items=4):
        feeds = self.settings.get("rss_feeds") or DEFAULT_RSS_FEEDS
        headlines = []
        used_source = ""
        for fd in feeds:
            url = str(fd.get("url", "")).strip()
            if not url:
                continue
            try:
                raw = _http_get_bytes(url, timeout=8)
                root = ET.fromstring(raw)
                items = root.findall(".//item")
                if not items:
                    items = root.findall(".//{http://www.w3.org/2005/Atom}entry")
                for it in items:
                    title_el = it.find("title")
                    if title_el is None:
                        title_el = it.find("{http://www.w3.org/2005/Atom}title")
                    t = (title_el.text or "").strip() if title_el is not None else ""
                    if t:
                        t = re.sub(r"\s+", " ", t)
                        headlines.append({"source": fd.get("name", "新聞"), "title": t})
                    if len(headlines) >= max_items:
                        break
                if headlines:
                    used_source = fd.get("name", "新聞")
                    break
            except Exception:
                continue

        if not headlines:
            reply = "唔好意思，暫時讀唔到新聞 RSS，請檢查網絡或者喺設定換一條 RSS 網址再試呀！"
            tts = self._say(reply, expression="neutral", eye_preset="orange")
            return {"headlines": [], "reply_yue": reply, "tts": tts}

        lines = ["以下係來自{0}嘅最新新聞頭條：".format(used_source)]
        for i, h in enumerate(headlines, 1):
            lines.append("第{0}則，{1}。".format(i, h["title"]))
        reply = "".join(lines) + "新聞播報完畢！"
        tts = self._say(reply, expression="happy", eye_preset="cyan", motion_id="nod_yes")
        return {"source": used_source, "headlines": headlines, "reply_yue": reply, "tts": tts}

    def daily_horoscope(self, zodiac_query=None):
        chosen = None
        if zodiac_query:
            low = str(zodiac_query).lower()
            for z in ZODIAC_SIGNS:
                if z["id"] == low or z["name"] in zodiac_query or any(a in low for a in z["aliases"]):
                    chosen = z
                    break
        if not chosen:
            chosen = random.choice(ZODIAC_SIGNS)
        today_s = _hk_now().strftime("%Y-%m-%d")
        seed = hashlib.md5("{0}|{1}".format(today_s, chosen["id"]).encode("utf-8")).hexdigest()
        val = int(seed[:8], 16)
        overall = (val % 5) + 1
        love = ((val >> 3) % 5) + 1
        work = ((val >> 6) % 5) + 1
        c_name, c_preset, c_hex = LUCKY_COLORS[(val >> 9) % len(LUCKY_COLORS)]
        item = LUCKY_ITEMS[(val >> 13) % len(LUCKY_ITEMS)]
        advice = FORTUNE_ADVICE[(val >> 17) % len(FORTUNE_ADVICE)]

        reply = (
            "{0}今日運程占卜！綜合運勢{1}粒星，愛情運{2}粒星，事業學業運{3}粒星。"
            "今日幸運顏色係{4}，我已經幫你將我對眼燈轉咗做{4}啦！幸運小物係{5}。{6}"
        ).format(chosen["name"], overall, love, work, c_name, item, advice)
        tts = self._say(reply, expression="excited", eye_preset=c_preset, motion_id="celebrate")
        return {
            "zodiac": chosen["name"],
            "date": today_s,
            "overall": overall,
            "love": love,
            "work": work,
            "lucky_color": c_name,
            "lucky_hex": c_hex,
            "lucky_item": item,
            "advice": advice,
            "reply_yue": reply,
            "tts": tts,
        }

    def take_photo_with_countdown(self, send_alerts=False):
        st = self.studio
        st.set_eye_light(preset="yellow", on=True, mode="blink")
        self._say("好呀！擺好靚仔靚女甫士，準備影相啦！三、二、一、笑一笑！", expression="excited")
        time.sleep(2.4)
        st.set_eye_light(preset="white", on=True, mode="solid")
        jpg = st.capture_jpeg()
        ev = st.save_snapshot(reason="voice_photo", summary_yue="小飛俠倒數影相留念")
        time.sleep(0.35)
        st.set_eye_light(preset="cyan", on=True, mode="solid")
        alert_res = {}
        if send_alerts:
            alert_res = st.dispatch_motion_alerts(jpg, "📸 小飛俠幫你影咗張靚相！", reason="voice_photo")
            reply = "咔嚓！影好啦！張相已經存咗檔，仲幫你傳送咗出去呀！"
        else:
            reply = "咔嚓！影好啦！張相已經存喺家居監控相簿裡面，隨時可以喺工作台睇返呀！"
        tts = self._say(reply, expression="happy", eye_preset="green", motion_id="nod_yes")
        return {"event": ev, "alerts": alert_res, "reply_yue": reply, "tts": tts}

    def guess_age_game(self):
        st = self.studio
        self._say("好呀！嚟玩估年齡遊戲！請望住我額頭個鏡頭笑一笑，等我掃描下先！", expression="excited", eye_preset="purple", eye_mode="blink")
        time.sleep(1.5)
        prompt = (
            "你係可愛嘅小飛俠機械人，正同鏡頭前嘅朋友玩「估年齡遊戲」(年齢当てゲーム)。"
            "如果畫面見到人，請用輕鬆、幽默、讚美兼有禮貌嘅香港廣東話估下對方大約幾多歲（可以估後生少少氹對方開心！），"
            "再加一句暖心讚美（限 2 句）。如果鏡頭前未見到人，就搞笑提佢企近啲望鏡頭再試。"
        )
        res = st.analyze_scene_vision(question_yue=prompt)
        return res

    # ---- 4. Classic Interactive Games (猜謎語 / 詞語接龍 / 旗上げ遊戲 / 問答遊戲) ----

    def _public_game_state(self):
        if not self.active_game:
            return None
        g = dict(self.active_game)
        # Don't leak riddle answer before reveal
        if g.get("type") == "riddle":
            g.pop("keys", None)
            g.pop("answer", None)
        return g

    def start_riddle(self):
        r = random.choice(RIDDLE_BANK)
        self.active_game = {
            "type": "riddle",
            "question": r["q"],
            "hint": r["hint"],
            "answer": r["a"],
            "keys": list(r["keys"]),
        }
        reply = "小飛俠猜謎語時間！聽好題目啦：{0} 你可以直接講答案，或者叫我「畀個貼士」或者「開估」呀！".format(r["q"])
        tts = self._say(reply, expression="excited", eye_preset="yellow", motion_id="wave_hello")
        return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

    def start_word_chain(self):
        first = random.choice(["香港", "阿童木", "太陽", "開心", "水果", "音樂", "彩虹", "朋友"])
        self.active_game = {
            "type": "word_chain",
            "last_word": first,
            "used": [first],
            "score": 0,
        }
        reply = "嚟玩廣東話詞語接龍啦！我出先：「{0}」！請接一個用「{1}」字開頭嘅詞語，想結束就講「唔玩啦」！".format(first, first[-1])
        tts = self._say(reply, expression="excited", eye_preset="cyan", motion_id="wave_hello")
        return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

    def start_quiz(self, category="hk_geo"):
        cat = category if category in QUIZ_BANKS else "hk_geo"
        bank = QUIZ_BANKS[cat]
        qs = list(bank["questions"])
        random.shuffle(qs)
        qs = qs[:5]
        self.active_game = {
            "type": "quiz",
            "category": cat,
            "title": bank["title"],
            "questions": qs,
            "index": 0,
            "score": 0,
        }
        q0 = qs[0]
        reply = "{0}開始，總共有 5 條題目！第 1 題：{1} A：{2}；B：{3}；C：{4}。請揀 A、B 定 C！".format(
            bank["title"], q0["q"], q0["choices"][0], q0["choices"][1], q0["choices"][2]
        )
        tts = self._say(reply, expression="excited", eye_preset="cyan", motion_id="wave_hello")
        return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

    def stop_game(self):
        self.active_game = None
        self._flag_stop.set()
        self._story_stop.set()
        reply = "好呀，遊戲或者故事已經完結啦！下次再一齊玩過！"
        tts = self._say(reply, expression="neutral", eye_preset="cyan")
        return {"reply_yue": reply, "tts": tts}

    def handle_game_input(self, text):
        """If an interactive game is active, handle the user's answer/turn cleanly."""
        g = self.active_game
        if not g:
            return None
        raw = (text or "").strip()
        low = raw.lower()
        if any(w in low for w in ("唔玩", "結束遊戲", "退出遊戲", "停玩", "quit", "exit")):
            return self.stop_game()

        gtype = g.get("type")

        if gtype == "riddle":
            if any(w in low for w in ("貼士", "提示", "hint")):
                reply = "貼士嚟啦：{0}".format(g["hint"])
                tts = self._say(reply, expression="thinking", eye_preset="purple")
                return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}
            if any(w in low for w in ("開估", "唔識", "投降", "答案", "揭曉")):
                ans = g["answer"]
                self.active_game = None
                reply = "開估啦！正確答案係：{0} 想再玩一題就話「再猜謎語」啦！".format(ans)
                tts = self._say(reply, expression="happy", eye_preset="orange", motion_id="nod_yes")
                return {"game": None, "reply_yue": reply, "tts": tts}
            if any(k.lower() in low for k in g.get("keys", [])):
                ans = g["answer"]
                self.active_game = None
                reply = "答啱咗！你好醒呀！答案就係{0} 掌聲鼓勵！".format(ans)
                tts = self._say(reply, expression="excited", eye_preset="green", eye_mode="rainbow", motion_id="celebrate")
                return {"game": None, "reply_yue": reply, "tts": tts}
            reply = "仲差少少呀，再估下啦！你可以講「畀個貼士」或者「開估」㗎！"
            tts = self._say(reply, expression="thinking", eye_preset="yellow", motion_id="shake_no")
            return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

        if gtype == "word_chain":
            clean = re.sub(r"[\s,，。！？!?.、~～「」『』]+", "", raw)
            need_ch = g["last_word"][-1]
            if len(clean) < 2:
                reply = "請講一個至少兩個字、用「{0}」字開頭嘅詞語呀！".format(need_ch)
                tts = self._say(reply, expression="thinking", eye_preset="yellow")
                return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}
            if clean[0] != need_ch:
                reply = "哎呀！「{0}」唔係用「{1}」字開頭呀，試多一次啦！".format(clean, need_ch)
                tts = self._say(reply, expression="thinking", eye_preset="orange", motion_id="shake_no")
                return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}
            if clean in g["used"]:
                reply = "「{0}」之前講過啦，諗過第二個啦！".format(clean)
                tts = self._say(reply, expression="thinking", eye_preset="orange")
                return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}
            g["used"].append(clean)
            g["score"] += 1
            if g["score"] > int(self.games_persist.get("word_chain_best", 0)):
                self.games_persist["word_chain_best"] = g["score"]
                self._save_json(self.games_path, self.games_persist)

            last_ch = clean[-1]
            candidates = [w for w in WORD_CHAIN_DICT if w.startswith(last_ch) and w not in g["used"]]
            if not candidates:
                score = g["score"]
                self.active_game = None
                reply = "嘩！你個「{0}」難倒小飛俠啦！你贏咗，今局連贏 {1} 回合，最高紀錄係 {2} 回合！好勁呀！".format(
                    clean, score, self.games_persist.get("word_chain_best", score)
                )
                tts = self._say(reply, expression="excited", eye_preset="green", eye_mode="rainbow", motion_id="celebrate")
                return {"game": None, "reply_yue": reply, "tts": tts}
            bot_word = random.choice(candidates)
            g["used"].append(bot_word)
            g["last_word"] = bot_word
            reply = "好波！我接「{0}」！到你啦，請接用「{1}」字開頭嘅詞語！（已連中 {2} 題）".format(bot_word, bot_word[-1], g["score"])
            tts = self._say(reply, expression="happy", eye_preset="cyan", motion_id="nod_yes")
            return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

        if gtype == "quiz":
            qs = g["questions"]
            idx = g["index"]
            cur_q = qs[idx]
            pick = None
            if any(k in low for k in ("a", "一", "1", "第一個")) or cur_q["choices"][0].lower() in low:
                pick = 0
            elif any(k in low for k in ("b", "二", "2", "第二個")) or cur_q["choices"][1].lower() in low:
                pick = 1
            elif any(k in low for k in ("c", "三", "3", "第三個")) or cur_q["choices"][2].lower() in low:
                pick = 2
            if pick is None:
                reply = "請答 A、B 定 C 呀！"
                tts = self._say(reply, expression="thinking", eye_preset="yellow")
                return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

            correct = (pick == cur_q["ans"])
            if correct:
                g["score"] += 1
                fb = "答啱咗！{0}".format(cur_q["explain"])
                eye = "green"
                mot = "nod_yes"
            else:
                ans_lbl = ["A", "B", "C"][cur_q["ans"]]
                fb = "可惜差少少！正確答案係 {0}：{1}。{2}".format(ans_lbl, cur_q["choices"][cur_q["ans"]], cur_q["explain"])
                eye = "orange"
                mot = "shake_no"

            g["index"] += 1
            if g["index"] >= len(qs):
                sc = g["score"]
                if sc > int(self.games_persist.get("quiz_best", 0)):
                    self.games_persist["quiz_best"] = sc
                    self._save_json(self.games_path, self.games_persist)
                self.active_game = None
                reply = "{0} 全部 5 題完成！你總共答啱 {1} 題！{2}".format(
                    fb, sc, "滿分天才呀！" if sc == 5 else ("表現好出色！" if sc >= 3 else "下次再挑戰過啦！")
                )
                tts = self._say(reply, expression="excited", eye_preset="pink" if sc >= 3 else "cyan", eye_mode="rainbow" if sc >= 4 else "solid", motion_id="celebrate" if sc >= 3 else "nod_yes")
                return {"game": None, "reply_yue": reply, "tts": tts}

            nq = qs[g["index"]]
            reply = "{0} 下一題，第 {1} 題：{2} A：{3}；B：{4}；C：{5}。".format(
                fb, g["index"] + 1, nq["q"], nq["choices"][0], nq["choices"][1], nq["choices"][2]
            )
            tts = self._say(reply, expression="happy", eye_preset=eye, motion_id=mot)
            return {"game": self._public_game_state(), "reply_yue": reply, "tts": tts}

        return None

    def start_flag_game(self, level="normal"):
        """Kodansha ATOM Flag-Raising Game (旗上げゲーム: Easy/Normal/Hard) using physical arms + red/white eyes!"""
        lvl = level if level in ("easy", "normal", "hard") else "normal"
        self._flag_stop.set()
        time.sleep(0.1)
        self._flag_stop = threading.Event()
        stop_ev = self._flag_stop

        def _run_flags():
            st = self.studio
            delays = {"easy": 3.4, "normal": 2.4, "hard": 1.65}[lvl]
            lvl_yue = {"easy": "簡單", "normal": "標準", "hard": "困難"}[lvl]
            rounds = [
                ("紅旗舉起！", True, False, "red"),
                ("白旗舉起！", True, True, "white"),
                ("紅旗放低！", False, True, "white"),
                ("紅旗唔好舉，白旗放低！", False, False, "cyan"),
                ("紅旗舉起，白旗舉起！", True, True, "yellow"),
                ("白旗放低，紅旗唔好放低！", True, False, "red"),
                ("紅旗放低，白旗舉起！", False, True, "white"),
                ("兩隻旗一齊舉起！耶！", True, True, "green"),
            ]
            random.shuffle(rounds[:-1])
            self._say("小飛俠舉旗仔遊戲（{0}難度）開始！右手代表紅旗，左手代表白旗，跟住我口令做呀！".format(lvl_yue), expression="excited", eye_preset="cyan")
            time.sleep(3.5)
            for cmd_txt, r_up, l_up, eye in rounds:
                if stop_ev.is_set() or st.estop_active:
                    break
                pose = {
                    "r_shoulder_pitch": -135.0 if r_up else 10.0,
                    "r_elbow_pitch": 10.0 if r_up else 35.0,
                    "l_shoulder_pitch": -135.0 if l_up else 10.0,
                    "l_elbow_pitch": -10.0 if l_up else -35.0,
                    "head_yaw": -15.0 if (r_up and not l_up) else (15.0 if (l_up and not r_up) else 0.0),
                }
                self._say(cmd_txt, expression="excited", eye_preset=eye)
                try:
                    st.interpolate_to(pose, duration_ms=550)
                except Exception:
                    pass
                for _ in range(int(delays * 10)):
                    if stop_ev.is_set() or st.estop_active:
                        break
                    time.sleep(0.1)
            if not stop_ev.is_set() and not st.estop_active:
                try:
                    st.return_to_seated(duration_ms=700)
                except Exception:
                    pass
                self._say("舉旗仔遊戲完畢！你反應真係好快呀，叻仔叻女！", expression="happy", eye_preset="green", eye_mode="rainbow")

        threading.Thread(target=_run_flags, daemon=True).start()
        return {"ok": True, "level": lvl, "reply_yue": "小飛俠舉旗仔遊戲開始啦！跟住我雙手同口令做動作呀！"}

    # ---- 5. Cantonese Storybooks & 3 Classic Rakugo Tales (絵本・落語) ----

    def tell_story(self, story_id=None):
        sid = story_id if story_id in STORIES_AND_RAKUGO else random.choice(list(STORIES_AND_RAKUGO.keys()))
        story = STORIES_AND_RAKUGO[sid]
        self._story_stop.set()
        time.sleep(0.1)
        self._story_stop = threading.Event()
        stop_ev = self._story_stop

        def _narrate():
            st = self.studio
            for mot, eye, line in story["segments"]:
                if stop_ev.is_set() or st.estop_active:
                    break
                self._say(line, expression="happy", eye_preset=eye, motion_id=mot)
                # Wait approximately for Cantonese speech length (~4.5 chars/sec + pause)
                est_sec = max(3.2, min(14.0, len(line) / 4.3 + 1.4))
                for _ in range(int(est_sec * 10)):
                    if stop_ev.is_set() or st.estop_active:
                        break
                    time.sleep(0.1)

        threading.Thread(target=_narrate, daemon=True).start()
        return {"ok": True, "story_id": sid, "title": story["title"], "reply_yue": "好呀！而家為你講{0}，坐定定聽故仔啦！".format(story["title"])}

    # ---- 6. Schedule & iCal (.ics) Calendar Reader (スケジュールを伝える) ----

    def add_schedule_event(self, body):
        title = str(body.get("title", "")).strip()[:80]
        if not title:
            raise ValueError("Event title is required")
        date_s = str(body.get("date", "")).strip() or _hk_now().strftime("%Y-%m-%d")
        time_s = str(body.get("time", "")).strip() or "09:00"
        remind_min = max(0, min(180, int(body.get("remind_min", 15))))
        ev = {
            "id": "sch_{0}".format(int(time.time() * 1000)),
            "title": title,
            "date": date_s,
            "time": time_s,
            "remind_min": remind_min,
            "notes": str(body.get("notes", "")).strip()[:160],
        }
        with self._lock:
            self.schedule.append(ev)
            self.schedule.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
            self._save_json(self.schedule_path, self.schedule)
        return ev

    def delete_schedule_event(self, eid):
        with self._lock:
            before = len(self.schedule)
            self.schedule = [x for x in self.schedule if x["id"] != eid]
            if len(self.schedule) == before:
                return False
            self._save_json(self.schedule_path, self.schedule)
            return True

    def _fetch_ical_today(self, target_date_str):
        url = str(self.settings.get("ical_url", "")).strip()
        if not url:
            return []
        out = []
        try:
            raw = _http_get_bytes(url, timeout=8).decode("utf-8", "replace")
            unfolded = re.sub(r"\r?\n[ \t]", "", raw)
            compact_target = target_date_str.replace("-", "")
            for blk in unfolded.split("BEGIN:VEVENT")[1:]:
                end_i = blk.find("END:VEVENT")
                if end_i > 0:
                    blk = blk[:end_i]
                m_dt = re.search(r"DTSTART[^:]*:(\d{8})(?:T(\d{2})(\d{2}))?", blk)
                m_sum = re.search(r"SUMMARY[^:]*:([^\r\n]+)", blk)
                if m_dt and m_sum and m_dt.group(1) == compact_target:
                    tm = "{0}:{1}".format(m_dt.group(2), m_dt.group(3)) if m_dt.group(2) else "全日"
                    out.append({"title": m_sum.group(1).strip(), "date": target_date_str, "time": tm, "source": "ical"})
        except Exception:
            pass
        return out

    def read_schedule(self, day_offset=0):
        dt = _hk_now() + datetime.timedelta(days=int(day_offset))
        date_s = dt.strftime("%Y-%m-%d")
        day_lbl = "今日" if day_offset == 0 else ("聽日" if day_offset == 1 else date_s)
        local_evs = [x for x in self.schedule if x.get("date") == date_s]
        ical_evs = self._fetch_ical_today(date_s)
        all_evs = sorted(local_evs + ical_evs, key=lambda x: x.get("time", "99:99"))
        if not all_evs:
            reply = "{0}（{1}）暫時未有已登記嘅行程，可以輕鬆下啦！".format(day_lbl, date_s)
            tts = self._say(reply, expression="happy", eye_preset="cyan")
            return {"date": date_s, "events": [], "reply_yue": reply, "tts": tts}
        parts = ["{0}有{1}項行程：".format(day_lbl, len(all_evs))]
        for ev in all_evs[:6]:
            parts.append("{0}，{1}。".format(ev.get("time", ""), ev.get("title", "")))
        reply = "".join(parts)
        tts = self._say(reply, expression="happy", eye_preset="cyan", motion_id="nod_yes")
        return {"date": date_s, "events": all_evs, "reply_yue": reply, "tts": tts}

    # ---- 7. Email Inbox Reader (メールを伝える — stdlib IMAP4_SSL / POP3_SSL) ----

    def check_email_inbox(self, max_items=3):
        if not (self.mail_host and self.mail_user and self.mail_pass):
            reply = "你仲未喺「ATOM 原裝特技」設定收件電郵伺服器（IMAP/POP3），設定好之後我就可以幫你讀新電郵啦！"
            tts = self._say(reply, expression="neutral", eye_preset="orange")
            return {"configured": False, "emails": [], "reply_yue": reply, "tts": tts}

        items = []
        try:
            if self.mail_protocol == "pop3":
                pop = poplib.POP3_SSL(self.mail_host, self.mail_port, timeout=10, context=_ssl_ctx())
                pop.user(self.mail_user)
                pop.pass_(self.mail_pass)
                count = len(pop.list()[1])
                start = max(1, count - max_items + 1)
                for num in range(count, start - 1, -1):
                    resp, lines, _ = pop.top(num, 0)
                    msg = email.message_from_bytes(b"\r\n".join(lines))
                    items.append({
                        "from": _decode_mime_header(msg.get("From", ""))[:60],
                        "subject": _decode_mime_header(msg.get("Subject", "(無標題)"))[:90],
                        "date": str(msg.get("Date", ""))[:32],
                    })
                pop.quit()
            else:
                imap = imaplib.IMAP4_SSL(self.mail_host, self.mail_port, ssl_context=_ssl_ctx())
                imap.login(self.mail_user, self.mail_pass)
                imap.select("INBOX", readonly=True)
                typ, data = imap.search(None, "ALL")
                ids = (data[0] or b"").split() if typ == "OK" and data else []
                for uid in reversed(ids[-max_items:]):
                    typ2, mdata = imap.fetch(uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                    if typ2 == "OK" and mdata and isinstance(mdata[0], tuple):
                        msg = email.message_from_bytes(mdata[0][1])
                        items.append({
                            "from": _decode_mime_header(msg.get("From", ""))[:60],
                            "subject": _decode_mime_header(msg.get("Subject", "(無標題)"))[:90],
                            "date": str(msg.get("Date", ""))[:32],
                        })
                imap.logout()
        except Exception as exc:
            reply = "連線電郵信箱失敗，請檢查 IMAP 或 POP3 密碼同應用程式專用密碼呀！"
            tts = self._say(reply, expression="neutral", eye_preset="red")
            return {"configured": True, "error": str(exc), "emails": [], "reply_yue": reply, "tts": tts}

        if not items:
            reply = "你嘅收件箱目前冇任何電郵呀！"
            tts = self._say(reply, expression="happy", eye_preset="cyan")
            return {"configured": True, "emails": [], "reply_yue": reply, "tts": tts}

        parts = ["幫你睇咗最新{0}封電郵：".format(len(items))]
        for idx, em in enumerate(items, 1):
            sender = re.sub(r"<[^>]+>", "", em["from"]).strip() or em["from"]
            parts.append("第{0}封，來自{1}，標題係：{2}。".format(idx, sender[:24], em["subject"][:50]))
        reply = "".join(parts)
        tts = self._say(reply, expression="happy", eye_preset="cyan", motion_id="nod_yes")
        return {"configured": True, "emails": items, "reply_yue": reply, "tts": tts}

    # ---- 8. Custom Music / Stream Playlist (音楽をかける) ----

    def play_playlist_item(self, track_id=None):
        pl = self.settings.get("playlist") or []
        chosen = None
        if track_id:
            for t in pl:
                if t.get("id") == track_id:
                    chosen = t
                    break
        if not chosen and pl:
            chosen = pl[0]
        if not chosen:
            return self.studio.play_factory_music("song_atom_march")
        if chosen.get("type") == "factory":
            return self.studio.play_factory_music(chosen["target"])
        # Stream URL via gstreamer
        st = self.studio
        st.stop_factory_media()
        with st._media_lock:
            st._media_now = {"kind": "stream", "id": chosen["id"], "title": chosen["name"], "started_at": time.time()}
        st._spawn_gst_media(chosen["target"], with_video=False)
        st.broadcast("media", {"media": dict(st._media_now)})
        return {"ok": True, "track": chosen}

    # ---- 9. Custom Self-Introduction (自己紹介) & Poetry (百人一首 / 唐詩) ----

    def speak_custom_intro(self, idx=None):
        intros = [x for x in (self.settings.get("custom_intros") or []) if str(x).strip()]
        if not intros:
            text = "哈囉大家好！我係十萬馬力嘅{0}！請多多指教！".format(self.settings.get("atom_name", "小飛俠"))
        elif idx is not None and 0 <= int(idx) < len(intros):
            text = intros[int(idx)]
        else:
            text = random.choice(intros)
        tts = self._say(text, expression="happy", eye_preset="cyan", motion_id="wave_hello")
        return {"text": text, "reply_yue": text, "tts": tts}

    def recite_poetry(self, style="hyakunin"):
        st_name = str(style or "hyakunin").strip().lower()
        if st_name == "tang":
            p = random.choice(TANG_POEMS)
            reply = "小飛俠唐詩朗誦！{0}《{1}》：{2} {3}".format(p["author"], p["title"], p["lines"], p["note"])
            tts = self._say(reply, expression="happy", eye_preset="yellow", motion_id="bow_polite")
            return {"style": "tang", "poem": p, "reply_yue": reply, "tts": tts}
        p = random.choice(HYAKUNIN_ISSHU)
        reply = "小飛俠原裝《百人一首》時間！{0}".format(p["yue"])
        tts = self._say(reply, expression="happy", eye_preset="pink", motion_id="bow_polite")
        return {"style": "hyakunin", "poem": p, "reply_yue": reply, "tts": tts}

    def test_periodic_habit(self, idx=0):
        pts = list(self.settings.get("periodic_tasks") or [])
        if not pts or idx < 0 or idx >= len(pts):
            raise ValueError("Habit not found")
        pt = pts[idx]
        act = pt.get("action", "speak")
        if act == "weather":
            return self.get_live_weather()
        if act == "news":
            return self.get_rss_news()
        if act == "radio_taiso":
            self.studio.play_factory_dance("radio_taiso_orig")
            return {"reply_yue": "開始試播原裝廣播體操！"}
        if act == "atom_pose":
            return self.do_atom_pose()
        txt = pt.get("text") or pt.get("label") or "定時提醒時間到啦！"
        tts = self._say(txt, expression="happy", eye_preset="yellow", motion_id="wave_hello")
        return {"reply_yue": txt, "tts": tts}

    # ---- 9b. System Clock (時計設定), Power Off/Reboot (OFF設定) & Wi-Fi Manager (インターネット接続) ----

    def get_system_clock(self):
        now = _hk_now()
        return {
            "iso": now.strftime("%Y-%m-%d %H:%M:%S"),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M"),
            "timezone": "Asia/Hong_Kong (UTC+8)",
        }

    def set_clock_manual(self, date_str, time_str):
        d = str(date_str or "").strip()
        t = str(time_str or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d) or not re.match(r"^\d{2}:\d{2}(:\d{2})?$", t):
            raise ValueError("Invalid date/time format (expected YYYY-MM-DD and HH:MM)")
        if len(t) == 5:
            t += ":00"
        full = "{0} {1}".format(d, t)
        import subprocess
        try:
            subprocess.run(["/bin/date", "-s", full], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4)
        except Exception:
            pass
        reply = "好呀！已經幫你將小飛俠個時鐘校準到 {0} 啦！".format(full)
        tts = self._say(reply, expression="happy", eye_preset="white", motion_id="nod_yes")
        return {"clock": self.get_system_clock(), "reply_yue": reply, "tts": tts}

    def power_action(self, mode="shutdown"):
        m = str(mode or "shutdown").strip().lower()
        if m not in ("shutdown", "reboot"):
            raise ValueError("mode must be shutdown or reboot")
        msg = "晚安啦！小飛俠準備安全關機休息，聽日見呀！" if m == "shutdown" else "收到！小飛俠準備安全重新開機，一陣間見呀！"
        self._say(msg, expression="sleepy", eye_preset="off", motion_id="bow_polite")
        def _do_power():
            time.sleep(4.2)
            try:
                self.studio.stop_factory_media()
                if self.studio._hw_enabled:
                    self.studio.actuator.relax_all()
            except Exception:
                pass
            import subprocess
            cmd = ["/sbin/poweroff"] if m == "shutdown" else ["/sbin/reboot"]
            try:
                subprocess.Popen(cmd)
            except Exception:
                pass
        threading.Thread(target=_do_power, daemon=True).start()
        return {"ok": True, "mode": m, "reply_yue": msg}

    def _detect_wifi_iface(self):
        for cand in ("ra0", "wlan0", "wlan1"):
            if os.path.exists("/sys/class/net/" + cand):
                return cand
        return "ra0"

    def get_wifi_status(self):
        import subprocess
        ssid = ""
        ip = ""
        signal = ""
        iface = self._detect_wifi_iface()
        for cand in ("ra0", "wlan0", "wlan1"):
            try:
                r = subprocess.run(["/sbin/iwgetid", cand, "-r"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                s = (r.stdout or b"").decode("utf-8", "replace").strip()
                if s:
                    ssid = s
                    iface = cand
                    break
            except Exception:
                pass
        try:
            r_ip = subprocess.run(["/sbin/ifconfig", iface], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
            txt = (r_ip.stdout or b"").decode("utf-8", "replace")
            m_ip = re.search(r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", txt)
            if m_ip:
                ip = m_ip.group(1)
        except Exception:
            pass
        try:
            r_iw = subprocess.run(["/sbin/iwconfig", iface], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
            txt = (r_iw.stdout or b"").decode("utf-8", "replace")
            m_sig = re.search(r"(?:Signal level|Link Quality)[=:]\s*([^\s]+(?:\s*dBm)?)", txt)
            if m_sig:
                signal = m_sig.group(1)
        except Exception:
            pass
        connected = bool(ssid and ip and not ip.startswith("127.") and not ip.startswith("169.254."))
        return {
            "connected": connected,
            "interface": iface,
            "ssid": ssid or "(offline / simulator)",
            "raw_ssid": ssid,
            "ip": ip or "127.0.0.1",
            "raw_ip": ip if connected else "",
            "port": 8080,
            "url": ("http://{0}:8080".format(ip) if connected else ""),
            "signal": signal,
        }

    @staticmethod
    def _unescape_ssid(raw):
        s = str(raw or "").strip()
        if not s or "\\x" not in s:
            return s
        try:
            b = re.sub(
                r"\\x([0-9a-fA-F]{2})",
                lambda m: chr(int(m.group(1), 16)),
                s,
            ).encode("latin1")
            return b.decode("utf-8", "replace").strip()
        except Exception:
            return s

    def scan_wifi_networks(self):
        import subprocess
        found = {}
        iface = self._detect_wifi_iface()
        candidates = [iface] + [c for c in ("ra0", "wlan0", "wlan1") if c != iface]
        for cand in candidates:
            if not os.path.exists("/sys/class/net/" + cand):
                continue
            try:
                subprocess.run(["/sbin/ifconfig", cand, "up"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
            except Exception:
                pass
            try:
                r = subprocess.run(["/sbin/iwlist", cand, "scan"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=9)
                txt = (r.stdout or b"").decode("utf-8", "replace")
                cells = re.split(r"Cell \d+\s*-\s*", txt)
                for cell in cells[1:]:
                    m_ess = re.search(r'ESSID:"([^"]+)"', cell)
                    if not m_ess:
                        continue
                    raw_name = m_ess.group(1).strip()
                    if not raw_name or raw_name.startswith("\\x00"):
                        continue
                    name = self._unescape_ssid(raw_name)
                    if not name:
                        continue
                    secured = ("Encryption key:on" in cell) or ("WPA" in cell) or ("IEEE 802.11i" in cell)
                    sig = 50
                    m_q = re.search(r"Quality[=:](\d+)/(\d+)", cell)
                    if m_q:
                        try:
                            sig = int(round(float(m_q.group(1)) * 100.0 / max(1.0, float(m_q.group(2)))))
                        except Exception:
                            sig = 50
                    else:
                        m_dbm = re.search(r"Signal level[=:](-\d+)", cell)
                        if m_dbm:
                            dbm = int(m_dbm.group(1))
                            sig = max(5, min(100, (dbm + 100) * 2))
                    prev = found.get(name)
                    if prev is None or sig > prev["signal"]:
                        found[name] = {"ssid": name, "secured": bool(secured), "signal": sig}
                if found:
                    break
            except Exception:
                pass
            # Fallback to wpa_cli scan_results
            try:
                subprocess.run(["/usr/sbin/wpa_cli", "-i", cand, "scan"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                time.sleep(1.5)
                r2 = subprocess.run(["/usr/sbin/wpa_cli", "-i", cand, "scan_results"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4)
                for line in (r2.stdout or b"").decode("utf-8", "replace").splitlines()[1:]:
                    cols = line.split("\t")
                    if len(cols) >= 5:
                        raw_name = cols[4].strip()
                        if not raw_name or raw_name.startswith("\\x00"):
                            continue
                        name = self._unescape_ssid(raw_name)
                        if not name:
                            continue
                        flags = cols[3]
                        secured = ("WPA" in flags) or ("WEP" in flags)
                        try:
                            dbm = int(cols[2])
                            sig = max(5, min(100, (dbm + 100) * 2))
                        except Exception:
                            sig = 50
                        prev = found.get(name)
                        if prev is None or sig > prev["signal"]:
                            found[name] = {"ssid": name, "secured": bool(secured), "signal": sig}
                if found:
                    break
            except Exception:
                pass
        details = sorted(found.values(), key=lambda x: (-x["signal"], x["ssid"].lower()))[:25]
        return {"networks": [d["ssid"] for d in details], "details": details}

    def clear_wifi_networks(self):
        """Remove all saved Wi-Fi networks from wpa_supplicant configs (Factory Reset)."""
        header = (
            "ctrl_interface=/var/run/wpa_supplicant\n"
            "ctrl_interface_group=0\n"
            "update_config=1\n"
        )
        cleared = []
        for conf in ("/etc/wpa_supplicant/wpa_supplicant.conf", "/etc/wpa_supplicant.conf"):
            if os.path.exists(conf):
                try:
                    with open(conf, "w", encoding="utf-8") as f:
                        f.write(header)
                    os.chmod(conf, 0o600)
                    cleared.append(conf)
                except Exception:
                    pass
        return cleared

    def save_wifi_network(self, ssid, psk):
        s_clean = str(ssid or "").strip()
        p_clean = str(psk or "").strip()
        if not s_clean:
            raise ValueError("Wi-Fi SSID is required")
        if any(c in s_clean for c in ('"', "\n", "\r")) or any(c in p_clean for c in ('"', "\n", "\r")):
            raise ValueError("Invalid characters in SSID or password")
        header = (
            "ctrl_interface=/var/run/wpa_supplicant\n"
            "ctrl_interface_group=0\n"
            "update_config=1\n"
        )
        block = (
            '\nnetwork={\n'
            '    ssid="' + s_clean + '"\n'
            + ('    psk="' + p_clean + '"\n    key_mgmt=WPA-PSK\n' if p_clean else '    key_mgmt=NONE\n')
            + '}\n'
        )
        updated = []
        for conf in ("/etc/wpa_supplicant/wpa_supplicant.conf", "/etc/wpa_supplicant.conf"):
            try:
                cur = header
                if os.path.exists(conf):
                    cur = open(conf, "r", encoding="utf-8", errors="replace").read()
                    if "ctrl_interface=" not in cur:
                        cur = header + "\n" + cur
                    cur = re.sub(r'\n?network\s*=\s*\{[^}]*ssid="' + re.escape(s_clean) + r'"[^}]*\}\s*', "\n", cur)
                with open(conf, "w", encoding="utf-8") as f:
                    f.write(cur.rstrip() + "\n" + block)
                try:
                    os.chmod(conf, 0o600)
                except Exception:
                    pass
                updated.append(conf)
            except Exception:
                pass
        reply = "已將 2.4G Wi-Fi「{0}」儲存落小飛俠設定檔！下次重啟就會自動連線，唔使拆記憶卡啦！".format(s_clean)
        tts = self._say(reply, expression="happy", eye_preset="white", motion_id="nod_yes")
        return {"ok": True, "ssid": s_clean, "updated_files": updated, "reply_yue": reply, "tts": tts}

    def connect_wifi_now(self, ssid, psk=""):
        """Save Wi-Fi credentials, associate immediately via wpa_supplicant + udhcpc, and return new IP."""
        import subprocess
        s_clean = str(ssid or "").strip()
        p_clean = str(psk or "").strip()
        if not s_clean:
            raise ValueError("Wi-Fi SSID is required")
        if p_clean and len(p_clean) < 8:
            raise ValueError("WPA-PSK password must be at least 8 characters")
        if any(c in s_clean for c in ('"', "\n", "\r")) or any(c in p_clean for c in ('"', "\n", "\r")):
            raise ValueError("Invalid characters in SSID or password")

        # Write clean single-network wpa_supplicant.conf so ATOM connects directly to chosen SSID
        content = (
            "ctrl_interface=/var/run/wpa_supplicant\n"
            "ctrl_interface_group=0\n"
            "update_config=1\n\n"
            "network={\n"
            '    ssid="' + s_clean + '"\n'
            + ('    psk="' + p_clean + '"\n    key_mgmt=WPA-PSK\n' if p_clean else '    key_mgmt=NONE\n')
            + "}\n"
        )
        for conf in ("/etc/wpa_supplicant/wpa_supplicant.conf", "/etc/wpa_supplicant.conf"):
            try:
                with open(conf, "w", encoding="utf-8") as f:
                    f.write(content)
                os.chmod(conf, 0o600)
            except Exception:
                pass

        iface = self._detect_wifi_iface()
        try:
            subprocess.run(["/sbin/ifconfig", iface, "up"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        except Exception:
            pass

        # Reconfigure running wpa_supplicant or launch it cleanly
        reconf_ok = False
        try:
            r = subprocess.run(["/usr/sbin/wpa_cli", "-i", iface, "reconfigure"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4)
            if r.returncode == 0 and b"OK" in (r.stdout or b""):
                reconf_ok = True
                subprocess.run(["/usr/sbin/wpa_cli", "-i", iface, "reconnect"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        except Exception:
            pass

        if not reconf_ok:
            try:
                subprocess.run(["killall", "wpa_supplicant"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
                time.sleep(0.4)
                subprocess.Popen(
                    ["/usr/sbin/wpa_supplicant", "-B", "-P", "/var/run/wpa_supplicant.{0}.pid".format(iface),
                     "-i", iface, "-c", "/etc/wpa_supplicant/wpa_supplicant.conf", "-D", "wext"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass

        # Wait up to 12s for Wi-Fi association
        associated = False
        t0 = time.time()
        while time.time() - t0 < 12.0:
            st = self.get_wifi_status()
            if st.get("raw_ssid") == s_clean:
                associated = True
                break
            time.sleep(0.8)

        # Trigger DHCP lease renewal (try udhcpc first, then ATOM's native dhclient)
        try:
            subprocess.run(["/sbin/udhcpc", "-i", iface, "-n", "-q", "-t", "5", "-T", "2"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=14)
        except Exception:
            pass
        if not self.get_wifi_status().get("connected"):
            try:
                subprocess.run(["/sbin/dhclient", "-1", iface],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=14)
            except Exception:
                pass

        # Poll briefly for assigned IPv4
        final_st = self.get_wifi_status()
        for _ in range(5):
            if final_st.get("connected") and final_st.get("raw_ssid") == s_clean:
                break
            time.sleep(0.7)
            final_st = self.get_wifi_status()

        if final_st.get("connected"):
            reply = "Wi-Fi「{0}」已經連接成功！網址係 {1}".format(final_st["raw_ssid"], final_st["url"])
            try:
                self._say("Wi-Fi 已經連接成功啦！", expression="happy", eye_preset="white")
            except Exception:
                pass
            return {
                "ok": True,
                "connected": True,
                "ssid": final_st["raw_ssid"],
                "ip": final_st["raw_ip"],
                "port": 8080,
                "url": final_st["url"],
                "reply_yue": reply,
            }
        err_msg = "未能連接 Wi-Fi「{0}」，請檢查密碼同 2.4G 訊號".format(s_clean) if not associated else "已連上 Wi-Fi 但未取得 IP 地址，請重試"
        return {
            "ok": False,
            "connected": False,
            "ssid": s_clean,
            "ip": "",
            "error": err_msg,
        }

    # ---- 10. Unified Cantonese Voice Command Router for ALL Restored ATOM Skills ----

    def try_voice_command(self, text):
        raw = (text or "").strip()
        low = raw.lower()
        if not low:
            return None

        # Active interactive game gets priority so answers like "A", "貼士", "西瓜" work naturally
        if self.active_game:
            gres = self.handle_game_input(raw)
            if gres is not None:
                return {"reply_yue": gres.get("reply_yue", ""), "mode": "skill_game", "tool_events": [{"tool": "atom_game"}], "tts": gres.get("tts") or {"mode": "none"}}

        # Volume control (大きい声にして / 小さい声にして)
        if any(w in low for w in ("大聲啲", "大聲d", "講大聲", "音量大", "volume up")):
            nv = self.apply_volume(min(100, int(self.settings.get("volume", 82)) + 15))
            msg = "好呀！已經幫你較大聲到 {0}% 啦！".format(nv)
            tts = self._say(msg, expression="happy", eye_preset="cyan")
            return {"reply_yue": msg, "mode": "skill_volume", "tool_events": [{"tool": "set_volume", "volume": nv}], "tts": tts}
        if any(w in low for w in ("細聲啲", "細聲d", "講細聲", "音量細", "小聲", "volume down")):
            nv = self.apply_volume(max(20, int(self.settings.get("volume", 82)) - 15))
            msg = "明白，細聲啲啦，而家音量係 {0}%。".format(nv)
            tts = self._say(msg, expression="neutral", eye_preset="cyan")
            return {"reply_yue": msg, "mode": "skill_volume", "tool_events": [{"tool": "set_volume", "volume": nv}], "tts": tts}

        # Speech speed (話す速度)
        if any(w in low for w in ("講快啲", "快啲講", "語速快")):
            self.update_settings({"speech_speed": "fast"})
            msg = "好呀！小飛俠轉咗快啲講嘢啦！"
            tts = self._say(msg, expression="happy", eye_preset="yellow")
            return {"reply_yue": msg, "mode": "skill_speed", "tool_events": [{"tool": "speech_speed", "speed": "fast"}], "tts": tts}
        if any(w in low for w in ("講慢啲", "慢啲講", "語速慢")):
            self.update_settings({"speech_speed": "slow"})
            msg = "好呀，我會慢慢講清楚畀你聽。"
            tts = self._say(msg, expression="happy", eye_preset="cyan")
            return {"reply_yue": msg, "mode": "skill_speed", "tool_events": [{"tool": "speech_speed", "speed": "slow"}], "tts": tts}

        # Silent Mode (サイレントモード)
        if any(w in low for w in ("靜音模式", "唔好主動講嘢", "安靜模式", "silent mode")):
            self.update_settings({"silent_mode": True})
            msg = "收到！我進入靜音模式，唔會主動打擾你。想解除叫我「解除靜音」就得！"
            tts = self._say(msg, expression="sleepy", eye_preset="off")
            return {"reply_yue": msg, "mode": "skill_silent", "tool_events": [{"tool": "silent_mode", "on": True}], "tts": tts}
        if any(w in low for w in ("解除靜音", "離開靜音", "可以講嘢")):
            self.update_settings({"silent_mode": False})
            msg = "好呀！已經解除靜音模式，小飛俠又可以開開心心陪你傾計啦！"
            tts = self._say(msg, expression="happy", eye_preset="cyan")
            return {"reply_yue": msg, "mode": "skill_silent", "tool_events": [{"tool": "silent_mode", "on": False}], "tts": tts}

        # Custom Self-Introduction (自己紹介)
        if any(w in low for w in ("自我介紹", "介紹下自己", "你係邊個")):
            res = self.speak_custom_intro()
            return {"reply_yue": res["reply_yue"], "mode": "skill_intro", "tool_events": [{"tool": "custom_intro"}], "tts": res["tts"]}

        # Atom Pose (アトムポーズ)
        if any(w in low for w in ("阿童木甫士", "阿童木姿勢", "擺個pose", "擺pose", "擺甫士", "小飛俠甫士", "atom pose")):
            res = self.do_atom_pose()
            return {"reply_yue": res["reply_yue"], "mode": "skill_atom_pose", "tool_events": [{"tool": "atom_pose"}], "tts": res["tts"]}

        # Weather (天気を伝える)
        if any(w in low for w in ("天氣", "氣溫", "落唔落雨", "凍唔凍", "熱唔熱呀", "weather")):
            res = self.get_live_weather()
            return {"reply_yue": res["reply_yue"], "mode": "skill_weather", "tool_events": [{"tool": "live_weather"}], "tts": res["tts"]}

        # RSS News (ニュースを伝える)
        if any(w in low for w in ("報新聞", "講新聞", "聽新聞", "今日新聞", "最新新聞", "有咩新聞", "news")):
            res = self.get_rss_news()
            return {"reply_yue": res["reply_yue"], "mode": "skill_news", "tool_events": [{"tool": "rss_news"}], "tts": res["tts"]}

        # Daily Horoscope / Fortune Telling (占いをする)
        if any(w in low for w in ("占卜", "運程", "星座", "算命", "horoscope")) or any(z["name"] in raw for z in ZODIAC_SIGNS):
            res = self.daily_horoscope(raw)
            return {"reply_yue": res["reply_yue"], "mode": "skill_horoscope", "tool_events": [{"tool": "daily_horoscope", "zodiac": res["zodiac"]}], "tts": res["tts"]}

        # Take Photo with Countdown (写真を撮る)
        if any(w in low for w in ("幫我影相", "影張相", "影相", "拍照", "take a photo", "take photo")):
            want_send = any(w in low for w in ("寄", "傳", "發", "send", "telegram", "電郵"))
            res = self.take_photo_with_countdown(send_alerts=want_send)
            return {"reply_yue": res["reply_yue"], "mode": "skill_photo", "tool_events": [{"tool": "take_photo", "sent": want_send}], "tts": res["tts"]}

        # Age Guessing Game (年齢当てゲーム)
        if any(w in low for w in ("估年齡", "估下我幾歲", "我幾多歲", "我似幾歲", "猜年齡", "guess my age")):
            res = self.guess_age_game()
            return {"reply_yue": res.get("summary_yue", ""), "mode": "skill_age_guess", "tool_events": [{"tool": "guess_age"}], "tts": res.get("tts") or {"mode": "none"}}

        # Happy Birthday Song (ハッピーバースデイ♪)
        if any(w in low for w in ("生日歌", "唱生日", "生日快樂", "happy birthday")):
            friend = self.find_friend_in_text(raw)
            fname = (friend.get("nickname") or friend.get("name")) if friend else None
            res = self.sing_happy_birthday(fname)
            return {"reply_yue": res["reply_yue"], "mode": "skill_birthday", "tool_events": [{"tool": "happy_birthday"}], "tts": res["tts"]}

        # Leave / Read Friend Messages (伝言)
        m_leave = re.search(r"(?:留口訊|留言|傳話|留話)(?:畀|給|比)([^:：\s，,]{1,12})[:：\s，,]*(.+)", raw)
        if m_leave:
            res = self.leave_message(m_leave.group(1), m_leave.group(2))
            return {"reply_yue": res["reply_yue"], "mode": "skill_msg_leave", "tool_events": [{"tool": "leave_message"}], "tts": res["tts"]}
        if any(w in low for w in ("有冇口訊", "睇口訊", "聽口訊", "讀口訊", "有冇留言", "check messages")):
            friend = self.find_friend_in_text(raw)
            res = self.read_messages(for_name=(friend.get("name") if friend else None))
            return {"reply_yue": res["reply_yue"], "mode": "skill_msg_read", "tool_events": [{"tool": "read_messages"}], "tts": res["tts"]}

        # Schedule (スケジュール)
        if any(w in low for w in ("行程", "日程", "時間表", "有咩約", "schedule")):
            off = 1 if any(w in low for w in ("聽日", "明天", "tomorrow")) else 0
            res = self.read_schedule(day_offset=off)
            return {"reply_yue": res["reply_yue"], "mode": "skill_schedule", "tool_events": [{"tool": "read_schedule"}], "tts": res["tts"]}

        # Email Inbox (メールを伝える)
        if any(w in low for w in ("新電郵", "睇電郵", "讀電郵", "收電郵", "check email", "有冇email", "有冇電郵")):
            res = self.check_email_inbox()
            return {"reply_yue": res["reply_yue"], "mode": "skill_email", "tool_events": [{"tool": "check_email"}], "tts": res["tts"]}

        # Games: Riddles, Word Chain, Flag-Raising, Quizzes
        if any(w in low for w in ("謎語", "猜謎", "估謎", "riddle")):
            res = self.start_riddle()
            return {"reply_yue": res["reply_yue"], "mode": "skill_riddle", "tool_events": [{"tool": "start_riddle"}], "tts": res["tts"]}
        if any(w in low for w in ("接龍", "詞語接龍", "しりとり", "word chain")):
            res = self.start_word_chain()
            return {"reply_yue": res["reply_yue"], "mode": "skill_word_chain", "tool_events": [{"tool": "start_word_chain"}], "tts": res["tts"]}
        if any(w in low for w in ("舉旗", "旗仔", "紅旗", "白旗", "旗上げ")):
            lvl = "hard" if any(w in low for w in ("難", "快", "hard")) else ("easy" if any(w in low for w in ("易", "簡單", "慢", "easy")) else "normal")
            res = self.start_flag_game(lvl)
            return {"reply_yue": res["reply_yue"], "mode": "skill_flag_game", "tool_events": [{"tool": "flag_game", "level": lvl}], "tts": {"mode": "none"}}
        if any(w in low for w in ("問答遊戲", "玩問答", "quiz", "體育問答", "地理問答", "阿童木問答")):
            cat = "sports" if any(w in low for w in ("運動", "體育", "sport")) else ("astro" if any(w in low for w in ("阿童木", "小飛俠", "astro")) else "hk_geo")
            res = self.start_quiz(cat)
            return {"reply_yue": res["reply_yue"], "mode": "skill_quiz", "tool_events": [{"tool": "start_quiz", "category": cat}], "tts": res["tts"]}

        # Voice "Remember my name" (ロボットゆうえんち Video #8: 自分の名前を覚えてくれます)
        m_name = re.search(r"(?:記住我(?:叫|係|個名係)|我個名(?:叫|係)|你可以叫我)([^:：\s，,。！？!]{1,12})", raw)
        if m_name:
            uname = m_name.group(1).strip()
            existing = self.find_friend_in_text(uname)
            if existing:
                self.bump_friend_intimacy(existing["id"], delta=5)
                reply = "我記得你呀，{0}！好開心又見到你，我哋親密度已經去到 {1}% 啦！".format(uname, existing.get("intimacy", 30))
            else:
                try:
                    self.save_friend({"name": uname, "nickname": uname, "likes": "小飛俠嘅好朋友"})
                    reply = "好呀！我已經記住你叫{0}，仲加入咗我嘅好朋友名冊啦！以後請多多指教，{0}！".format(uname)
                except Exception:
                    reply = "好呀，我記住你叫{0}啦！很高興認識你呀！".format(uname)
            tts = self._say(reply, expression="excited", eye_preset="pink", motion_id="wave_hello")
            return {"reply_yue": reply, "mode": "skill_remember_name", "tool_events": [{"tool": "remember_name", "name": uname}], "tts": tts}

        # Classical Poetry: Hyakunin Isshu (百人一首) & Cantonese Tang Poems (唐詩)
        if any(w in low for w in ("百人一首", "和歌", "日本詩", "hyakunin")):
            res = self.recite_poetry("hyakunin")
            return {"reply_yue": res["reply_yue"], "mode": "skill_poetry", "tool_events": [{"tool": "recite_poetry", "style": "hyakunin"}], "tts": res["tts"]}
        if any(w in low for w in ("唐詩", "背詩", "讀詩", "讀首詩", "吟詩", "詩詞", "poem")):
            res = self.recite_poetry("tang")
            return {"reply_yue": res["reply_yue"], "mode": "skill_poetry", "tool_events": [{"tool": "recite_poetry", "style": "tang"}], "tts": res["tts"]}

        # Storybooks & 3 Classic Rakugo Tales (絵本・落語)
        if "壽限無" in raw or "寿限無" in raw:
            res = self.tell_story("rakugo_jugemu")
            return {"reply_yue": res["reply_yue"], "mode": "skill_story", "tool_events": [{"tool": "tell_story", "id": "rakugo_jugemu"}], "tts": {"mode": "none"}}
        if "蕎麥" in raw or "時そば" in raw:
            res = self.tell_story("rakugo_tokisoba")
            return {"reply_yue": res["reply_yue"], "mode": "skill_story", "tool_events": [{"tool": "tell_story", "id": "rakugo_tokisoba"}], "tts": {"mode": "none"}}
        if "鐵鎚" in raw or "孤寒" in raw or "金槌" in raw:
            res = self.tell_story("rakugo_kanazuchi")
            return {"reply_yue": res["reply_yue"], "mode": "skill_story", "tool_events": [{"tool": "tell_story", "id": "rakugo_kanazuchi"}], "tts": {"mode": "none"}}
        if any(w in low for w in ("落語", "棟篤笑", "講相聲")):
            sid = random.choice(["rakugo_jugemu", "rakugo_tokisoba", "rakugo_kanazuchi"])
            res = self.tell_story(sid)
            return {"reply_yue": res["reply_yue"], "mode": "skill_story", "tool_events": [{"tool": "tell_story", "id": sid}], "tts": {"mode": "none"}}
        if any(w in low for w in ("講故事", "講故仔", "睇繪本", "讀繪本", "故事時間", "story")):
            sid = random.choice(["book_astro_birth", "book_tortoise_hare"])
            res = self.tell_story(sid)
            return {"reply_yue": res["reply_yue"], "mode": "skill_story", "tool_events": [{"tool": "tell_story", "id": sid}], "tts": {"mode": "none"}}

        return None

    # ---- 11. Background Scheduler (Periodic Habits, Calendar Reminders, Proactive Chat, Head Touch POT) ----

    def _start_background_workers(self):
        def _scheduler_loop():
            while not self._sched_stop.is_set():
                try:
                    self._scheduler_tick()
                except Exception:
                    pass
                time.sleep(25.0)

        def _pot_touch_loop():
            # Gentle poller for Kodansha ATOM head touch sensor (STM32Tool -51)
            stm = "/home/share/palro/bin/tools/STM32Tool"
            if not os.path.exists(stm):
                return
            import subprocess
            fail_streak = 0
            while not self._sched_stop.is_set():
                try:
                    if not self.studio.estop_active and not self.studio._diag_running:
                        r = subprocess.run([stm, "-51"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
                        out = (r.stdout + b" " + r.stderr).decode("utf-8", "replace").strip()
                        if "usb_claim_interface Error" in out:
                            fail_streak += 1
                            if fail_streak >= 2:
                                return  # USB HID owned by kernel; stop polling silently
                        else:
                            fail_streak = 0
                            nums = re.findall(r"\b(\d+)\b", out)
                            if nums and any(int(n) > 0 for n in nums[:2]):
                                if (time.time() - self._last_pot_ts) > 5.0:
                                    self._last_pot_ts = time.time()
                                    self._on_head_touched()
                except Exception:
                    pass
                time.sleep(2.0)

        threading.Thread(target=_scheduler_loop, daemon=True).start()
        threading.Thread(target=_pot_touch_loop, daemon=True).start()

    def _on_head_touched(self):
        mode = self.settings.get("head_touch_mode", "pet")
        if mode == "cancel":
            self.studio.stop_factory_media()
            self.stop_game()
        elif mode == "silent":
            new_val = not bool(self.settings.get("silent_mode"))
            self.update_settings({"silent_mode": new_val})
            self._say("進入靜音模式啦。" if new_val else "解除靜音模式啦！", expression="neutral")
        else:
            if not self.settings.get("silent_mode"):
                line = random.choice([
                    "嘻嘻！摸我個頭好舒服呀！",
                    "嘿嘿，你咁錫小飛俠，我會好開心㗎！",
                    "多謝你摸我個頭，有咩需要隨時叫我呀！",
                ])
                self._say(line, expression="happy", eye_preset="pink", motion_id="nod_yes")

    def _scheduler_tick(self):
        now = _hk_now()
        today_s = now.strftime("%Y-%m-%d")
        hm = now.strftime("%H:%M")
        wd = now.weekday()  # 0=Mon..6=Sun

        # 1. Periodic daily habits / reminders (定期的な動作)
        for pt in list(self.settings.get("periodic_tasks") or []):
            if not pt.get("enabled"):
                continue
            if pt.get("time") != hm:
                continue
            days = pt.get("days", "daily")
            if days == "weekdays" and wd >= 5:
                continue
            if days == "weekends" and wd < 5:
                continue
            fkey = "habit|{0}|{1}|{2}".format(pt.get("id"), today_s, hm)
            if fkey in self._last_fired_keys:
                continue
            self._last_fired_keys[fkey] = time.time()
            act = pt.get("action", "speak")
            if act == "weather":
                self.get_live_weather()
            elif act == "news":
                self.get_rss_news()
            elif act == "radio_taiso":
                self.studio.play_factory_dance("radio_taiso_orig")
            elif act == "atom_pose":
                self.do_atom_pose()
            else:
                txt = pt.get("text") or pt.get("label") or "定時提醒時間到啦！"
                self._say(txt, expression="happy", eye_preset="yellow", motion_id="wave_hello")

        # 2. Personal schedule advance reminders (スケジュール)
        for ev in list(self.schedule):
            if ev.get("date") != today_s or not re.match(r"^\d{2}:\d{2}$", str(ev.get("time", ""))):
                continue
            try:
                eh, em = [int(x) for x in ev["time"].split(":")]
                ev_dt = now.replace(hour=eh, minute=em, second=0, microsecond=0)
                rem_dt = ev_dt - datetime.timedelta(minutes=int(ev.get("remind_min", 15)))
                if rem_dt.strftime("%H:%M") == hm:
                    fkey = "sch|{0}|{1}".format(ev["id"], today_s)
                    if fkey not in self._last_fired_keys:
                        self._last_fired_keys[fkey] = time.time()
                        self._say(
                            "行程提醒！{0} 你有「{1}」，記得準時準備啦！".format(ev["time"], ev["title"]),
                            expression="excited", eye_preset="yellow", motion_id="wave_hello",
                        )
            except Exception:
                pass

        # 3. Birthday auto-greeting at 09:00
        if hm == "09:00":
            md = now.strftime("%m-%d")
            for f in self.friends:
                if f.get("birthday") == md:
                    fkey = "bday|{0}|{1}".format(f["id"], today_s)
                    if fkey not in self._last_fired_keys:
                        self._last_fired_keys[fkey] = time.time()
                        self.sing_happy_birthday(f.get("nickname") or f.get("name"))

        # 3b. Scheduled Auto-Shutdown (起動・OFF設定)
        if self.settings.get("auto_shutdown_enabled") and self.settings.get("auto_shutdown_time") == hm:
            fkey = "auto_off|{0}|{1}".format(today_s, hm)
            if fkey not in self._last_fired_keys:
                self._last_fired_keys[fkey] = time.time()
                self.power_action("shutdown")
                return

        # 4. Gentle proactive chat (話しかけの積極性) when NOT silent & within active hours
        if not self.settings.get("silent_mode") and self.is_within_active_hours():
            talk = self.settings.get("talkativeness", "normal")
            if talk in ("high", "normal") and not self.studio.surv_armed and not self.studio._is_robot_audio_busy():
                interval = 1800.0 if talk == "high" else 5400.0  # 30 min or 90 min
                if (time.time() - self._last_proactive_ts) >= interval:
                    self._last_proactive_ts = time.time()
                    self._say(random.choice(PROACTIVE_REMARKS_YUE), expression="happy", eye_preset="cyan", motion_id="nod_yes")

        # Keep fired keys bounded
        if len(self._last_fired_keys) > 200:
            cutoff = time.time() - 86400
            self._last_fired_keys = {k: v for k, v in self._last_fired_keys.items() if v > cutoff}

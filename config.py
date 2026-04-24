import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "cyber_bot.db"
MEDIA_DIR = BASE_DIR / "media"
BACKUP_DIR = BASE_DIR / "backups"

TOKEN = os.getenv("BOT_TOKEN", "8680927621:AAFsm0d6NDrFnLEXMIkY3HxadFQ6RLssWZ8")
OWNER_ID = 7141341598
CHANNEL_ID = "@cybertone1"
GROUP_ID = "@cybertone10"

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = "deepseek-chat"
DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"

AI_CHAT_COST = 1
AI_SCAN_COST = 10
DAILY_REWARD = 10
REMOVE_VULN_COST = 5
SHOP_POINTS_PRICE = 100
SHOP_T1_PRICE = 50

LEVELS = {
    1: {"min": 0, "max": 50, "name": "مبتدئ", "emoji": "🌱"},
    2: {"min": 51, "max": 150, "name": "متوسط", "emoji": "⚡"},
    3: {"min": 151, "max": 300, "name": "متقدم", "emoji": "🔥"},
    4: {"min": 301, "max": 500, "name": "خبير", "emoji": "💎"},
    5: {"min": 501, "max": 1000, "name": "محترف", "emoji": "👑"},
    6: {"min": 1001, "max": 99999, "name": "أسطورة", "emoji": "🏆"},
}

TITLES = {
    "مبتدئ": "🌱",
    "متعلم": "📚",
    "ممارس": "⚙️",
    "محلل": "🔬",
    "خبير": "💎",
    "أسطورة": "🏆",
    "ملك الثغرات": "👑",
}

ADMINS = [OWNER_ID]

ERRORS = {
    "general": "⚠️ حدث خطأ، حاول مرة أخرى",
    "no_permission": "❌ ليس لديك صلاحية",
    "banned": "🚫 حسابك محظور",
    "not_subscribed": "⚠️ يجب الاشتراك أولاً",
}

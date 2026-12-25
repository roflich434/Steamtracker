import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        v = int(os.getenv(name, str(default)))
    except ValueError:
        v = default
    return max(lo, min(v, hi))

STEAM_API_KEY = os.getenv("STEAM_API_KEY", "").strip()
STEAM_ID = os.getenv("STEAM_ID", "").strip()
CACHE_TTL = _int_env("CACHE_TTL", 300, 10, 86400)
TIMEOUT = _int_env("TIMEOUT", 12, 2, 60)
AVATAR_WIDTH = _int_env("AVATAR_WIDTH", 0, 0, 64)
AVATAR_MAX_HEIGHT = _int_env("AVATAR_MAX_HEIGHT", 22, 6, 32)
BANNER_MAX_HEIGHT = _int_env("BANNER_MAX_HEIGHT", 14, 6, 20)
CACHE_MAX_AGE_DAYS = _int_env("CACHE_MAX_AGE_DAYS", 14, 1, 365)
AVATAR_MAX_AGE_DAYS = _int_env("AVATAR_MAX_AGE_DAYS", 14, 1, 365)
AVATAR_MAX_COUNT = _int_env("AVATAR_MAX_COUNT", 120, 10, 2000)
CACHE_MAX_ENTRIES = _int_env("CACHE_MAX_ENTRIES", 400, 50, 5000)
MAX_IMAGE_BYTES = _int_env("MAX_IMAGE_BYTES", 2621440, 65536, 10485760)

_mode = os.getenv("IMAGE_MODE", "quadrant").strip().lower()
IMAGE_MODE = _mode if _mode in ("quadrant", "halfblock", "braille") else "quadrant"

CACHE_DIR = ROOT / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
KEY_FILE = CACHE_DIR / ".master.key"

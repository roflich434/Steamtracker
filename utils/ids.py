import re
from urllib.parse import urlparse

STEAM64_OFFSET = 76561197960265728
STEAM64_MAX = STEAM64_OFFSET + (2**32 - 1)

def steam64_to_steam32(steam64: str | int) -> int:
    s = str(steam64).strip()
    if not is_steam64(s):
        raise ValueError("Некорректный SteamID64")
    return int(s) - STEAM64_OFFSET

def is_steam64(value: str) -> bool:
    s = str(value).strip()
    if not (s.isdigit() and len(s) == 17):
        return False
    n = int(s)
    return STEAM64_OFFSET < n <= STEAM64_MAX

def is_appid(value: str) -> bool:
    s = str(value).strip()
    if not (s.isdigit() and 1 <= len(s) <= 8):
        return False
    n = int(s)
    return 1 <= n <= 50_000_000

def _host_in(host: str, allowed: tuple[str, ...]) -> bool:
    return any(host == a or host.endswith("." + a) for a in allowed)

def is_steamdb_url(value: str) -> bool:
    try:
        u = urlparse(value.strip())
        host = (u.hostname or "").lower()
        return u.scheme in ("http", "https") and _host_in(host, ("steamdb.info",))
    except Exception:
        return False

_STEAMDB_USER_PATH = re.compile(r"^/calculator/(\d{17})/?$")
_STEAMDB_APP_PATH = re.compile(r"^/app/(\d+)(/.*)?$")

def extract_steamdb(value: str) -> tuple[str, str] | None:
    try:
        u = urlparse(value.strip())
    except Exception:
        return None
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not _host_in(host, ("steamdb.info",)):
        return None
    m = _STEAMDB_USER_PATH.match(u.path)
    if m:
        return ("user", m.group(1))
    m = _STEAMDB_APP_PATH.match(u.path)
    if m:
        return ("app", m.group(1))
    return None

def extract_appid(value: str) -> str | None:
    s = value.strip()
    if is_appid(s):
        return str(int(s))
    try:
        u = urlparse(s)
    except Exception:
        return None
    host = (u.hostname or "").lower()
    if u.scheme in ("http", "https") and _host_in(host, ("steamdb.info",)):
        m = _STEAMDB_APP_PATH.match(u.path)
        if m:
            return m.group(1)
    if u.scheme in ("http", "https") and _host_in(host, ("steampowered.com", "steamcommunity.com")):
        parts = [p for p in u.path.split("/") if p]
        if len(parts) >= 2 and parts[0] == "app" and is_appid(parts[1]):
            return parts[1]
    return None

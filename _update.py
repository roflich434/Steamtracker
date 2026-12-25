import ast
from pathlib import Path

ROOT = Path.cwd().resolve()

def safe_path(rel: str) -> Path:
    p = (ROOT / rel).resolve()
    try:
        p.relative_to(ROOT)
    except ValueError as exc:
        raise RuntimeError(f"Путь вне проекта: {rel}") from exc
    return p

def safe_write(rel: str, content: str) -> None:
    p = safe_path(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")

FILES = {}

FILES["config/settings.py"] = r'''import os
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
'''

FILES["storage/cache.py"] = r'''import hashlib
import time
from pathlib import Path
from storage.crypto import Crypto

class Cache:
    def __init__(self, path: Path, crypto: Crypto,
                 default_ttl: int = 300, max_age_days: int = 14,
                 max_entries: int = 400):
        self.path = path
        self.crypto = crypto
        self.default_ttl = default_ttl
        self.max_age_days = max_age_days
        self.max_entries = max_entries
        self.data = {}
        self._load()

    def _load(self):
        if not self.path.exists():
            return
        try:
            self.data = self.crypto.decrypt_json(self.path.read_bytes())
        except Exception:
            self.data = {}

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            blob = self.crypto.encrypt_json(self.data)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_bytes(blob)
            try:
                tmp.chmod(0o600)
            except Exception:
                pass
            tmp.replace(self.path)
        except Exception:
            pass

    def cleanup(self) -> int:
        removed = 0
        for pattern in ("*.tmp", "*.part"):
            for f in self.path.parent.glob(pattern):
                try:
                    f.unlink()
                    removed += 1
                except Exception:
                    pass
        if self.max_age_days <= 0:
            return removed
        now = time.time()
        max_age = self.max_age_days * 86400
        for k, entry in list(self.data.items()):
            if now - entry.get("ts", 0) > max_age:
                del self.data[k]
                removed += 1
        if len(self.data) > self.max_entries:
            items = sorted(self.data.items(), key=lambda kv: kv[1].get("ts", 0))
            for k, _ in items[: len(self.data) - self.max_entries]:
                del self.data[k]
                removed += 1
        if removed:
            self._save()
        return removed

    def purge(self) -> int:
        n = len(self.data)
        self.data = {}
        for p in (self.path, self.path.with_suffix(self.path.suffix + ".tmp")):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        return n

    @staticmethod
    def _key(k: str) -> str:
        return hashlib.md5(k.encode()).hexdigest()

    def get(self, key: str, ttl: int | None = None):
        entry = self.data.get(self._key(key))
        if not entry:
            return None
        ttl = self.default_ttl if ttl is None else ttl
        if time.time() - entry.get("ts", 0) > ttl:
            return None
        return entry.get("v")

    def set(self, key: str, value) -> None:
        self.data[self._key(key)] = {"ts": time.time(), "v": value}
        if len(self.data) > self.max_entries:
            items = sorted(self.data.items(), key=lambda kv: kv[1].get("ts", 0))
            for k, _ in items[: len(self.data) - self.max_entries]:
                del self.data[k]
        self._save()
'''

FILES["utils/avatar.py"] = r'''import hashlib
import os
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

from config import settings
from storage.crypto import get_crypto

AVATAR_CACHE = (settings.CACHE_DIR / "avatars").resolve()
AVATAR_CACHE.mkdir(parents=True, exist_ok=True)

_ALLOWED = (
    "steamstatic.com",
    "steamcommunity.com",
    "akamaihd.net",
    "steamusercontent.com",
)

_BRAILLE_BITS = (
    (1, 8),
    (2, 16),
    (4, 32),
    (64, 128),
)

_QUAD_CHARS = {
    0: " ",
    1: "▘",
    2: "▝",
    3: "▀",
    4: "▖",
    5: "▌",
    6: "▞",
    7: "▛",
    8: "▗",
    9: "▚",
    10: "▐",
    11: "▜",
    12: "▄",
    13: "▙",
    14: "▟",
    15: "█",
}

def _is_allowed_url(url: str) -> bool:
    try:
        u = urlparse(url)
    except Exception:
        return False
    if u.scheme != "https":
        return False
    host = (u.hostname or "").lower()
    return any(host == s or host.endswith("." + s) for s in _ALLOWED)

def _safe_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False

def _path_for(url: str) -> Path:
    key = hashlib.md5(url.encode()).hexdigest()
    p = (AVATAR_CACHE / f"{key}.enc").resolve()
    if not _safe_inside(p, AVATAR_CACHE):
        raise RuntimeError("Небезопасный путь кэша")
    return p

def _read(url: str) -> bytes | None:
    path = _path_for(url)
    if not path.exists():
        return None
    try:
        data = get_crypto().decrypt(path.read_bytes())
        os.utime(path, None)
        return data
    except Exception:
        path.unlink(missing_ok=True)
        return None

def _write(url: str, data: bytes) -> None:
    path = _path_for(url)
    try:
        path.write_bytes(get_crypto().encrypt(data))
        try:
            path.chmod(0o600)
        except Exception:
            pass
    except Exception:
        pass

def _fetch(url: str) -> bytes | None:
    if not _is_allowed_url(url):
        return None
    cached = _read(url)
    if cached:
        return cached
    try:
        import requests
        with requests.get(url, timeout=settings.TIMEOUT, stream=True, allow_redirects=True) as r:
            r.raise_for_status()
            if not _is_allowed_url(r.url):
                return None
            chunks = []
            total = 0
            for chunk in r.iter_content(8192):
                if not chunk:
                    continue
                total += len(chunk)
                if total > settings.MAX_IMAGE_BYTES:
                    return None
                chunks.append(chunk)
            data = b"".join(chunks)
        _write(url, data)
        return data
    except Exception:
        return None

def _remove_temp_files(root: Path) -> int:
    removed = 0
    for pattern in ("*.tmp", "*.part"):
        for f in root.glob(pattern):
            try:
                if _safe_inside(f, root):
                    f.unlink()
                    removed += 1
            except Exception:
                pass
    return removed

def cleanup_avatars(max_age_days: int = 14, max_count: int = 120) -> int:
    now = time.time()
    removed = _remove_temp_files(AVATAR_CACHE)
    files = []
    for f in AVATAR_CACHE.glob("*.enc"):
        try:
            if not _safe_inside(f, AVATAR_CACHE):
                continue
            if max_age_days > 0 and now - f.stat().st_mtime > max_age_days * 86400:
                f.unlink()
                removed += 1
                continue
            files.append(f)
        except Exception:
            continue
    if max_count > 0 and len(files) > max_count:
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for f in files[max_count:]:
            try:
                f.unlink()
                removed += 1
            except Exception:
                pass
    return removed

def purge_avatars() -> int:
    removed = _remove_temp_files(AVATAR_CACHE)
    for f in AVATAR_CACHE.glob("*.enc"):
        try:
            if _safe_inside(f, AVATAR_CACHE):
                f.unlink()
                removed += 1
        except Exception:
            pass
    return removed

def _fit_cells(img_w: int, img_h: int, max_width: int, max_height: int) -> tuple[int, int]:
    max_width = max(8, min(int(max_width), 72))
    max_height = max(3, min(int(max_height), 32))
    cols = max_width
    rows = max(2, int(round(cols * img_h / (2 * img_w))))
    if rows > max_height:
        rows = max_height
        cols = max(8, int(round(rows * 2 * img_w / img_h)))
    rows = min(max_height, max(2, rows))
    cols = min(max_width, max(8, cols))
    return cols, rows

def _prepare_image(data: bytes):
    from PIL import Image, ImageOps, ImageEnhance
    Image.MAX_IMAGE_PIXELS = 25_000_000
    img = Image.open(BytesIO(data)).convert("RGB")
    # мягкая коррекция без пересвета и шума
    img = ImageOps.autocontrast(img, cutoff=0.5)
    img = ImageEnhance.Contrast(img).enhance(1.04)
    return img, ImageEnhance

def _resample():
    try:
        from PIL import Image
        return Image.Resampling.LANCZOS
    except AttributeError:
        from PIL import Image
        return Image.LANCZOS

def _render_quadrant(img, cols: int, rows: int, ImageEnhance):
    from rich.text import Text
    px_w = cols * 2
    px_h = rows * 2
    img = img.resize((px_w, px_h), _resample())
    px = img.load()
    text = Text()

    for row in range(rows):
        y0 = row * 2
        for col in range(cols):
            x0 = col * 2
            p0 = px[x0, y0]
            p1 = px[x0 + 1, y0]
            p2 = px[x0, y0 + 1]
            p3 = px[x0 + 1, y0 + 1]
            pixels = [p0, p1, p2, p3]
            lums = [0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2] for p in pixels]
            if max(lums) - min(lums) < 10:
                r = sum(p[0] for p in pixels) // 4
                g = sum(p[1] for p in pixels) // 4
                b = sum(p[2] for p in pixels) // 4
                text.append(" ", style=f"on rgb({r},{g},{b})")
                continue

            min_i = min(range(4), key=lambda i: lums[i])
            max_i = max(range(4), key=lambda i: lums[i])
            c0 = pixels[min_i]
            c1 = pixels[max_i]
            assign = [0, 0, 0, 0]
            for _ in range(2):
                s0 = [0, 0, 0]
                s1 = [0, 0, 0]
                n0 = 0
                n1 = 0
                for i, p in enumerate(pixels):
                    d0 = (p[0] - c0[0]) ** 2 + (p[1] - c0[1]) ** 2 + (p[2] - c0[2]) ** 2
                    d1 = (p[0] - c1[0]) ** 2 + (p[1] - c1[1]) ** 2 + (p[2] - c1[2]) ** 2
                    if d0 <= d1:
                        assign[i] = 0
                        n0 += 1
                        s0[0] += p[0]
                        s0[1] += p[1]
                        s0[2] += p[2]
                    else:
                        assign[i] = 1
                        n1 += 1
                        s1[0] += p[0]
                        s1[1] += p[1]
                        s1[2] += p[2]
                if n0 == 0 or n1 == 0:
                    r = sum(p[0] for p in pixels) // 4
                    g = sum(p[1] for p in pixels) // 4
                    b = sum(p[2] for p in pixels) // 4
                    text.append(" ", style=f"on rgb({r},{g},{b})")
                    mask = None
                    break
                c0 = (s0[0] // n0, s0[1] // n0, s0[2] // n0)
                c1 = (s1[0] // n1, s1[1] // n1, s1[2] // n1)
            else:
                n0 = sum(1 for a in assign if a == 0)
                n1 = 4 - n0
                if n0 >= n1:
                    bg, fg, fg_cluster = c0, c1, 1
                else:
                    bg, fg, fg_cluster = c1, c0, 0
                mask = 0
                if assign[0] == fg_cluster:
                    mask |= 1
                if assign[1] == fg_cluster:
                    mask |= 2
                if assign[2] == fg_cluster:
                    mask |= 4
                if assign[3] == fg_cluster:
                    mask |= 8
            if mask is None:
                continue
            if mask == 0:
                text.append(" ", style=f"on rgb({bg[0]},{bg[1]},{bg[2]})")
            else:
                ch = _QUAD_CHARS.get(mask, "█")
                text.append(
                    ch,
                    style=f"rgb({fg[0]},{fg[1]},{fg[2]}) on rgb({bg[0]},{bg[1]},{bg[2]})",
                )
        text.append("\n")
    return text

def _render_halfblock(img, cols: int, rows: int, ImageEnhance):
    from rich.text import Text
    target_h = rows * 2
    img = img.resize((cols, target_h), _resample())
    px = img.load()
    text = Text()
    for y in range(0, target_h, 2):
        for x in range(cols):
            top = px[x, y]
            bot = px[x, y + 1] if y + 1 < target_h else (0, 0, 0)
            text.append(
                "▀",
                style=f"rgb({top[0]},{top[1]},{top[2]}) on rgb({bot[0]},{bot[1]},{bot[2]})",
            )
        text.append("\n")
    return text

def _render_braille(img, cols: int, rows: int, ImageEnhance):
    from rich.text import Text
    dot_w = cols * 2
    dot_h = rows * 4
    img = img.resize((dot_w, dot_h), _resample())
    px = img.load()
    text = Text()
    for row in range(rows):
        y0 = row * 4
        for col in range(cols):
            x0 = col * 2
            pixels = []
            for dy in range(4):
                for dx in range(2):
                    r, g, b = px[x0 + dx, y0 + dy]
                    lum = 0.299 * r + 0.587 * g + 0.114 * b
                    pixels.append((r, g, b, lum))
            min_i = min(range(8), key=lambda i: pixels[i][3])
            max_i = max(range(8), key=lambda i: pixels[i][3])
            if pixels[max_i][3] - pixels[min_i][3] < 12:
                r = sum(p[0] for p in pixels) // 8
                g = sum(p[1] for p in pixels) // 8
                b = sum(p[2] for p in pixels) // 8
                text.append(" ", style=f"on rgb({r},{g},{b})")
                continue
            c0 = pixels[min_i][:3]
            c1 = pixels[max_i][:3]
            assign = [0] * 8
            for _ in range(2):
                s0 = [0, 0, 0]
                s1 = [0, 0, 0]
                n0 = 0
                n1 = 0
                for i, p in enumerate(pixels):
                    d0 = (p[0] - c0[0]) ** 2 + (p[1] - c0[1]) ** 2 + (p[2] - c0[2]) ** 2
                    d1 = (p[0] - c1[0]) ** 2 + (p[1] - c1[1]) ** 2 + (p[2] - c1[2]) ** 2
                    if d0 <= d1:
                        assign[i] = 0
                        n0 += 1
                        s0[0] += p[0]
                        s0[1] += p[1]
                        s0[2] += p[2]
                    else:
                        assign[i] = 1
                        n1 += 1
                        s1[0] += p[0]
                        s1[1] += p[1]
                        s1[2] += p[2]
                if n0 == 0 or n1 == 0:
                    break
                c0 = (s0[0] // n0, s0[1] // n0, s0[2] // n0)
                c1 = (s1[0] // n1, s1[1] // n1, s1[2] // n1)
            n0 = sum(1 for a in assign if a == 0)
            n1 = 8 - n0
            if n0 >= n1:
                bg, fg, fg_cluster = c0, c1, 1
            else:
                bg, fg, fg_cluster = c1, c0, 0
            mask = 0
            idx = 0
            for dy in range(4):
                for dx in range(2):
                    if assign[idx] == fg_cluster:
                        mask |= _BRAILLE_BITS[dy][dx]
                    idx += 1
            if mask == 0:
                text.append(" ", style=f"on rgb({bg[0]},{bg[1]},{bg[2]})")
            else:
                text.append(
                    chr(0x2800 + mask),
                    style=f"rgb({fg[0]},{fg[1]},{fg[2]}) on rgb({bg[0]},{bg[1]},{bg[2]})",
                )
        text.append("\n")
    return text

def render_image(url: str, max_width: int = 56, max_height: int = 16):
    if not url or not _is_allowed_url(url):
        return None
    data = _fetch(url)
    if not data:
        return None
    try:
        img, ImageEnhance = _prepare_image(data)
        w, h = img.size
        if w <= 0 or h <= 0:
            return None
        cols, rows = _fit_cells(w, h, max_width, max_height)
        mode = settings.IMAGE_MODE
        if mode == "halfblock":
            return _render_halfblock(img, cols, rows, ImageEnhance)
        if mode == "braille":
            return _render_braille(img, cols, rows, ImageEnhance)
        return _render_quadrant(img, cols, rows, ImageEnhance)
    except Exception:
        return None

def render_avatar(url: str, width: int = 0, max_height: int = 22):
    max_width = width if width > 0 else max(28, settings.AVATAR_WIDTH or 48)
    return render_image(url, max_width=max_width, max_height=max_height)
'''

FILES["clients/steam_community.py"] = r'''import html
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

from clients.base import BaseClient
from config import sources, settings

_VANITY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

def _text(node, tag, default=None):
    value = node.findtext(tag)
    if value is None:
        return default
    value = html.unescape(value).strip()
    return value or default

def _parse_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = html.unescape(str(value)).replace(",", ".").replace(" ", "").strip()
    try:
        return float(s)
    except Exception:
        return 0.0

class SteamCommunityClient(BaseClient):
    def __init__(self, cache=None):
        super().__init__(sources.STEAM_COMMUNITY, cache)
        self.session.headers["Accept-Language"] = "en-US,en;q=0.9,ru;q=0.8"

    def resolve_vanity(self, vanity: str) -> str:
        vanity = vanity.strip()
        if not _VANITY_RE.match(vanity):
            raise RuntimeError("Некорректный vanity-ник")
        safe = quote(vanity, safe="")
        url = f"{self.base_url}/id/{safe}/?xml=1"
        r = self.session.get(url, timeout=settings.TIMEOUT)
        r.raise_for_status()
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError as exc:
            raise RuntimeError(f"Не удалось разобрать XML для '{vanity}'") from exc
        steam_id = _text(root, "steamID64")
        if not steam_id or not steam_id.isdigit():
            raise RuntimeError(f"Не удалось найти SteamID по имени '{vanity}'")
        return steam_id

    def get_profile_xml(self, steam_id: str) -> dict | None:
        steam_id = str(steam_id).strip()
        if not steam_id.isdigit():
            return None
        url = f"{self.base_url}/profiles/{steam_id}?xml=1"
        r = self.session.get(url, timeout=settings.TIMEOUT)
        if r.status_code != 200:
            return None
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError:
            return None
        in_game = None
        in_game_el = root.find("inGameInfo")
        if in_game_el is not None:
            in_game = _text(in_game_el, "gameName")
        return {
            "persona_name": _text(root, "steamID", "Unknown"),
            "real_name": _text(root, "realname"),
            "avatar_full": _text(root, "avatarFull", "") or "",
            "avatar": _text(root, "avatarMedium", "") or "",
            "location": _text(root, "location"),
            "online_state": _text(root, "onlineState", "offline"),
            "in_game": in_game,
            "member_since": _text(root, "memberSince"),
        }

    def _fetch_games_xml(self, steam_id: str) -> list[dict]:
        url = f"{self.base_url}/profiles/{steam_id}/games/?tab=all&xml=1&l=english"
        try:
            r = self.session.get(url, timeout=max(settings.TIMEOUT, 20))
            if r.status_code != 200:
                return []
            root = ET.fromstring(r.text)
        except Exception:
            return []
        games_nodes = root.findall(".//game")
        out = []
        for g in games_nodes:
            appid_txt = g.findtext("appID") or g.findtext("appid")
            if not appid_txt or not appid_txt.strip().isdigit():
                continue
            name = html.unescape(g.findtext("name") or f"App {appid_txt}").strip()
            hours_total = _parse_float(g.findtext("hoursOnRecord") or g.findtext("hours"))
            hours_2w = _parse_float(g.findtext("hoursLast2Weeks") or g.findtext("hoursRecent"))
            out.append({
                "appid": int(appid_txt),
                "name": name,
                "minutes_total": int(round(hours_total * 60)),
                "minutes_2weeks": int(round(hours_2w * 60)),
            })
        return out

    def _extract_json_var(self, text: str, var_name: str):
        m = re.search(rf"(?:var\s+)?{re.escape(var_name)}\s*=\s*", text)
        if not m:
            return None
        i = m.end()
        n = len(text)
        if i >= n or text[i] not in "[{":
            return None
        open_ch = text[i]
        close_ch = "]" if open_ch == "[" else "}"
        depth = 0
        in_str = False
        esc = False
        quote_ch = ""
        j = i
        while j < n:
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == quote_ch:
                    in_str = False
            else:
                if ch in ('"', "'"):
                    in_str = True
                    quote_ch = ch
                elif ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                    if depth == 0:
                        raw = text[i:j + 1]
                        try:
                            return json.loads(raw)
                        except Exception:
                            raw_fixed = raw.replace("\\'", "'")
                            try:
                                return json.loads(raw_fixed)
                            except Exception:
                                return None
            j += 1
        return None

    def _fetch_games_html(self, steam_id: str) -> list[dict]:
        url = f"{self.base_url}/profiles/{steam_id}/games/?tab=all&l=english"
        try:
            r = self.session.get(url, timeout=max(settings.TIMEOUT, 20))
            if r.status_code != 200:
                return []
            page = r.text
        except Exception:
            return []

        out = []
        seen = set()

        rg_games = self._extract_json_var(page, "rgGames")
        if isinstance(rg_games, list):
            for item in rg_games:
                if not isinstance(item, dict):
                    continue
                appid = item.get("appid")
                if not isinstance(appid, int):
                    try:
                        appid = int(appid)
                    except Exception:
                        continue
                if appid in seen:
                    continue
                seen.add(appid)
                name = str(item.get("name") or f"App {appid}").strip()
                hours_total = _parse_float(
                    item.get("hours")
                    or item.get("hours_forever")
                    or item.get("hoursOnRecord")
                    or 0
                )
                hours_2w = _parse_float(
                    item.get("hoursLast2Weeks")
                    or item.get("hours_2weeks")
                    or 0
                )
                out.append({
                    "appid": appid,
                    "name": name,
                    "minutes_total": int(round(hours_total * 60)),
                    "minutes_2weeks": int(round(hours_2w * 60)),
                })

        if not out:
            app_info = self._extract_json_var(page, "g_rgAppInfo")
            if isinstance(app_info, dict):
                for key, item in app_info.items():
                    if not isinstance(item, dict):
                        continue
                    try:
                        appid = int(item.get("appid") or key)
                    except Exception:
                        continue
                    if appid in seen:
                        continue
                    seen.add(appid)
                    name = str(item.get("name") or f"App {appid}").strip()
                    out.append({
                        "appid": appid,
                        "name": name,
                        "minutes_total": 0,
                        "minutes_2weeks": 0,
                    })

        if not out:
            for m in re.finditer(
                r'"appid"\s*:\s*(\d+)\s*,\s*"name"\s*:\s*"((?:\\.|[^"\\])*)"'
                r'(?:[^{}]*?"hours(?:_forever|OnRecord)?"\s*:\s*"?([\d.,]+)"?)?',
                page,
            ):
                try:
                    appid = int(m.group(1))
                except Exception:
                    continue
                if appid in seen:
                    continue
                seen.add(appid)
                try:
                    name = json.loads(f'"{m.group(2)}"')
                except Exception:
                    name = m.group(2)
                hours_total = _parse_float(m.group(3) or 0)
                out.append({
                    "appid": appid,
                    "name": name.strip() or f"App {appid}",
                    "minutes_total": int(round(hours_total * 60)),
                    "minutes_2weeks": 0,
                })

        return out

    def get_games_list(self, steam_id: str) -> list[dict]:
        steam_id = str(steam_id).strip()
        if not steam_id.isdigit():
            return []
        games = self._fetch_games_xml(steam_id)
        if not games:
            games = self._fetch_games_html(steam_id)
        return games

    def get_stats_xml(self, steam_id: str, appid: int) -> dict:
        steam_id = str(steam_id).strip()
        if not steam_id.isdigit():
            return {}
        url = f"{self.base_url}/profiles/{steam_id}/stats/{appid}/?xml=1&l=english"
        res = {
            "hours": None,
            "hours_2weeks": None,
            "achievements_achieved": None,
            "achievements_total": None,
            "achieved_names": [],
            "stats": [],
        }
        try:
            r = self.session.get(url, timeout=max(settings.TIMEOUT, 15))
            if r.status_code == 200:
                root = ET.fromstring(r.text)
                for tag in ("hours", "hoursOnRecord"):
                    el = root.find(f".//{tag}")
                    if el is not None and el.text:
                        res["hours"] = _parse_float(el.text)
                        break
                for tag in ("hoursRecent", "hoursLast2Weeks"):
                    el = root.find(f".//{tag}")
                    if el is not None and el.text:
                        res["hours_2weeks"] = _parse_float(el.text)
                        break
                ach_els = root.findall(".//achievements/achievement")
                if ach_els:
                    res["achievements_total"] = len(ach_els)
                    closed = 0
                    names = []
                    for a in ach_els:
                        is_closed = (
                            a.attrib.get("closed") == "1"
                            or a.findtext("achieved") in ("1", "true", "True")
                            or a.find("iconClosed") is not None
                        )
                        if is_closed:
                            closed += 1
                            nm = html.unescape(a.attrib.get("name") or a.findtext("name") or "").strip()
                            if nm:
                                names.append(nm)
                    res["achievements_achieved"] = closed
                    res["achieved_names"] = names[:6]
                parsed = []
                for s in root.findall(".//stats/stat"):
                    nm = s.attrib.get("name") or s.findtext("name") or ""
                    val = s.attrib.get("value") or s.findtext("value") or (s.text or "")
                    nm = html.unescape(str(nm)).replace("_", " ").strip()
                    val = html.unescape(str(val)).strip()
                    if nm and val:
                        parsed.append((nm[:24], val[:24]))
                res["stats"] = parsed[:12]
        except Exception:
            pass

        if res["achievements_total"] is None:
            html_url = f"{self.base_url}/profiles/{steam_id}/stats/{appid}/?tab=achievements&l=english"
            try:
                r2 = self.session.get(html_url, timeout=max(settings.TIMEOUT, 15))
                if r2.status_code == 200:
                    page = r2.text
                    rg_ach = self._extract_json_var(page, "g_rgAchievements")
                    if isinstance(rg_ach, dict):
                        total = rg_ach.get("total")
                        closed = rg_ach.get("closed")
                        ach_list = rg_ach.get("achievements") or []
                        if isinstance(total, int) and total > 0:
                            res["achievements_total"] = total
                            res["achievements_achieved"] = int(closed or 0)
                        names = []
                        if isinstance(ach_list, list):
                            for a in ach_list:
                                if not isinstance(a, dict):
                                    continue
                                if a.get("closed") in (1, True, "1"):
                                    nm = str(a.get("name") or "").strip()
                                    if nm:
                                        names.append(nm)
                        if names:
                            res["achieved_names"] = names[:6]
            except Exception:
                pass
        return res
'''

FILES["services/game_service.py"] = r'''from models.games import OwnedGame, GameCandidate, GameStats
from utils.ids import extract_appid, is_appid

class GameService:
    def __init__(self, web, store, community, dota_service=None):
        self.web = web
        self.store = store
        self.community = community
        self.dota_service = dota_service

    def get_owned_games(self, steam_id: str) -> list[OwnedGame]:
        result = []
        if self.web.api_key:
            try:
                resp = self.web.get_owned_games(steam_id)
                games = resp.get("games") if isinstance(resp, dict) else None
                if isinstance(games, list):
                    for g in games:
                        appid = g.get("appid")
                        if not isinstance(appid, int):
                            continue
                        result.append(OwnedGame(
                            appid=appid,
                            name=(g.get("name") or f"App {appid}").strip(),
                            minutes_total=int(g.get("playtime_forever", 0) or 0),
                            minutes_2weeks=int(g.get("playtime_2weeks", 0) or 0),
                        ))
            except Exception:
                result = []

        if not result:
            raw = self.community.get_games_list(steam_id)
            for g in raw:
                result.append(OwnedGame(
                    appid=g["appid"],
                    name=g["name"],
                    minutes_total=g["minutes_total"],
                    minutes_2weeks=g["minutes_2weeks"],
                ))

        result.sort(key=lambda x: x.minutes_total, reverse=True)
        return result

    def search_candidates(self, query: str) -> list[GameCandidate]:
        appid = extract_appid(query)
        if appid:
            details = self.store.get_app_details(int(appid))
            name = details.get("name") if details else f"App {appid}"
            return [GameCandidate(int(appid), name or f"App {appid}", "—", "")]
        items = self.store.search_games(query)
        out = []
        seen = set()
        for it in items[:8]:
            aid = it.get("id")
            if not isinstance(aid, int) or aid in seen or not is_appid(str(aid)):
                continue
            seen.add(aid)
            price = it.get("price") or {}
            price_str = f"{price.get('final', 0) / 100:.2f} {price.get('currency', '').upper()}" if price else "—"
            out.append(GameCandidate(aid, (it.get("name") or f"App {aid}").strip(), price_str, it.get("tiny_image") or ""))
        return out

    def get_game_stats(self, steam_id: str | None, appid: int, owned: OwnedGame | None = None) -> GameStats:
        details = self.store.get_app_details(appid) or {}
        name = details.get("name") or f"App {appid}"
        desc = (details.get("short_description") or "").replace("\n", " ").strip()
        genres = [g.get("description", "") for g in details.get("genres", []) if g.get("description")][:4]
        devs = details.get("developers", [])[:2]
        rel = (details.get("release_date") or {}).get("date") or "—"
        meta = (details.get("metacritic") or {}).get("score")
        header = details.get("header_image") or f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg"

        current_players = self.web.get_current_players(appid)
        reviews = self.store.get_app_reviews(appid)

        stats = GameStats(
            appid=appid,
            name=name,
            description=desc[:240],
            genres=genres,
            developers=devs,
            release_date=rel,
            metacritic=meta,
            header_image=header,
            current_players=current_players,
            reviews_summary=reviews.get("review_score_desc") or "—",
            reviews_positive=reviews.get("total_positive"),
            reviews_total=reviews.get("total_reviews"),
            playtime_hours=(owned.minutes_total / 60) if owned else None,
            playtime_2weeks_hours=(owned.minutes_2weeks / 60) if owned and owned.minutes_2weeks else None,
        )

        xml_stats = self.community.get_stats_xml(steam_id, appid) if steam_id else {}

        if stats.playtime_hours is None and xml_stats.get("hours") is not None:
            stats.playtime_hours = float(xml_stats["hours"])
        if stats.playtime_2weeks_hours is None and xml_stats.get("hours_2weeks") is not None:
            stats.playtime_2weeks_hours = float(xml_stats["hours_2weeks"])

        user_stats = []
        if steam_id:
            ach = self.web.get_player_achievements(steam_id, appid)
            ach_list = ach.get("achievements") if isinstance(ach, dict) else None
            if isinstance(ach_list, list) and ach_list:
                stats.achievements_total = len(ach_list)
                stats.achievements_achieved = sum(1 for a in ach_list if a.get("achieved") == 1)
                names = []
                for a in ach_list:
                    if a.get("achieved") == 1:
                        nm = str(a.get("name") or "").strip()
                        if nm:
                            names.append(nm)
                if names:
                    stats.achieved_names = names[:6]
            elif xml_stats.get("achievements_total"):
                stats.achievements_total = xml_stats["achievements_total"]
                stats.achievements_achieved = xml_stats.get("achievements_achieved")
                stats.achieved_names = xml_stats.get("achieved_names") or []

            raw_stats = self.web.get_user_stats_for_game(steam_id, appid)
            for s in raw_stats[:12]:
                nm = str(s.get("name", "")).replace("_", " ").strip()
                val = s.get("value")
                if nm and val is not None:
                    user_stats.append((nm[:24], str(val)))

            for nm, val in xml_stats.get("stats") or []:
                if all(nm.lower() != existing[0].lower() for existing in user_stats):
                    user_stats.append((nm, val))

        if appid == 570 and steam_id and self.dota_service:
            dota = self.dota_service.get_profile(steam_id)
            if dota:
                if dota.rank_tier:
                    from models.dota import RANK_NAMES, TIER_NAMES
                    rk = dota.rank_tier // 10
                    tr = dota.rank_tier % 10
                    user_stats.append(("Dota ранг", f"{RANK_NAMES.get(rk, '?')} {TIER_NAMES.get(tr, '')}"))
                if dota.mmr_estimate:
                    user_stats.append(("Dota MMR ~", str(dota.mmr_estimate)))
                if dota.winrate is not None:
                    user_stats.append(("Dota винрейт", f"{dota.winrate:.1f}%"))
                if dota.matches:
                    user_stats.append(("Dota матчей", str(dota.matches)))
                if dota.top_heroes:
                    th = dota.top_heroes[0]
                    wr = (th.win / th.games * 100) if th.games else 0
                    user_stats.append(("Топ герой", f"{th.name} ({th.games} игр, {wr:.0f}%)"))

        stats.user_stats = user_stats[:8]

        global_ach = self.web.get_global_achievements(appid)
        rarest = []
        for g in global_ach[:15]:
            nm = str(g.get("name", "")).strip()
            pct = g.get("percent")
            if nm and isinstance(pct, (int, float)):
                rarest.append((nm[:28], float(pct)))
        rarest.sort(key=lambda x: x[1])
        stats.global_rarest = rarest[:3]
        return stats
'''

FILES["presenters/console.py"] = r'''import math
import time
from datetime import datetime

from rich.align import Align
from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from config import settings
from models.profile import SteamProfile
from models.dota import DotaProfile, RANK_NAMES, TIER_NAMES, RANK_COLORS
from models.games import GameStats, OwnedGame, GameCandidate
from utils.avatar import render_avatar, render_image

console = Console()

BANNER = r"""
 ___ _____ ___    _   __  __ 
/ __|_   _| __|  /_\ |  \/  |
\__ \ | | | _|  / _ \| |\/| |
|___/ |_| |___|/_/ \_\_|  |_|
   _____ ___    _   ___ _  _____ ___ 
  |_   _| _ \  /_\ / __| |/ / __| _ \
    | | |   / / _ \ (__| ' <| _||   /
    |_| |_|_\/_/ \_\___|_|\_\___|_|_\
""".strip("\n")

def _lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))

def gradient(text: str, c1=(0, 180, 255), c2=(255, 80, 180)) -> Text:
    result = Text()
    chars = [c for c in text if c != "\n"]
    n = max(1, len(chars) - 1)
    idx = 0
    for ch in text:
        if ch == "\n":
            result.append("\n")
            continue
        r, g, b = _lerp(c1, c2, idx / n)
        result.append(ch, style=f"rgb({r},{g},{b})")
        idx += 1
    return result

def pulse(t: float) -> str:
    r = int(128 + 127 * math.sin(t))
    g = int(128 + 127 * math.sin(t + 2.094))
    b = int(128 + 127 * math.sin(t + 4.189))
    return f"rgb({r},{g},{b})"

def fmt_date(dt: datetime | None) -> str:
    return dt.strftime("%d.%m.%Y") if dt else "—"

def fmt_duration(sec: int) -> str:
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"

def time_ago(ts: int) -> str:
    diff = int(time.time() - ts)
    if diff < 60:
        return "только что"
    if diff < 3600:
        return f"{diff // 60} мин назад"
    if diff < 86400:
        return f"{diff // 3600} ч назад"
    if diff < 86400 * 30:
        return f"{diff // 86400} дн назад"
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")

def show_banner(animated: bool = True) -> None:
    compact = console.width < 74 or console.height < 24
    if not animated or not console.is_terminal or compact:
        title = gradient(" STEAM TRACKER ", (0, 180, 255), (255, 80, 180)) if compact else Group(
            Text(BANNER, style="bold cyan"),
            Text(),
            gradient("STEAM TRACKER", (0, 180, 255), (255, 80, 180)),
        )
        panel = Panel(
            Align.center(title),
            border_style="cyan",
            box=box.DOUBLE_EDGE if not compact else box.ROUNDED,
            padding=(0, 2) if compact else (1, 4),
        )
        console.print(panel)
        return

    with Live(console=console, refresh_per_second=30) as live:
        for i in range(30):
            color = pulse(i * 0.16)
            panel = Panel(
                Align.center(Group(
                    Text(BANNER, style=f"bold {color}"),
                    Text(),
                    gradient("STEAM TRACKER", (0, 180, 255), (255, 80, 180)),
                )),
                border_style=color, box=box.DOUBLE_EDGE, padding=(1, 4),
            )
            live.update(panel)
            time.sleep(0.025)

def show_menu(steam_id: str | None, account_name: str | None) -> None:
    who = f"{account_name} ({steam_id})" if account_name and steam_id else (steam_id or "не выбран")
    lines = Text()
    lines.append(f"Аккаунт: {who}\n\n", style="bold cyan")
    lines.append("  [1] ", style="bold yellow")
    lines.append("Профиль Steam + Dota 2\n", style="white")
    lines.append("  [2] ", style="bold yellow")
    lines.append("Игры: полный список, выбор по цифре, статистика\n", style="white")
    lines.append("  [3] ", style="bold yellow")
    lines.append("Сменить аккаунт (SteamDB / SteamID64 / ник / ссылка)\n", style="white")
    lines.append("  [0] ", style="bold yellow")
    lines.append("Выход", style="white")
    console.print(Panel(lines, title="[bold]МЕНЮ", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def _avatar_dims(stacked: bool) -> tuple[int, int]:
    w = console.width
    h = console.height
    if settings.AVATAR_WIDTH > 0:
        preferred = settings.AVATAR_WIDTH
    else:
        preferred = int(w * (0.42 if stacked else 0.32))
    preferred = max(28, min(preferred, 56))
    max_h = max(8, min(settings.AVATAR_MAX_HEIGHT, h - 12))
    return preferred, max_h

def _build_info(profile: SteamProfile) -> Text:
    t = Text()
    t.append(profile.persona_name, style="bold bright_white")
    if profile.real_name:
        t.append(f"  ·  {profile.real_name}", style="grey70 italic")
    t.append("\n\n")
    rows = [
        ("SteamID", profile.steam_id),
        ("Страна", profile.country or "—"),
        ("Регистрация", fmt_date(profile.created)),
        ("Уровень", str(profile.level) if profile.level else "—"),
        ("Статус", profile.status),
    ]
    if profile.games_count is not None:
        rows.append(("Игр в библ.", str(profile.games_count)))
    if profile.total_playtime_hours is not None:
        rows.append(("Всего часов", f"{profile.total_playtime_hours:.0f} ч"))
    if profile.last_logoff:
        rows.append(("Последний вход", time_ago(int(profile.last_logoff.timestamp()))))
    for label, value in rows:
        t.append(f"{label:<17}", style="cyan")
        t.append(f"{value}\n", style="white")
    if profile.profile_url:
        display_url = profile.profile_url.replace("https://", "").replace("http://", "")
        t.append("\n")
        t.append(display_url, style=f"link {profile.profile_url} cyan underline")
    return t

def show_profile(profile: SteamProfile) -> None:
    stacked = console.width < 96
    width, max_h = _avatar_dims(stacked)
    avatar = render_avatar(profile.avatar_full or profile.avatar, width=width, max_height=max_h)
    info_panel = Panel(
        _build_info(profile),
        title="[bold cyan]◆ ПРОФИЛЬ", title_align="left",
        border_style="cyan", box=box.ROUNDED, padding=(1, 2),
    )
    if avatar:
        avatar_panel = Panel(
            Align.center(avatar),
            title="[bold cyan]◆ АВАТАР", title_align="left",
            border_style="cyan", box=box.ROUNDED, padding=(1, 1),
        )
        if stacked:
            grid = Table.grid(padding=(0, 1))
            grid.add_column()
            grid.add_column()
            grid.add_row(avatar_panel, info_panel)
            console.print(Padding(grid, (1, 2)))
        else:
            grid = Table.grid(padding=(0, 1))
            grid.add_column()
            grid.add_column()
            grid.add_row(avatar_panel, info_panel)
            console.print(Padding(grid, (1, 2)))
    else:
        console.print(Padding(info_panel, (1, 2)))

def _build_dota(dota: DotaProfile) -> Text:
    t = Text()
    if dota.rank_tier:
        rank = dota.rank_tier // 10
        tier = dota.rank_tier % 10
        color = RANK_COLORS.get(rank, "white")
        t.append("Ранг     ", style="cyan")
        t.append(f"{RANK_NAMES.get(rank, '?')} {TIER_NAMES.get(tier, '')}", style=f"bold {color}")
        if dota.leaderboard_rank:
            t.append(f"  ·  #{dota.leaderboard_rank}", style="bright_white")
        t.append("\n")
    else:
        t.append("Ранг     ", style="cyan")
        t.append("не откалиброван\n", style="grey50")
    if dota.mmr_estimate:
        t.append("MMR ~    ", style="cyan")
        t.append(f"{dota.mmr_estimate}\n", style="bold yellow")
    if dota.matches:
        t.append("Матчей   ", style="cyan")
        t.append(f"{dota.matches}\n", style="white")
    if dota.winrate is not None:
        t.append("Винрейт  ", style="cyan")
        wr_color = "green3" if dota.winrate >= 50 else "red"
        t.append(f"{dota.winrate:.1f}%\n", style=f"bold {wr_color}")
    if dota.top_heroes:
        t.append("\nТоп герои:\n", style="cyan bold")
        for i, h in enumerate(dota.top_heroes, 1):
            wr = (h.win / h.games * 100) if h.games else 0
            t.append(f"  {i}. ", style="cyan")
            t.append(f"{h.name:<20}", style="white")
            t.append(f"{h.games:>3} игр  ", style="grey70")
            t.append(f"({wr:.0f}%)\n", style="green3" if wr >= 50 else "red")
    if dota.recent_matches:
        t.append("\nПоследние матчи:\n", style="cyan bold")
        for m in dota.recent_matches:
            badge = Text("W" if m.win else "L", style="bold green3" if m.win else "bold red")
            t.append("  ")
            t.append_text(badge)
            t.append("  ")
            t.append(f"{m.hero_name:<18}", style="white")
            t.append(f" {m.kills:>2}/{m.deaths}/{m.assists:<2}  ", style="grey70")
            t.append(f"{fmt_duration(m.duration):>5}", style="grey70")
            t.append(f"  · {time_ago(m.start_time)}", style="grey50")
            t.append("\n")
    return t

def show_dota(dota: DotaProfile | None) -> None:
    if not dota:
        console.print(Padding(Panel(
            Text("Профиль Dota 2 не найден или скрыт.", style="grey70"),
            title="[bold]🎮 DOTA 2", title_align="left",
            border_style="grey50", box=box.ROUNDED,
        ), (1, 2)))
        return
    rank = (dota.rank_tier // 10) if dota.rank_tier else None
    border = RANK_COLORS.get(rank, "yellow") if rank else "yellow"
    console.print(Padding(Panel(
        _build_dota(dota),
        title="[bold]🎮 DOTA 2", title_align="left",
        border_style=border, box=box.ROUNDED, padding=(1, 2),
    ), (1, 2)))

def show_owned_games(page_items: list[OwnedGame], offset: int, page: int,
                     total_pages: int, total_games: int,
                     sort_mode: str, filter_text: str) -> None:
    t = Text()
    sort_label = "по часам" if sort_mode == "hours" else "по алфавиту"
    flt = f" · фильтр: '{filter_text}'" if filter_text else ""
    t.append(f"Стр. {page}/{max(1, total_pages)} · Всего: {total_games} · Сортировка: {sort_label}{flt}\n\n", style="grey70")
    if not page_items:
        t.append("Список пуст.\n", style="yellow")
    for i, g in enumerate(page_items, 1):
        global_num = offset + i
        hours = g.minutes_total / 60
        t.append(f" [{i:>2}] ", style="bold yellow")
        t.append(f"{global_num:>3}. ", style="grey50")
        t.append(f"{g.name[:40]:<40} ", style="white")
        t.append(f"{hours:>7.1f} ч", style="cyan")
        if g.minutes_2weeks > 0:
            t.append(f"  (+{g.minutes_2weeks / 60:.1f} ч / 2 нед)", style="grey70")
        t.append("\n")
    t.append("\n")
    t.append(" Команды: ", style="bold cyan")
    t.append("номер со страницы | ", style="white")
    t.append("[N]", style="bold yellow")
    t.append(" след · ", style="white")
    t.append("[P]", style="bold yellow")
    t.append(" пред · ", style="white")
    t.append("[A]", style="bold yellow")
    t.append(" весь список · ", style="white")
    t.append("[F]", style="bold yellow")
    t.append(" фильтр · ", style="white")
    t.append("[O]", style="bold yellow")
    t.append(" сорт · ", style="white")
    t.append("[S]", style="bold yellow")
    t.append(" поиск в Steam · ", style="white")
    t.append("[B]", style="bold yellow")
    t.append(" назад", style="white")
    console.print(Panel(t, title="[bold]ВЫБОР ИГРЫ", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def show_all_games_compact(games: list[OwnedGame]) -> None:
    t = Text()
    two_col = console.width >= 120
    if two_col:
        half = (len(games) + 1) // 2
        for i in range(half):
            g1 = games[i]
            h1 = g1.minutes_total / 60
            left = f"{i + 1:>3}. {g1.name[:36]:<36} {h1:>6.1f}ч"
            t.append(f" {left:<48}", style="white")
            j = i + half
            if j < len(games):
                g2 = games[j]
                h2 = g2.minutes_total / 60
                t.append(f" {j + 1:>3}. {g2.name[:36]:<36} {h2:>6.1f}ч", style="white")
            t.append("\n")
    else:
        for i, g in enumerate(games, 1):
            h = g.minutes_total / 60
            t.append(f" {i:>3}. ", style="bold yellow")
            t.append(f"{g.name[:44]:<44} ", style="white")
            t.append(f"{h:>7.1f} ч\n", style="cyan")
    console.print(Panel(t, title=f"[bold]ВСЕ ИГРЫ ({len(games)})", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def show_candidates(cands: list[GameCandidate]) -> None:
    t = Text()
    for i, c in enumerate(cands, 1):
        t.append(f" [{i}] ", style="bold yellow")
        t.append(f"{c.name[:42]:<42} ", style="white")
        t.append(f"AppID {c.appid:<8} ", style="cyan")
        t.append(f"{c.price}\n", style="grey70")
    console.print(Panel(t, title="[bold]РЕЗУЛЬТАТЫ ПОИСКА", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def show_game_stats(stats: GameStats) -> None:
    stacked = console.width < 108
    img_w = max(32, min((console.width - 8) if stacked else 64, 70))
    img_h = max(5, min(12, console.height - 20))
    img = render_image(stats.header_image, max_width=img_w, max_height=img_h)

    t = Text()
    t.append(stats.name, style="bold bright_white")
    t.append(f"  ·  AppID {stats.appid}\n", style="grey70")
    if stats.description:
        t.append(stats.description + "\n", style="grey70 italic")
    t.append("\n")

    rows = [
        ("Релиз", stats.release_date),
        ("Разработчик", ", ".join(stats.developers) or "—"),
        ("Жанры", ", ".join(stats.genres) or "—"),
        ("Metacritic", str(stats.metacritic) if stats.metacritic else "—"),
        ("Онлайн сейчас", f"{stats.current_players:,}".replace(",", " ") if stats.current_players is not None else "—"),
        ("Отзывы", f"{stats.reviews_summary}" + (f" ({stats.reviews_positive}/{stats.reviews_total})" if stats.reviews_total else "")),
    ]
    if stats.playtime_hours is not None:
        tw = f"  (+{stats.playtime_2weeks_hours:.1f} ч за 2 нед)" if stats.playtime_2weeks_hours else ""
        rows.append(("Твои часы", f"{stats.playtime_hours:.1f} ч{tw}"))
    if stats.achievements_total:
        achieved = stats.achievements_achieved or 0
        pct = achieved / stats.achievements_total * 100
        rows.append(("Достижения", f"{achieved}/{stats.achievements_total} ({pct:.0f}%)"))
    for label, value in rows:
        t.append(f"{label:<17}", style="cyan")
        t.append(f"{value}\n", style="white")

    if stats.user_stats:
        t.append("\nТвои статы:\n", style="cyan bold")
        for k, v in stats.user_stats:
            t.append(f"  · {k}: ", style="grey70")
            t.append(f"{v}\n", style="white")

    if stats.achieved_names and (stats.achievements_total or 0) > 0:
        t.append("\nПолученные достижения:\n", style="cyan bold")
        for nm in stats.achieved_names[:5]:
            t.append(f"  · {nm}\n", style="green3")

    if stats.global_rarest:
        t.append("\nРедкие достижения (глобально):\n", style="cyan bold")
        for nm, pct in stats.global_rarest:
            t.append(f"  · {nm}: ", style="grey70")
            t.append(f"{pct:.2f}%\n", style="yellow")

    panel = Panel(t, title="[bold cyan]🎮 ИГРА", title_align="left",
                  border_style="cyan", box=box.ROUNDED, padding=(1, 2))

    if img:
        img_panel = Panel(Align.center(img), border_style="cyan", box=box.ROUNDED, padding=(1, 1))
        if stacked:
            console.print(Padding(img_panel, (1, 2)))
            console.print(Padding(panel, (0, 2)))
        else:
            grid = Table.grid(padding=(0, 1))
            grid.add_column()
            grid.add_column()
            grid.add_row(img_panel, panel)
            console.print(Padding(grid, (1, 2)))
    else:
        console.print(Padding(panel, (1, 2)))

def show_error(msg: str) -> None:
    console.print(Panel(Text(msg, style="red"), border_style="red", box=box.ROUNDED))
'''

FILES["main.py"] = r'''import argparse
import atexit
from rich.padding import Padding
from rich.prompt import Prompt

from config import settings
from storage.crypto import init_crypto
from storage.cache import Cache
from storage.cleanup import run_cleanup, purge_all
from clients.steam_web import SteamWebClient
from clients.steam_store import SteamStoreClient
from clients.steam_community import SteamCommunityClient
from clients.opendota import OpenDotaClient
from services.profile_service import ProfileService
from services.dota_service import DotaService
from services.game_service import GameService
from presenters.console import (
    console, show_banner, show_profile, show_dota, show_menu,
    show_owned_games, show_all_games_compact, show_candidates,
    show_game_stats, show_error,
)

def _ask(text: str, default: str = "") -> str | None:
    try:
        return Prompt.ask(text, default=default).strip()
    except (KeyboardInterrupt, EOFError):
        return None

def auto_clean(cache: Cache) -> None:
    try:
        run_cleanup(cache)
    except Exception:
        pass

def load_account(raw: str, profile_service, dota_service, game_service, cache: Cache, state: dict) -> bool:
    try:
        with console.status("[cyan]Резолвим Steam ID…", spinner="dots12"):
            steam_id = profile_service.resolve_steam_id(raw)
        with console.status("[cyan]Загружаем профиль Steam…", spinner="dots12"):
            profile = profile_service.get_profile(steam_id)
        with console.status("[cyan]Читаем библиотеку игр…", spinner="dots12"):
            owned = game_service.get_owned_games(steam_id)
        with console.status("[cyan]Тянем Dota 2…", spinner="dots12"):
            dota = dota_service.get_profile(steam_id)

        if owned:
            profile.games_count = len(owned)
            profile.total_playtime_hours = sum(g.minutes_total for g in owned) / 60

        state.update({
            "steam_id": steam_id,
            "profile": profile,
            "dota": dota,
            "owned": owned,
            "games_sort": "hours",
            "games_filter": "",
            "games_page": 1,
        })
        auto_clean(cache)
        return True
    except Exception as e:
        show_error(f"Ошибка: {e}")
        return False

def _filtered_sorted(state: dict) -> list:
    games = list(state.get("owned") or [])
    flt = (state.get("games_filter") or "").strip().lower()
    if flt:
        games = [g for g in games if flt in g.name.lower()]
    if state.get("games_sort") == "name":
        games.sort(key=lambda g: g.name.lower())
    else:
        games.sort(key=lambda g: g.minutes_total, reverse=True)
    return games

def show_selected_game(game_service, cache: Cache, state: dict, appid: int, owned=None) -> None:
    steam_id = state.get("steam_id")
    if owned is None:
        owned = next((g for g in (state.get("owned") or []) if g.appid == appid), None)
    with console.status("[cyan]Собираем статистику игры…", spinner="dots12"):
        stats = game_service.get_game_stats(steam_id, appid, owned=owned)
    show_game_stats(stats)
    auto_clean(cache)

def search_steam_flow(game_service, cache: Cache, state: dict) -> None:
    query = _ask("Название игры, AppID или ссылка SteamDB / Steam Store", default="")
    if not query:
        return
    with console.status("[cyan]Ищем игру…", spinner="dots12"):
        cands = game_service.search_candidates(query)
    if not cands:
        show_error("Игра не найдена")
        return
    if len(cands) == 1:
        cand = cands[0]
    else:
        show_candidates(cands)
        sel = _ask(f"Выбери игру [1..{len(cands)}]", default="1")
        if sel is None or not sel.isdigit() or not (1 <= int(sel) <= len(cands)):
            return
        cand = cands[int(sel) - 1]
    show_selected_game(game_service, cache, state, cand.appid)

def games_flow(game_service, cache: Cache, state: dict) -> None:
    if not state.get("owned"):
        console.print(Padding(
            "[yellow]Список игр пуст (профиль скрыт или Steam не отдал список). "
            "Можно найти игру вручную по AppID / названию.[/yellow]",
            (0, 2),
        ))
        search_steam_flow(game_service, cache, state)
        return

    while True:
        games = _filtered_sorted(state)
        page_size = max(8, min(22, console.height - 14))
        total = len(games)
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = max(1, min(int(state.get("games_page", 1)), total_pages))
        state["games_page"] = page
        offset = (page - 1) * page_size
        page_items = games[offset:offset + page_size]

        show_owned_games(
            page_items, offset, page, total_pages, total,
            state.get("games_sort", "hours"), state.get("games_filter", ""),
        )
        cmd = _ask("Команда или номер игры", default="B")
        if cmd is None:
            return
        low = cmd.lower()
        if low in ("b", "0", ""):
            return
        if low in ("n", "+", "next"):
            if page < total_pages:
                state["games_page"] = page + 1
            continue
        if low in ("p", "-", "prev"):
            if page > 1:
                state["games_page"] = page - 1
            continue
        if low == "o":
            state["games_sort"] = "name" if state.get("games_sort") == "hours" else "hours"
            state["games_page"] = 1
            continue
        if low == "f":
            new_flt = _ask("Фильтр по названию (пусто — сбросить)", default=state.get("games_filter", ""))
            if new_flt is not None:
                state["games_filter"] = new_flt
                state["games_page"] = 1
            continue
        if low == "s":
            search_steam_flow(game_service, cache, state)
            continue
        if low == "a":
            show_all_games_compact(games)
            sel = _ask(f"Введи глобальный номер игры (1..{len(games)}) или B", default="B")
            if sel is None or sel.lower() == "b":
                continue
            if sel.isdigit() and 1 <= int(sel) <= len(games):
                g = games[int(sel) - 1]
                show_selected_game(game_service, cache, state, g.appid, owned=g)
            else:
                show_error("Нет такого номера")
            continue
        if cmd.isdigit():
            idx = int(cmd)
            if 1 <= idx <= len(page_items):
                g = page_items[idx - 1]
                show_selected_game(game_service, cache, state, g.appid, owned=g)
            else:
                show_error(f"На этой странице номера 1..{len(page_items)}")
            continue
        show_error("Неизвестная команда")

def main() -> None:
    p = argparse.ArgumentParser(description="Steam Tracker")
    p.add_argument("steam_id", nargs="?", help="SteamID64 / vanity / URL Steam / URL SteamDB")
    p.add_argument("--game", help="Сразу показать статистику игры (AppID или название)")
    p.add_argument("--menu", action="store_true", help="Всегда открывать меню")
    p.add_argument("--no-anim", action="store_true", help="Отключить анимацию баннера")
    p.add_argument("--purge", action="store_true", help="Стереть кэш и все картинки и выйти")
    p.add_argument("--no-cleanup", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()

    try:
        crypto = init_crypto(settings.KEY_FILE)
    except Exception as e:
        show_error(f"Ошибка ключа шифрования: {e}")
        raise SystemExit(1)

    cache = Cache(
        settings.CACHE_DIR / "cache.enc",
        crypto,
        default_ttl=settings.CACHE_TTL,
        max_age_days=settings.CACHE_MAX_AGE_DAYS,
        max_entries=settings.CACHE_MAX_ENTRIES,
    )

    if args.purge:
        res = purge_all(cache)
        console.print(Padding(
            f"[bold green]✔ Очищено:[/bold green] кэш — {res['cache']} записей, картинки — {res['avatars']} файлов",
            (1, 2),
        ))
        return

    atexit.register(auto_clean, cache)
    auto_clean(cache)

    web = SteamWebClient(settings.STEAM_API_KEY, cache)
    store = SteamStoreClient(cache)
    community = SteamCommunityClient(cache)
    opendota = OpenDotaClient(cache)

    profile_service = ProfileService(web, community)
    dota_service = DotaService(opendota)
    game_service = GameService(web, store, community, dota_service)
    state = {"steam_id": None, "profile": None, "dota": None, "owned": []}

    if console.is_terminal:
        console.clear()
    show_banner(animated=not args.no_anim)

    if not settings.STEAM_API_KEY:
        console.print(Padding(
            "[yellow]⚠ API-ключ не указан: часы/игры/достижения берутся из открытого Steam XML/HTML, "
            "Dota 2 из OpenDota. Пароль Steam не нужен.[/yellow]",
            (0, 2),
        ))

    initial = args.steam_id or settings.STEAM_ID
    if not initial:
        raw = _ask("Вставь SteamID64, ник или ссылку (Steam / SteamDB)", default="")
        if raw is None or not raw:
            return
        initial = raw

    if not load_account(initial, profile_service, dota_service, game_service, cache, state):
        return

    if args.game and not args.menu:
        cands = game_service.search_candidates(args.game)
        if not cands:
            show_error("Игра не найдена")
            return
        cand = cands[0]
        show_selected_game(game_service, cache, state, cand.appid)
        return

    show_profile(state["profile"])
    show_dota(state["dota"])

    if args.steam_id and not args.menu:
        return

    while True:
        show_menu(state["steam_id"], state["profile"].persona_name)
        choice = _ask("Выбери действие", default="0")
        if choice is None or choice == "0":
            console.print("[grey50]Выход.[/grey50]")
            break
        if choice == "1":
            show_profile(state["profile"])
            show_dota(state["dota"])
            continue
        if choice == "2":
            games_flow(game_service, cache, state)
            continue
        if choice == "3":
            raw = _ask("Новый SteamID64 / SteamDB-ссылка / ник / ссылка Steam", default="")
            if raw:
                if load_account(raw, profile_service, dota_service, game_service, cache, state):
                    show_profile(state["profile"])
                    show_dota(state["dota"])
            continue
        show_error("Неизвестный пункт меню")

if __name__ == "__main__":
    main()
'''

for rel, content in FILES.items():
    safe_write(rel, content)

env_path = safe_path(".env")
if env_path.exists():
    lines = env_path.read_text(encoding="utf-8").splitlines()
    out = []
    seen = set()
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in ("IMAGE_MODE", "AVATAR_MAX_HEIGHT", "BANNER_MAX_HEIGHT"):
            continue
        out.append(line)
        seen.add(key)
    for k, v in (("IMAGE_MODE", "quadrant"), ("AVATAR_MAX_HEIGHT", "22"), ("BANNER_MAX_HEIGHT", "14")):
        if k not in seen:
            out.append(f"{k}={v}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")

for pyfile in ROOT.rglob("*.py"):
    if ".venv" in pyfile.parts or ".cache" in pyfile.parts:
        continue
    src = pyfile.read_text(encoding="utf-8")
    compile(src, str(pyfile), "exec")
    if pyfile.name == "__init__.py":
        continue
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = [n for n in node.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str))]
            if len(body) == 1 and isinstance(body[0], ast.Pass):
                raise RuntimeError(f"Пустая функция-заглушка: {pyfile}:{node.name}")
            if len(body) == 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and body[0].value.value is Ellipsis:
                raise RuntimeError(f"Пустая функция (...): {pyfile}:{node.name}")

print(f"✔ Обновлено файлов: {len(FILES)}, синтаксис и отсутствие пустых функций проверены")
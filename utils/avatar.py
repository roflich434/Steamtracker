import hashlib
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

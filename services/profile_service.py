import html
from datetime import datetime
from urllib.parse import urlparse

from models.profile import SteamProfile, STATUS_MAP
from utils.ids import is_steam64, is_steamdb_url, extract_steamdb

def _parse_member_since(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None

def _status_from_xml(state: str | None, in_game: str | None) -> str:
    if in_game:
        return f"🎮 {in_game}"
    s = (state or "").lower()
    if s == "online":
        return "🟢 Онлайн"
    if s == "in-game":
        return "🎮 В игре"
    return "⚫ Оффлайн"

class ProfileService:
    def __init__(self, web, community):
        self.web = web
        self.community = community

    def resolve_steam_id(self, identifier: str) -> str:
        identifier = identifier.strip()
        if not identifier or len(identifier) > 300:
            raise RuntimeError("Пустой или слишком длинный идентификатор")

        if is_steamdb_url(identifier):
            parsed = extract_steamdb(identifier)
            if parsed and parsed[0] == "user" and is_steam64(parsed[1]):
                return parsed[1]
            raise RuntimeError("SteamDB-ссылка должна быть вида https://steamdb.info/calculator/<steamid64>/")

        if is_steam64(identifier):
            return identifier

        if identifier.startswith(("http://", "https://")):
            u = urlparse(identifier)
            host = (u.hostname or "").lower()
            if host not in ("steamcommunity.com", "www.steamcommunity.com"):
                raise RuntimeError("Поддерживаются только ссылки steamcommunity.com")
            parts = [p for p in u.path.split("/") if p]
            if len(parts) >= 2 and parts[0] == "profiles":
                if is_steam64(parts[1]):
                    return parts[1]
                raise RuntimeError("Некорректный SteamID в ссылке")
            if len(parts) >= 2 and parts[0] == "id":
                resolved = self.community.resolve_vanity(parts[1])
                if is_steam64(resolved):
                    return resolved
                raise RuntimeError("Не удалось получить корректный SteamID")
            raise RuntimeError("Неизвестный формат ссылки Steam")

        resolved = self.community.resolve_vanity(identifier)
        if not is_steam64(resolved):
            raise RuntimeError("Не удалось получить корректный SteamID")
        return resolved

    def get_profile(self, steam_id: str) -> SteamProfile:
        if self.web.api_key:
            try:
                return self._full(steam_id)
            except Exception:
                return self._basic(steam_id)
        return self._basic(steam_id)

    def _full(self, steam_id: str) -> SteamProfile:
        s = self.web.get_player_summaries(steam_id)
        if not s:
            raise RuntimeError(f"Профиль не найден: {steam_id}")
        level = self.web.get_player_level(steam_id)
        games = self.web.get_owned_games(steam_id)
        games_list = games.get("games")
        if isinstance(games_list, list):
            total_hours = sum(g.get("playtime_forever", 0) for g in games_list) / 60
            games_count = games.get("game_count", len(games_list))
        else:
            total_hours = None
            games_count = games.get("game_count")

        created = datetime.fromtimestamp(s["timecreated"]) if s.get("timecreated") else None
        last_off = datetime.fromtimestamp(s["lastlogoff"]) if s.get("lastlogoff") else None
        game_now = html.unescape(s.get("gameextrainfo")) if s.get("gameextrainfo") else None
        if game_now:
            status_text = f"🎮 {game_now}"
        else:
            _, status_text = STATUS_MAP.get(s.get("personastate", 0), ("⚫", "Оффлайн"))

        avatar_full = s.get("avatarfull") or s.get("avatarmedium") or s.get("avatar") or ""
        avatar = s.get("avatarmedium") or s.get("avatar") or avatar_full
        return SteamProfile(
            steam_id=steam_id,
            persona_name=html.unescape(s.get("personaname") or "Unknown"),
            real_name=html.unescape(s.get("realname")) if s.get("realname") else None,
            profile_url=s.get("profileurl", ""),
            avatar=avatar,
            avatar_full=avatar_full,
            country=s.get("loccountrycode"),
            created=created,
            level=level,
            last_logoff=last_off,
            status=status_text,
            game_now=game_now,
            games_count=games_count,
            total_playtime_hours=total_hours,
        )

    def _basic(self, steam_id: str) -> SteamProfile:
        x = self.community.get_profile_xml(steam_id)
        if not x:
            raise RuntimeError(f"Профиль не найден: {steam_id}")
        in_game = html.unescape(x["in_game"]) if x.get("in_game") else None
        avatar_full = x.get("avatar_full") or x.get("avatar") or ""
        avatar = x.get("avatar") or avatar_full
        created = _parse_member_since(x.get("member_since"))
        return SteamProfile(
            steam_id=steam_id,
            persona_name=html.unescape(x.get("persona_name") or "Unknown"),
            real_name=html.unescape(x.get("real_name")) if x.get("real_name") else None,
            profile_url=f"https://steamcommunity.com/profiles/{steam_id}",
            avatar=avatar,
            avatar_full=avatar_full,
            country=html.unescape(x.get("location")) if x.get("location") else None,
            created=created,
            level=None,
            last_logoff=None,
            status=_status_from_xml(x.get("online_state"), in_game),
            game_now=in_game,
            games_count=None,
            total_playtime_hours=None,
        )

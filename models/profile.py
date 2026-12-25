from dataclasses import dataclass
from datetime import datetime

STATUS_MAP = {
    0: ("⚫", "Оффлайн"),
    1: ("🟢", "Онлайн"),
    2: ("🟡", "Занят"),
    3: ("🔴", "Нет на месте"),
    4: ("😴", "Спит"),
    5: ("🟢", "Хочет обменяться"),
    6: ("🟢", "Хочет поиграть"),
}

@dataclass
class SteamProfile:
    steam_id: str
    persona_name: str
    real_name: str | None
    profile_url: str
    avatar: str
    avatar_full: str
    country: str | None
    created: datetime | None
    level: int | None
    last_logoff: datetime | None
    status: str
    game_now: str | None
    games_count: int | None
    total_playtime_hours: float | None

from dataclasses import dataclass, field

@dataclass
class OwnedGame:
    appid: int
    name: str
    minutes_total: int
    minutes_2weeks: int

@dataclass
class GameCandidate:
    appid: int
    name: str
    price: str
    image: str

@dataclass
class GameStats:
    appid: int
    name: str
    description: str
    genres: list[str] = field(default_factory=list)
    developers: list[str] = field(default_factory=list)
    release_date: str = "—"
    metacritic: int | None = None
    header_image: str = ""
    current_players: int | None = None
    reviews_summary: str = "—"
    reviews_positive: int | None = None
    reviews_total: int | None = None
    playtime_hours: float | None = None
    playtime_2weeks_hours: float | None = None
    achievements_achieved: int | None = None
    achievements_total: int | None = None
    achieved_names: list[str] = field(default_factory=list)
    user_stats: list[tuple[str, str]] = field(default_factory=list)
    global_rarest: list[tuple[str, float]] = field(default_factory=list)

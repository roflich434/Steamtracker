from dataclasses import dataclass, field

RANK_NAMES = {
    1: "Herald", 2: "Guardian", 3: "Crusader", 4: "Archon",
    5: "Legend", 6: "Ancient", 7: "Divine", 8: "Immortal",
}
TIER_NAMES = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}
RANK_COLORS = {
    1: "grey50", 2: "grey70", 3: "green3", 4: "cyan",
    5: "yellow", 6: "magenta", 7: "red", 8: "bright_white",
}

@dataclass
class DotaHero:
    name: str
    games: int
    win: int

@dataclass
class DotaMatch:
    hero_name: str
    win: bool
    kills: int
    deaths: int
    assists: int
    duration: int
    start_time: int

@dataclass
class DotaProfile:
    steam_id32: int
    rank_tier: int | None
    leaderboard_rank: int | None
    mmr_estimate: int | None
    matches: int
    winrate: float | None
    top_heroes: list[DotaHero] = field(default_factory=list)
    recent_matches: list[DotaMatch] = field(default_factory=list)

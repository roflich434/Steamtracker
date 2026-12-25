from models.dota import DotaProfile, DotaHero, DotaMatch
from utils.ids import steam64_to_steam32

class DotaService:
    def __init__(self, opendota):
        self.opendota = opendota

    def get_profile(self, steam64: str) -> DotaProfile | None:
        try:
            sid32 = steam64_to_steam32(steam64)
            player = self.opendota.get_player(sid32)
            if not player or not player.get("profile"):
                return None
            wl = self.opendota.get_player_wl(sid32)
            heroes_raw = self.opendota.get_player_heroes(sid32)
            heroes_map = {h["id"]: h["localized_name"] for h in self.opendota.get_heroes()}
            top = []
            for h in sorted(heroes_raw, key=lambda x: x.get("games", 0), reverse=True)[:5]:
                top.append(DotaHero(
                    name=heroes_map.get(h["hero_id"], f"#{h['hero_id']}"),
                    games=h.get("games", 0),
                    win=h.get("win", 0),
                ))
            matches_raw = self.opendota.get_recent_matches(sid32) or []
            matches = []
            for m in matches_raw[:5]:
                hero_id = m.get("hero_id")
                player_slot = m.get("player_slot", 0)
                is_radiant = player_slot < 128
                won = bool(m.get("radiant_win")) == is_radiant
                matches.append(DotaMatch(
                    hero_name=heroes_map.get(hero_id, f"#{hero_id}"),
                    win=won,
                    kills=m.get("kills", 0),
                    deaths=m.get("deaths", 0),
                    assists=m.get("assists", 0),
                    duration=m.get("duration", 0),
                    start_time=m.get("start_time", 0),
                ))
            win_sum = wl.get("win", 0)
            lose_sum = wl.get("lose", 0)
            total = win_sum + lose_sum
            winrate = (win_sum / total * 100) if total else None
            mmr_est = player.get("mmr_estimate", {}).get("estimate") if isinstance(player.get("mmr_estimate"), dict) else None
            return DotaProfile(
                steam_id32=sid32,
                rank_tier=player.get("rank_tier"),
                leaderboard_rank=player.get("leaderboard_rank"),
                mmr_estimate=mmr_est,
                matches=total,
                winrate=winrate,
                top_heroes=top,
                recent_matches=matches,
            )
        except Exception:
            return None

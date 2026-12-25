from models.games import OwnedGame, GameCandidate, GameStats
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

from clients.base import BaseClient
from config import sources

class SteamWebClient(BaseClient):
    def __init__(self, api_key: str, cache=None):
        super().__init__(sources.STEAM_API, cache)
        self.api_key = api_key

    def _params(self, **kw) -> dict:
        return {"key": self.api_key, "format": "json", **kw}

    def get_player_summaries(self, steam_id: str) -> dict | None:
        data = self.get("/ISteamUser/GetPlayerSummaries/v2/",
                        params=self._params(steamids=steam_id))
        players = data.get("response", {}).get("players", [])
        return players[0] if players else None

    def get_player_level(self, steam_id: str) -> int | None:
        data = self.get("/IPlayerService/GetSteamLevel/v1/",
                        params=self._params(steamid=steam_id))
        return data.get("response", {}).get("player_level")

    def get_owned_games(self, steam_id: str) -> dict:
        data = self.get("/IPlayerService/GetOwnedGames/v1/",
                        params=self._params(steamid=steam_id,
                                            include_appinfo=1,
                                            include_played_free_games=1))
        return data.get("response", {})

    def get_current_players(self, appid: int) -> int | None:
        try:
            data = self.get("/ISteamUserStats/GetNumberOfCurrentPlayers/v1/",
                            params={"appid": appid, "format": "json"}, ttl=120)
            return data.get("response", {}).get("player_count")
        except Exception:
            return None

    def get_global_achievements(self, appid: int) -> list[dict]:
        try:
            data = self.get("/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/",
                            params={"gameid": appid, "format": "json"}, ttl=3600)
            return data.get("achievementpercentages", {}).get("achievements", []) or []
        except Exception:
            return []

    def get_player_achievements(self, steam_id: str, appid: int) -> dict:
        if not self.api_key:
            return {}
        try:
            data = self.get("/ISteamUserStats/GetPlayerAchievements/v1/",
                            params=self._params(steamid=steam_id, appid=appid))
            return data.get("playerstats", {}) or {}
        except Exception:
            return {}

    def get_user_stats_for_game(self, steam_id: str, appid: int) -> list[dict]:
        if not self.api_key:
            return []
        try:
            data = self.get("/ISteamUserStats/GetUserStatsForGame/v2/",
                            params=self._params(steamid=steam_id, appid=appid))
            return data.get("playerstats", {}).get("stats", []) or []
        except Exception:
            return []

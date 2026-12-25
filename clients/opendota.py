from clients.base import BaseClient
from config import sources

class OpenDotaClient(BaseClient):
    def __init__(self, cache=None):
        super().__init__(sources.OPENDOTA, cache)

    def get_player(self, steam_id32: int) -> dict:
        return self.get(f"/players/{steam_id32}")

    def get_player_wl(self, steam_id32: int) -> dict:
        return self.get(f"/players/{steam_id32}/wl")

    def get_player_heroes(self, steam_id32: int) -> list:
        return self.get(f"/players/{steam_id32}/heroes")

    def get_recent_matches(self, steam_id32: int) -> list:
        return self.get(f"/players/{steam_id32}/recentMatches")

    def get_heroes(self) -> list:
        return self.get("/heroes", ttl=86400)

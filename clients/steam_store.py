from clients.base import BaseClient
from config import sources

class SteamStoreClient(BaseClient):
    def __init__(self, cache=None):
        super().__init__(sources.STEAM_STORE, cache)

    def get_app_details(self, appid: int) -> dict | None:
        data = self.get("/api/appdetails", params={"appids": appid, "l": "russian", "cc": "RU"}, ttl=86400)
        entry = (data or {}).get(str(appid), {})
        if not entry.get("success"):
            return None
        return entry.get("data") or None

    def search_games(self, term: str) -> list[dict]:
        term = term.strip()[:80]
        if not term:
            return []
        data = self.get("/api/storesearch/", params={"term": term, "l": "russian", "cc": "RU"}, ttl=3600)
        return (data or {}).get("items", []) or []

    def get_app_reviews(self, appid: int) -> dict:
        base = {"json": 1, "language": "all", "filter": "all", "review_type": "all", "purchase_type": "all"}
        for num in (0, 1):
            try:
                data = self.get(f"/appreviews/{appid}", params={**base, "num_per_page": num}, ttl=3600)
                qs = (data or {}).get("query_summary") or {}
                if qs and qs.get("review_score_desc"):
                    return qs
                if qs and (qs.get("total_reviews") or qs.get("total_positive")):
                    return qs
            except Exception:
                continue
        return {}

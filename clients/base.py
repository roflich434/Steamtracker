import time
import requests
from config import settings

class BaseClient:
    def __init__(self, base_url: str, cache=None):
        self.base_url = base_url.rstrip("/")
        self.cache = cache
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "SteamTracker/2.0"

    def _cache_key(self, url: str, params: dict | None) -> str:
        return f"{url}?{sorted((params or {}).items())}"

    def get(self, path: str, params: dict | None = None, ttl: int | None = None):
        url = f"{self.base_url}{path}"
        key = self._cache_key(url, params)
        if self.cache:
            cached = self.cache.get(key, ttl=ttl)
            if cached is not None:
                return cached

        last_err = None
        for attempt in range(3):
            try:
                r = self.session.get(url, params=params, timeout=settings.TIMEOUT)
                r.raise_for_status()
                data = r.json()
                if self.cache:
                    self.cache.set(key, data)
                return data
            except Exception as e:
                last_err = e
                if attempt < 2:
                    time.sleep(1.5 ** attempt)
        raise last_err

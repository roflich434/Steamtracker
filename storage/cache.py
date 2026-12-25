import hashlib
import time
from pathlib import Path
from storage.crypto import Crypto

class Cache:
    def __init__(self, path: Path, crypto: Crypto,
                 default_ttl: int = 300, max_age_days: int = 14,
                 max_entries: int = 400):
        self.path = path
        self.crypto = crypto
        self.default_ttl = default_ttl
        self.max_age_days = max_age_days
        self.max_entries = max_entries
        self.data = {}
        self._load()

    def _load(self):
        if not self.path.exists():
            return
        try:
            self.data = self.crypto.decrypt_json(self.path.read_bytes())
        except Exception:
            self.data = {}

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            blob = self.crypto.encrypt_json(self.data)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_bytes(blob)
            try:
                tmp.chmod(0o600)
            except Exception:
                pass
            tmp.replace(self.path)
        except Exception:
            pass

    def cleanup(self) -> int:
        removed = 0
        for pattern in ("*.tmp", "*.part"):
            for f in self.path.parent.glob(pattern):
                try:
                    f.unlink()
                    removed += 1
                except Exception:
                    pass
        if self.max_age_days <= 0:
            return removed
        now = time.time()
        max_age = self.max_age_days * 86400
        for k, entry in list(self.data.items()):
            if now - entry.get("ts", 0) > max_age:
                del self.data[k]
                removed += 1
        if len(self.data) > self.max_entries:
            items = sorted(self.data.items(), key=lambda kv: kv[1].get("ts", 0))
            for k, _ in items[: len(self.data) - self.max_entries]:
                del self.data[k]
                removed += 1
        if removed:
            self._save()
        return removed

    def purge(self) -> int:
        n = len(self.data)
        self.data = {}
        for p in (self.path, self.path.with_suffix(self.path.suffix + ".tmp")):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        return n

    @staticmethod
    def _key(k: str) -> str:
        return hashlib.md5(k.encode()).hexdigest()

    def get(self, key: str, ttl: int | None = None):
        entry = self.data.get(self._key(key))
        if not entry:
            return None
        ttl = self.default_ttl if ttl is None else ttl
        if time.time() - entry.get("ts", 0) > ttl:
            return None
        return entry.get("v")

    def set(self, key: str, value) -> None:
        self.data[self._key(key)] = {"ts": time.time(), "v": value}
        if len(self.data) > self.max_entries:
            items = sorted(self.data.items(), key=lambda kv: kv[1].get("ts", 0))
            for k, _ in items[: len(self.data) - self.max_entries]:
                del self.data[k]
        self._save()

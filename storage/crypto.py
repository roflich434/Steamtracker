import json
import os
from pathlib import Path
from cryptography.fernet import Fernet

_instance = None

def _load_or_create_key(key_path: Path) -> bytes:
    env_key = os.getenv("MASTER_KEY", "").strip()
    if env_key:
        key = env_key.encode()
        try:
            Fernet(key)
        except Exception as exc:
            raise RuntimeError("MASTER_KEY в .env невалидный (нужен Fernet-ключ)") from exc
        return key

    if key_path.exists():
        try:
            key = key_path.read_bytes().strip()
            Fernet(key)
            return key
        except Exception:
            pass

    key = Fernet.generate_key()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(key)
    try:
        os.chmod(key_path, 0o600)
    except Exception:
        pass
    return key

class Crypto:
    def __init__(self, key: bytes):
        self._f = Fernet(key)

    def encrypt(self, data: bytes) -> bytes:
        return self._f.encrypt(data)

    def decrypt(self, blob: bytes) -> bytes:
        return self._f.decrypt(blob)

    def encrypt_json(self, obj) -> bytes:
        return self.encrypt(json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def decrypt_json(self, blob: bytes):
        return json.loads(self.decrypt(blob).decode("utf-8"))

def init_crypto(key_path: Path) -> Crypto:
    global _instance
    _instance = Crypto(_load_or_create_key(key_path))
    return _instance

def get_crypto() -> Crypto:
    if _instance is None:
        raise RuntimeError("Crypto не инициализирован")
    return _instance

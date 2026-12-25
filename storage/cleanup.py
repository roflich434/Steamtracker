from config import settings
from storage.cache import Cache
from utils.avatar import cleanup_avatars, purge_avatars

def run_cleanup(cache: Cache) -> dict:
    cache_removed = cache.cleanup()
    avatars_removed = cleanup_avatars(
        max_age_days=settings.AVATAR_MAX_AGE_DAYS,
        max_count=settings.AVATAR_MAX_COUNT,
    )
    return {"cache": cache_removed, "avatars": avatars_removed}

def purge_all(cache: Cache) -> dict:
    cache_removed = cache.purge()
    avatars_removed = purge_avatars()
    return {"cache": cache_removed, "avatars": avatars_removed}

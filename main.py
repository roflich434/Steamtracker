import os
import sys

if getattr(sys, "frozen", False) and hasattr(os, "add_dll_directory"):
    os.add_dll_directory(sys._MEIPASS)
    os.add_dll_directory(os.path.join(sys._MEIPASS, "cryptography", "hazmat", "bindings"))

import argparse
import atexit
from rich.padding import Padding
from rich.prompt import Prompt

from config import settings
from storage.crypto import init_crypto
from storage.cache import Cache
from storage.cleanup import run_cleanup, purge_all
from clients.steam_web import SteamWebClient
from clients.steam_store import SteamStoreClient
from clients.steam_community import SteamCommunityClient
from clients.opendota import OpenDotaClient
from services.profile_service import ProfileService
from services.dota_service import DotaService
from services.game_service import GameService
from presenters.console import (
    console, show_banner, show_profile, show_dota, show_menu,
    show_owned_games, show_all_games_compact, show_candidates,
    show_game_stats, show_error,
)

def _ask(text: str, default: str = "") -> str | None:
    try:
        return Prompt.ask(text, default=default).strip()
    except (KeyboardInterrupt, EOFError):
        return None

def auto_clean(cache: Cache) -> None:
    try:
        run_cleanup(cache)
    except Exception:
        pass

def load_account(raw: str, profile_service, dota_service, game_service, cache: Cache, state: dict) -> bool:
    try:
        with console.status("[cyan]Резолвим Steam ID…", spinner="dots12"):
            steam_id = profile_service.resolve_steam_id(raw)
        with console.status("[cyan]Загружаем профиль Steam…", spinner="dots12"):
            profile = profile_service.get_profile(steam_id)
        with console.status("[cyan]Читаем библиотеку игр…", spinner="dots12"):
            owned = game_service.get_owned_games(steam_id)
        with console.status("[cyan]Тянем Dota 2…", spinner="dots12"):
            dota = dota_service.get_profile(steam_id)

        if owned:
            profile.games_count = len(owned)
            profile.total_playtime_hours = sum(g.minutes_total for g in owned) / 60

        state.update({
            "steam_id": steam_id,
            "profile": profile,
            "dota": dota,
            "owned": owned,
            "games_sort": "hours",
            "games_filter": "",
            "games_page": 1,
        })
        auto_clean(cache)
        return True
    except Exception as e:
        show_error(f"Ошибка: {e}")
        return False

def _filtered_sorted(state: dict) -> list:
    games = list(state.get("owned") or [])
    flt = (state.get("games_filter") or "").strip().lower()
    if flt:
        games = [g for g in games if flt in g.name.lower()]
    if state.get("games_sort") == "name":
        games.sort(key=lambda g: g.name.lower())
    else:
        games.sort(key=lambda g: g.minutes_total, reverse=True)
    return games

def show_selected_game(game_service, cache: Cache, state: dict, appid: int, owned=None) -> None:
    steam_id = state.get("steam_id")
    if owned is None:
        owned = next((g for g in (state.get("owned") or []) if g.appid == appid), None)
    with console.status("[cyan]Собираем статистику игры…", spinner="dots12"):
        stats = game_service.get_game_stats(steam_id, appid, owned=owned)
    show_game_stats(stats)
    auto_clean(cache)

def search_steam_flow(game_service, cache: Cache, state: dict) -> None:
    query = _ask("Название игры, AppID или ссылка SteamDB / Steam Store", default="")
    if not query:
        return
    with console.status("[cyan]Ищем игру…", spinner="dots12"):
        cands = game_service.search_candidates(query)
    if not cands:
        show_error("Игра не найдена")
        return
    if len(cands) == 1:
        cand = cands[0]
    else:
        show_candidates(cands)
        sel = _ask(f"Выбери игру [1..{len(cands)}]", default="1")
        if sel is None or not sel.isdigit() or not (1 <= int(sel) <= len(cands)):
            return
        cand = cands[int(sel) - 1]
    show_selected_game(game_service, cache, state, cand.appid)

def games_flow(game_service, cache: Cache, state: dict) -> None:
    if not state.get("owned"):
        console.print(Padding(
            "[yellow]Список игр пуст (профиль скрыт или Steam не отдал список). "
            "Можно найти игру вручную по AppID / названию.[/yellow]",
            (0, 2),
        ))
        search_steam_flow(game_service, cache, state)
        return

    while True:
        games = _filtered_sorted(state)
        page_size = max(8, min(22, console.height - 14))
        total = len(games)
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = max(1, min(int(state.get("games_page", 1)), total_pages))
        state["games_page"] = page
        offset = (page - 1) * page_size
        page_items = games[offset:offset + page_size]

        show_owned_games(
            page_items, offset, page, total_pages, total,
            state.get("games_sort", "hours"), state.get("games_filter", ""),
        )
        cmd = _ask("Команда или номер игры", default="B")
        if cmd is None:
            return
        low = cmd.lower()
        if low in ("b", "0", ""):
            return
        if low in ("n", "+", "next"):
            if page < total_pages:
                state["games_page"] = page + 1
            continue
        if low in ("p", "-", "prev"):
            if page > 1:
                state["games_page"] = page - 1
            continue
        if low == "o":
            state["games_sort"] = "name" if state.get("games_sort") == "hours" else "hours"
            state["games_page"] = 1
            continue
        if low == "f":
            new_flt = _ask("Фильтр по названию (пусто — сбросить)", default=state.get("games_filter", ""))
            if new_flt is not None:
                state["games_filter"] = new_flt
                state["games_page"] = 1
            continue
        if low == "s":
            search_steam_flow(game_service, cache, state)
            continue
        if low == "a":
            show_all_games_compact(games)
            sel = _ask(f"Введи глобальный номер игры (1..{len(games)}) или B", default="B")
            if sel is None or sel.lower() == "b":
                continue
            if sel.isdigit() and 1 <= int(sel) <= len(games):
                g = games[int(sel) - 1]
                show_selected_game(game_service, cache, state, g.appid, owned=g)
            else:
                show_error("Нет такого номера")
            continue
        if cmd.isdigit():
            idx = int(cmd)
            if 1 <= idx <= len(page_items):
                g = page_items[idx - 1]
                show_selected_game(game_service, cache, state, g.appid, owned=g)
            else:
                show_error(f"На этой странице номера 1..{len(page_items)}")
            continue
        show_error("Неизвестная команда")

def main() -> None:
    p = argparse.ArgumentParser(description="Steam Tracker")
    p.add_argument("steam_id", nargs="?", help="SteamID64 / vanity / URL Steam / URL SteamDB")
    p.add_argument("--game", help="Сразу показать статистику игры (AppID или название)")
    p.add_argument("--menu", action="store_true", help="Всегда открывать меню")
    p.add_argument("--no-anim", action="store_true", help="Отключить анимацию баннера")
    p.add_argument("--purge", action="store_true", help="Стереть кэш и все картинки и выйти")
    p.add_argument("--no-cleanup", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()

    try:
        crypto = init_crypto(settings.KEY_FILE)
    except Exception as e:
        show_error(f"Ошибка ключа шифрования: {e}")
        raise SystemExit(1)

    cache = Cache(
        settings.CACHE_DIR / "cache.enc",
        crypto,
        default_ttl=settings.CACHE_TTL,
        max_age_days=settings.CACHE_MAX_AGE_DAYS,
        max_entries=settings.CACHE_MAX_ENTRIES,
    )

    if args.purge:
        res = purge_all(cache)
        console.print(Padding(
            f"[bold green]✔ Очищено:[/bold green] кэш — {res['cache']} записей, картинки — {res['avatars']} файлов",
            (1, 2),
        ))
        return

    atexit.register(auto_clean, cache)
    auto_clean(cache)

    web = SteamWebClient(settings.STEAM_API_KEY, cache)
    store = SteamStoreClient(cache)
    community = SteamCommunityClient(cache)
    opendota = OpenDotaClient(cache)

    profile_service = ProfileService(web, community)
    dota_service = DotaService(opendota)
    game_service = GameService(web, store, community, dota_service)
    state = {"steam_id": None, "profile": None, "dota": None, "owned": []}

    if console.is_terminal:
        console.clear()
    show_banner(animated=not args.no_anim)

    if not settings.STEAM_API_KEY:
        console.print(Padding(
            "[yellow]⚠ API-ключ не указан: часы/игры/достижения берутся из открытого Steam XML/HTML, "
            "Dota 2 из OpenDota. Пароль Steam не нужен.[/yellow]",
            (0, 2),
        ))

    initial = args.steam_id or settings.STEAM_ID
    if not initial:
        raw = _ask("Вставь SteamID64, ник или ссылку (Steam / SteamDB)", default="")
        if raw is None or not raw:
            return
        initial = raw

    if not load_account(initial, profile_service, dota_service, game_service, cache, state):
        return

    if args.game and not args.menu:
        cands = game_service.search_candidates(args.game)
        if not cands:
            show_error("Игра не найдена")
            return
        cand = cands[0]
        show_selected_game(game_service, cache, state, cand.appid)
        return

    show_profile(state["profile"])
    show_dota(state["dota"])

    if args.steam_id and not args.menu:
        return

    while True:
        show_menu(state["steam_id"], state["profile"].persona_name)
        choice = _ask("Выбери действие", default="0")
        if choice is None or choice == "0":
            console.print("[grey50]Выход.[/grey50]")
            break
        if choice == "1":
            show_profile(state["profile"])
            show_dota(state["dota"])
            continue
        if choice == "2":
            games_flow(game_service, cache, state)
            continue
        if choice == "3":
            raw = _ask("Новый SteamID64 / SteamDB-ссылка / ник / ссылка Steam", default="")
            if raw:
                if load_account(raw, profile_service, dota_service, game_service, cache, state):
                    show_profile(state["profile"])
                    show_dota(state["dota"])
            continue
        show_error("Неизвестный пункт меню")

if __name__ == "__main__":
    main()

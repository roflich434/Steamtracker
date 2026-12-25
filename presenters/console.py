import math
import time
from datetime import datetime

from rich.align import Align
from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from config import settings
from models.profile import SteamProfile
from models.dota import DotaProfile, RANK_NAMES, TIER_NAMES, RANK_COLORS
from models.games import GameStats, OwnedGame, GameCandidate
from utils.avatar import render_avatar, render_image

console = Console()

BANNER = r"""
 ___ _____ ___    _   __  __ 
/ __|_   _| __|  /_\ |  \/  |
\__ \ | | | _|  / _ \| |\/| |
|___/ |_| |___|/_/ \_\_|  |_|
   _____ ___    _   ___ _  _____ ___ 
  |_   _| _ \  /_\ / __| |/ / __| _ \
    | | |   / / _ \ (__| ' <| _||   /
    |_| |_|_\/_/ \_\___|_|\_\___|_|_\
""".strip("\n")

def _lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))

def gradient(text: str, c1=(0, 180, 255), c2=(255, 80, 180)) -> Text:
    result = Text()
    chars = [c for c in text if c != "\n"]
    n = max(1, len(chars) - 1)
    idx = 0
    for ch in text:
        if ch == "\n":
            result.append("\n")
            continue
        r, g, b = _lerp(c1, c2, idx / n)
        result.append(ch, style=f"rgb({r},{g},{b})")
        idx += 1
    return result

def pulse(t: float) -> str:
    r = int(128 + 127 * math.sin(t))
    g = int(128 + 127 * math.sin(t + 2.094))
    b = int(128 + 127 * math.sin(t + 4.189))
    return f"rgb({r},{g},{b})"

def fmt_date(dt: datetime | None) -> str:
    return dt.strftime("%d.%m.%Y") if dt else "—"

def fmt_duration(sec: int) -> str:
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"

def time_ago(ts: int) -> str:
    diff = int(time.time() - ts)
    if diff < 60:
        return "только что"
    if diff < 3600:
        return f"{diff // 60} мин назад"
    if diff < 86400:
        return f"{diff // 3600} ч назад"
    if diff < 86400 * 30:
        return f"{diff // 86400} дн назад"
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")

def show_banner(animated: bool = True) -> None:
    compact = console.width < 74 or console.height < 24
    if not animated or not console.is_terminal or compact:
        title = gradient(" STEAM TRACKER ", (0, 180, 255), (255, 80, 180)) if compact else Group(
            Text(BANNER, style="bold cyan"),
            Text(),
            gradient("STEAM TRACKER", (0, 180, 255), (255, 80, 180)),
        )
        panel = Panel(
            Align.center(title),
            border_style="cyan",
            box=box.DOUBLE_EDGE if not compact else box.ROUNDED,
            padding=(0, 2) if compact else (1, 4),
        )
        console.print(panel)
        return

    with Live(console=console, refresh_per_second=30) as live:
        for i in range(30):
            color = pulse(i * 0.16)
            panel = Panel(
                Align.center(Group(
                    Text(BANNER, style=f"bold {color}"),
                    Text(),
                    gradient("STEAM TRACKER", (0, 180, 255), (255, 80, 180)),
                )),
                border_style=color, box=box.DOUBLE_EDGE, padding=(1, 4),
            )
            live.update(panel)
            time.sleep(0.025)

def show_menu(steam_id: str | None, account_name: str | None) -> None:
    who = f"{account_name} ({steam_id})" if account_name and steam_id else (steam_id or "не выбран")
    lines = Text()
    lines.append(f"Аккаунт: {who}\n\n", style="bold cyan")
    lines.append("  [1] ", style="bold yellow")
    lines.append("Профиль Steam + Dota 2\n", style="white")
    lines.append("  [2] ", style="bold yellow")
    lines.append("Игры: полный список, выбор по цифре, статистика\n", style="white")
    lines.append("  [3] ", style="bold yellow")
    lines.append("Сменить аккаунт (SteamDB / SteamID64 / ник / ссылка)\n", style="white")
    lines.append("  [0] ", style="bold yellow")
    lines.append("Выход", style="white")
    console.print(Panel(lines, title="[bold]МЕНЮ", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def _avatar_dims(stacked: bool) -> tuple[int, int]:
    w = console.width
    h = console.height
    if settings.AVATAR_WIDTH > 0:
        preferred = settings.AVATAR_WIDTH
    else:
        preferred = int(w * (0.42 if stacked else 0.32))
    preferred = max(28, min(preferred, 56))
    max_h = max(8, min(settings.AVATAR_MAX_HEIGHT, h - 12))
    return preferred, max_h

def _build_info(profile: SteamProfile) -> Text:
    t = Text()
    t.append(profile.persona_name, style="bold bright_white")
    if profile.real_name:
        t.append(f"  ·  {profile.real_name}", style="grey70 italic")
    t.append("\n\n")
    rows = [
        ("SteamID", profile.steam_id),
        ("Страна", profile.country or "—"),
        ("Регистрация", fmt_date(profile.created)),
        ("Уровень", str(profile.level) if profile.level else "—"),
        ("Статус", profile.status),
    ]
    if profile.games_count is not None:
        rows.append(("Игр в библ.", str(profile.games_count)))
    if profile.total_playtime_hours is not None:
        rows.append(("Всего часов", f"{profile.total_playtime_hours:.0f} ч"))
    if profile.last_logoff:
        rows.append(("Последний вход", time_ago(int(profile.last_logoff.timestamp()))))
    for label, value in rows:
        t.append(f"{label:<17}", style="cyan")
        t.append(f"{value}\n", style="white")
    if profile.profile_url:
        display_url = profile.profile_url.replace("https://", "").replace("http://", "")
        t.append("\n")
        t.append(display_url, style=f"link {profile.profile_url} cyan underline")
    return t

def show_profile(profile: SteamProfile) -> None:
    stacked = console.width < 96
    width, max_h = _avatar_dims(stacked)
    avatar = render_avatar(profile.avatar_full or profile.avatar, width=width, max_height=max_h)
    info_panel = Panel(
        _build_info(profile),
        title="[bold cyan]◆ ПРОФИЛЬ", title_align="left",
        border_style="cyan", box=box.ROUNDED, padding=(1, 2),
    )
    if avatar:
        avatar_panel = Panel(
            Align.center(avatar),
            title="[bold cyan]◆ АВАТАР", title_align="left",
            border_style="cyan", box=box.ROUNDED, padding=(1, 1),
        )
        if stacked:
            grid = Table.grid(padding=(0, 1))
            grid.add_column()
            grid.add_column()
            grid.add_row(avatar_panel, info_panel)
            console.print(Padding(grid, (1, 2)))
        else:
            grid = Table.grid(padding=(0, 1))
            grid.add_column()
            grid.add_column()
            grid.add_row(avatar_panel, info_panel)
            console.print(Padding(grid, (1, 2)))
    else:
        console.print(Padding(info_panel, (1, 2)))

def _build_dota(dota: DotaProfile) -> Text:
    t = Text()
    if dota.rank_tier:
        rank = dota.rank_tier // 10
        tier = dota.rank_tier % 10
        color = RANK_COLORS.get(rank, "white")
        t.append("Ранг     ", style="cyan")
        t.append(f"{RANK_NAMES.get(rank, '?')} {TIER_NAMES.get(tier, '')}", style=f"bold {color}")
        if dota.leaderboard_rank:
            t.append(f"  ·  #{dota.leaderboard_rank}", style="bright_white")
        t.append("\n")
    else:
        t.append("Ранг     ", style="cyan")
        t.append("не откалиброван\n", style="grey50")
    if dota.mmr_estimate:
        t.append("MMR ~    ", style="cyan")
        t.append(f"{dota.mmr_estimate}\n", style="bold yellow")
    if dota.matches:
        t.append("Матчей   ", style="cyan")
        t.append(f"{dota.matches}\n", style="white")
    if dota.winrate is not None:
        t.append("Винрейт  ", style="cyan")
        wr_color = "green3" if dota.winrate >= 50 else "red"
        t.append(f"{dota.winrate:.1f}%\n", style=f"bold {wr_color}")
    if dota.top_heroes:
        t.append("\nТоп герои:\n", style="cyan bold")
        for i, h in enumerate(dota.top_heroes, 1):
            wr = (h.win / h.games * 100) if h.games else 0
            t.append(f"  {i}. ", style="cyan")
            t.append(f"{h.name:<20}", style="white")
            t.append(f"{h.games:>3} игр  ", style="grey70")
            t.append(f"({wr:.0f}%)\n", style="green3" if wr >= 50 else "red")
    if dota.recent_matches:
        t.append("\nПоследние матчи:\n", style="cyan bold")
        for m in dota.recent_matches:
            badge = Text("W" if m.win else "L", style="bold green3" if m.win else "bold red")
            t.append("  ")
            t.append_text(badge)
            t.append("  ")
            t.append(f"{m.hero_name:<18}", style="white")
            t.append(f" {m.kills:>2}/{m.deaths}/{m.assists:<2}  ", style="grey70")
            t.append(f"{fmt_duration(m.duration):>5}", style="grey70")
            t.append(f"  · {time_ago(m.start_time)}", style="grey50")
            t.append("\n")
    return t

def show_dota(dota: DotaProfile | None) -> None:
    if not dota:
        console.print(Padding(Panel(
            Text("Профиль Dota 2 не найден или скрыт.", style="grey70"),
            title="[bold]🎮 DOTA 2", title_align="left",
            border_style="grey50", box=box.ROUNDED,
        ), (1, 2)))
        return
    rank = (dota.rank_tier // 10) if dota.rank_tier else None
    border = RANK_COLORS.get(rank, "yellow") if rank else "yellow"
    console.print(Padding(Panel(
        _build_dota(dota),
        title="[bold]🎮 DOTA 2", title_align="left",
        border_style=border, box=box.ROUNDED, padding=(1, 2),
    ), (1, 2)))

def show_owned_games(page_items: list[OwnedGame], offset: int, page: int,
                     total_pages: int, total_games: int,
                     sort_mode: str, filter_text: str) -> None:
    t = Text()
    sort_label = "по часам" if sort_mode == "hours" else "по алфавиту"
    flt = f" · фильтр: '{filter_text}'" if filter_text else ""
    t.append(f"Стр. {page}/{max(1, total_pages)} · Всего: {total_games} · Сортировка: {sort_label}{flt}\n\n", style="grey70")
    if not page_items:
        t.append("Список пуст.\n", style="yellow")
    for i, g in enumerate(page_items, 1):
        global_num = offset + i
        hours = g.minutes_total / 60
        t.append(f" [{i:>2}] ", style="bold yellow")
        t.append(f"{global_num:>3}. ", style="grey50")
        t.append(f"{g.name[:40]:<40} ", style="white")
        t.append(f"{hours:>7.1f} ч", style="cyan")
        if g.minutes_2weeks > 0:
            t.append(f"  (+{g.minutes_2weeks / 60:.1f} ч / 2 нед)", style="grey70")
        t.append("\n")
    t.append("\n")
    t.append(" Команды: ", style="bold cyan")
    t.append("номер со страницы | ", style="white")
    t.append("[N]", style="bold yellow")
    t.append(" след · ", style="white")
    t.append("[P]", style="bold yellow")
    t.append(" пред · ", style="white")
    t.append("[A]", style="bold yellow")
    t.append(" весь список · ", style="white")
    t.append("[F]", style="bold yellow")
    t.append(" фильтр · ", style="white")
    t.append("[O]", style="bold yellow")
    t.append(" сорт · ", style="white")
    t.append("[S]", style="bold yellow")
    t.append(" поиск в Steam · ", style="white")
    t.append("[B]", style="bold yellow")
    t.append(" назад", style="white")
    console.print(Panel(t, title="[bold]ВЫБОР ИГРЫ", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def show_all_games_compact(games: list[OwnedGame]) -> None:
    t = Text()
    two_col = console.width >= 120
    if two_col:
        half = (len(games) + 1) // 2
        for i in range(half):
            g1 = games[i]
            h1 = g1.minutes_total / 60
            left = f"{i + 1:>3}. {g1.name[:36]:<36} {h1:>6.1f}ч"
            t.append(f" {left:<48}", style="white")
            j = i + half
            if j < len(games):
                g2 = games[j]
                h2 = g2.minutes_total / 60
                t.append(f" {j + 1:>3}. {g2.name[:36]:<36} {h2:>6.1f}ч", style="white")
            t.append("\n")
    else:
        for i, g in enumerate(games, 1):
            h = g.minutes_total / 60
            t.append(f" {i:>3}. ", style="bold yellow")
            t.append(f"{g.name[:44]:<44} ", style="white")
            t.append(f"{h:>7.1f} ч\n", style="cyan")
    console.print(Panel(t, title=f"[bold]ВСЕ ИГРЫ ({len(games)})", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def show_candidates(cands: list[GameCandidate]) -> None:
    t = Text()
    for i, c in enumerate(cands, 1):
        t.append(f" [{i}] ", style="bold yellow")
        t.append(f"{c.name[:42]:<42} ", style="white")
        t.append(f"AppID {c.appid:<8} ", style="cyan")
        t.append(f"{c.price}\n", style="grey70")
    console.print(Panel(t, title="[bold]РЕЗУЛЬТАТЫ ПОИСКА", title_align="left",
                        border_style="cyan", box=box.ROUNDED, padding=(1, 2)))

def show_game_stats(stats: GameStats) -> None:
    stacked = console.width < 108
    img_w = max(32, min((console.width - 8) if stacked else 64, 70))
    img_h = max(5, min(12, console.height - 20))
    img = render_image(stats.header_image, max_width=img_w, max_height=img_h)

    t = Text()
    t.append(stats.name, style="bold bright_white")
    t.append(f"  ·  AppID {stats.appid}\n", style="grey70")
    if stats.description:
        t.append(stats.description + "\n", style="grey70 italic")
    t.append("\n")

    rows = [
        ("Релиз", stats.release_date),
        ("Разработчик", ", ".join(stats.developers) or "—"),
        ("Жанры", ", ".join(stats.genres) or "—"),
        ("Metacritic", str(stats.metacritic) if stats.metacritic else "—"),
        ("Онлайн сейчас", f"{stats.current_players:,}".replace(",", " ") if stats.current_players is not None else "—"),
        ("Отзывы", f"{stats.reviews_summary}" + (f" ({stats.reviews_positive}/{stats.reviews_total})" if stats.reviews_total else "")),
    ]
    if stats.playtime_hours is not None:
        tw = f"  (+{stats.playtime_2weeks_hours:.1f} ч за 2 нед)" if stats.playtime_2weeks_hours else ""
        rows.append(("Твои часы", f"{stats.playtime_hours:.1f} ч{tw}"))
    if stats.achievements_total:
        achieved = stats.achievements_achieved or 0
        pct = achieved / stats.achievements_total * 100
        rows.append(("Достижения", f"{achieved}/{stats.achievements_total} ({pct:.0f}%)"))
    for label, value in rows:
        t.append(f"{label:<17}", style="cyan")
        t.append(f"{value}\n", style="white")

    if stats.user_stats:
        t.append("\nТвои статы:\n", style="cyan bold")
        for k, v in stats.user_stats:
            t.append(f"  · {k}: ", style="grey70")
            t.append(f"{v}\n", style="white")

    if stats.achieved_names and (stats.achievements_total or 0) > 0:
        t.append("\nПолученные достижения:\n", style="cyan bold")
        for nm in stats.achieved_names[:5]:
            t.append(f"  · {nm}\n", style="green3")

    if stats.global_rarest:
        t.append("\nРедкие достижения (глобально):\n", style="cyan bold")
        for nm, pct in stats.global_rarest:
            t.append(f"  · {nm}: ", style="grey70")
            t.append(f"{pct:.2f}%\n", style="yellow")

    panel = Panel(t, title="[bold cyan]🎮 ИГРА", title_align="left",
                  border_style="cyan", box=box.ROUNDED, padding=(1, 2))

    if img:
        img_panel = Panel(Align.center(img), border_style="cyan", box=box.ROUNDED, padding=(1, 1))
        if stacked:
            console.print(Padding(img_panel, (1, 2)))
            console.print(Padding(panel, (0, 2)))
        else:
            grid = Table.grid(padding=(0, 1))
            grid.add_column()
            grid.add_column()
            grid.add_row(img_panel, panel)
            console.print(Padding(grid, (1, 2)))
    else:
        console.print(Padding(panel, (1, 2)))

def show_error(msg: str) -> None:
    console.print(Panel(Text(msg, style="red"), border_style="red", box=box.ROUNDED))

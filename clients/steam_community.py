import html
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

from clients.base import BaseClient
from config import sources, settings

_VANITY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

def _text(node, tag, default=None):
    value = node.findtext(tag)
    if value is None:
        return default
    value = html.unescape(value).strip()
    return value or default

def _parse_float(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = html.unescape(str(value)).replace(",", ".").replace(" ", "").strip()
    try:
        return float(s)
    except Exception:
        return 0.0

class SteamCommunityClient(BaseClient):
    def __init__(self, cache=None):
        super().__init__(sources.STEAM_COMMUNITY, cache)
        self.session.headers["Accept-Language"] = "en-US,en;q=0.9,ru;q=0.8"

    def resolve_vanity(self, vanity: str) -> str:
        vanity = vanity.strip()
        if not _VANITY_RE.match(vanity):
            raise RuntimeError("Некорректный vanity-ник")
        safe = quote(vanity, safe="")
        url = f"{self.base_url}/id/{safe}/?xml=1"
        r = self.session.get(url, timeout=settings.TIMEOUT)
        r.raise_for_status()
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError as exc:
            raise RuntimeError(f"Не удалось разобрать XML для '{vanity}'") from exc
        steam_id = _text(root, "steamID64")
        if not steam_id or not steam_id.isdigit():
            raise RuntimeError(f"Не удалось найти SteamID по имени '{vanity}'")
        return steam_id

    def get_profile_xml(self, steam_id: str) -> dict | None:
        steam_id = str(steam_id).strip()
        if not steam_id.isdigit():
            return None
        url = f"{self.base_url}/profiles/{steam_id}?xml=1"
        r = self.session.get(url, timeout=settings.TIMEOUT)
        if r.status_code != 200:
            return None
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError:
            return None
        in_game = None
        in_game_el = root.find("inGameInfo")
        if in_game_el is not None:
            in_game = _text(in_game_el, "gameName")
        return {
            "persona_name": _text(root, "steamID", "Unknown"),
            "real_name": _text(root, "realname"),
            "avatar_full": _text(root, "avatarFull", "") or "",
            "avatar": _text(root, "avatarMedium", "") or "",
            "location": _text(root, "location"),
            "online_state": _text(root, "onlineState", "offline"),
            "in_game": in_game,
            "member_since": _text(root, "memberSince"),
        }

    def _fetch_games_xml(self, steam_id: str) -> list[dict]:
        url = f"{self.base_url}/profiles/{steam_id}/games/?tab=all&xml=1&l=english"
        try:
            r = self.session.get(url, timeout=max(settings.TIMEOUT, 20))
            if r.status_code != 200:
                return []
            root = ET.fromstring(r.text)
        except Exception:
            return []
        games_nodes = root.findall(".//game")
        out = []
        for g in games_nodes:
            appid_txt = g.findtext("appID") or g.findtext("appid")
            if not appid_txt or not appid_txt.strip().isdigit():
                continue
            name = html.unescape(g.findtext("name") or f"App {appid_txt}").strip()
            hours_total = _parse_float(g.findtext("hoursOnRecord") or g.findtext("hours"))
            hours_2w = _parse_float(g.findtext("hoursLast2Weeks") or g.findtext("hoursRecent"))
            out.append({
                "appid": int(appid_txt),
                "name": name,
                "minutes_total": int(round(hours_total * 60)),
                "minutes_2weeks": int(round(hours_2w * 60)),
            })
        return out

    def _extract_json_var(self, text: str, var_name: str):
        m = re.search(rf"(?:var\s+)?{re.escape(var_name)}\s*=\s*", text)
        if not m:
            return None
        i = m.end()
        n = len(text)
        if i >= n or text[i] not in "[{":
            return None
        open_ch = text[i]
        close_ch = "]" if open_ch == "[" else "}"
        depth = 0
        in_str = False
        esc = False
        quote_ch = ""
        j = i
        while j < n:
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == quote_ch:
                    in_str = False
            else:
                if ch in ('"', "'"):
                    in_str = True
                    quote_ch = ch
                elif ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                    if depth == 0:
                        raw = text[i:j + 1]
                        try:
                            return json.loads(raw)
                        except Exception:
                            raw_fixed = raw.replace("\\'", "'")
                            try:
                                return json.loads(raw_fixed)
                            except Exception:
                                return None
            j += 1
        return None

    def _fetch_games_html(self, steam_id: str) -> list[dict]:
        url = f"{self.base_url}/profiles/{steam_id}/games/?tab=all&l=english"
        try:
            r = self.session.get(url, timeout=max(settings.TIMEOUT, 20))
            if r.status_code != 200:
                return []
            page = r.text
        except Exception:
            return []

        out = []
        seen = set()

        rg_games = self._extract_json_var(page, "rgGames")
        if isinstance(rg_games, list):
            for item in rg_games:
                if not isinstance(item, dict):
                    continue
                appid = item.get("appid")
                if not isinstance(appid, int):
                    try:
                        appid = int(appid)
                    except Exception:
                        continue
                if appid in seen:
                    continue
                seen.add(appid)
                name = str(item.get("name") or f"App {appid}").strip()
                hours_total = _parse_float(
                    item.get("hours")
                    or item.get("hours_forever")
                    or item.get("hoursOnRecord")
                    or 0
                )
                hours_2w = _parse_float(
                    item.get("hoursLast2Weeks")
                    or item.get("hours_2weeks")
                    or 0
                )
                out.append({
                    "appid": appid,
                    "name": name,
                    "minutes_total": int(round(hours_total * 60)),
                    "minutes_2weeks": int(round(hours_2w * 60)),
                })

        if not out:
            app_info = self._extract_json_var(page, "g_rgAppInfo")
            if isinstance(app_info, dict):
                for key, item in app_info.items():
                    if not isinstance(item, dict):
                        continue
                    try:
                        appid = int(item.get("appid") or key)
                    except Exception:
                        continue
                    if appid in seen:
                        continue
                    seen.add(appid)
                    name = str(item.get("name") or f"App {appid}").strip()
                    out.append({
                        "appid": appid,
                        "name": name,
                        "minutes_total": 0,
                        "minutes_2weeks": 0,
                    })

        if not out:
            for m in re.finditer(
                r'"appid"\s*:\s*(\d+)\s*,\s*"name"\s*:\s*"((?:\\.|[^"\\])*)"'
                r'(?:[^{}]*?"hours(?:_forever|OnRecord)?"\s*:\s*"?([\d.,]+)"?)?',
                page,
            ):
                try:
                    appid = int(m.group(1))
                except Exception:
                    continue
                if appid in seen:
                    continue
                seen.add(appid)
                try:
                    name = json.loads(f'"{m.group(2)}"')
                except Exception:
                    name = m.group(2)
                hours_total = _parse_float(m.group(3) or 0)
                out.append({
                    "appid": appid,
                    "name": name.strip() or f"App {appid}",
                    "minutes_total": int(round(hours_total * 60)),
                    "minutes_2weeks": 0,
                })

        return out

    def get_games_list(self, steam_id: str) -> list[dict]:
        steam_id = str(steam_id).strip()
        if not steam_id.isdigit():
            return []
        games = self._fetch_games_xml(steam_id)
        if not games:
            games = self._fetch_games_html(steam_id)
        return games

    def get_stats_xml(self, steam_id: str, appid: int) -> dict:
        steam_id = str(steam_id).strip()
        if not steam_id.isdigit():
            return {}
        url = f"{self.base_url}/profiles/{steam_id}/stats/{appid}/?xml=1&l=english"
        res = {
            "hours": None,
            "hours_2weeks": None,
            "achievements_achieved": None,
            "achievements_total": None,
            "achieved_names": [],
            "stats": [],
        }
        try:
            r = self.session.get(url, timeout=max(settings.TIMEOUT, 15))
            if r.status_code == 200:
                root = ET.fromstring(r.text)
                for tag in ("hours", "hoursOnRecord"):
                    el = root.find(f".//{tag}")
                    if el is not None and el.text:
                        res["hours"] = _parse_float(el.text)
                        break
                for tag in ("hoursRecent", "hoursLast2Weeks"):
                    el = root.find(f".//{tag}")
                    if el is not None and el.text:
                        res["hours_2weeks"] = _parse_float(el.text)
                        break
                ach_els = root.findall(".//achievements/achievement")
                if ach_els:
                    res["achievements_total"] = len(ach_els)
                    closed = 0
                    names = []
                    for a in ach_els:
                        is_closed = (
                            a.attrib.get("closed") == "1"
                            or a.findtext("achieved") in ("1", "true", "True")
                            or a.find("iconClosed") is not None
                        )
                        if is_closed:
                            closed += 1
                            nm = html.unescape(a.attrib.get("name") or a.findtext("name") or "").strip()
                            if nm:
                                names.append(nm)
                    res["achievements_achieved"] = closed
                    res["achieved_names"] = names[:6]
                parsed = []
                for s in root.findall(".//stats/stat"):
                    nm = s.attrib.get("name") or s.findtext("name") or ""
                    val = s.attrib.get("value") or s.findtext("value") or (s.text or "")
                    nm = html.unescape(str(nm)).replace("_", " ").strip()
                    val = html.unescape(str(val)).strip()
                    if nm and val:
                        parsed.append((nm[:24], val[:24]))
                res["stats"] = parsed[:12]
        except Exception:
            pass

        if res["achievements_total"] is None:
            html_url = f"{self.base_url}/profiles/{steam_id}/stats/{appid}/?tab=achievements&l=english"
            try:
                r2 = self.session.get(html_url, timeout=max(settings.TIMEOUT, 15))
                if r2.status_code == 200:
                    page = r2.text
                    rg_ach = self._extract_json_var(page, "g_rgAchievements")
                    if isinstance(rg_ach, dict):
                        total = rg_ach.get("total")
                        closed = rg_ach.get("closed")
                        ach_list = rg_ach.get("achievements") or []
                        if isinstance(total, int) and total > 0:
                            res["achievements_total"] = total
                            res["achievements_achieved"] = int(closed or 0)
                        names = []
                        if isinstance(ach_list, list):
                            for a in ach_list:
                                if not isinstance(a, dict):
                                    continue
                                if a.get("closed") in (1, True, "1"):
                                    nm = str(a.get("name") or "").strip()
                                    if nm:
                                        names.append(nm)
                        if names:
                            res["achieved_names"] = names[:6]
            except Exception:
                pass
        return res

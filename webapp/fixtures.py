import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

API_BASE = "https://api.football-data.org/v4"
MILLWALL_TEAM_ID = "384"
COMPETITION = "ELC"
UK_TZ = ZoneInfo("Europe/London")

CACHE_TTL_SECONDS = 20 * 60
_cache: dict = {}


def _api_key() -> str | None:
    return os.environ.get("FOOTBALL_DATA_API_KEY")


def _get_json(path: str) -> dict | None:
    key = _api_key()
    if not key:
        return None
    request = urllib.request.Request(f"{API_BASE}{path}", headers={"X-Auth-Token": key})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None


def _cached(key: str, fetch_fn):
    now = time.time()
    entry = _cache.get(key)
    if entry and now - entry["fetched_at"] < CACHE_TTL_SECONDS:
        return entry["value"]

    value = fetch_fn()
    if value is not None:
        _cache[key] = {"value": value, "fetched_at": now}
        return value
    return entry["value"] if entry else None


def _clean_team_name(name: str) -> str:
    return name.replace(" FC", "").replace(" AFC", "").strip()


def _to_uk(utc_date: str) -> tuple[str, str]:
    dt = datetime.fromisoformat(utc_date.replace("Z", "+00:00")).astimezone(UK_TZ)
    return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%S")


def _fetch_scheduled() -> list[dict] | None:
    data = _get_json(
        f"/teams/{MILLWALL_TEAM_ID}/matches?status=SCHEDULED&competitions={COMPETITION}&limit=10"
    )
    if data is None:
        return None

    matches = []
    for m in data.get("matches", []):
        date, kickoff_time = _to_uk(m["utcDate"])
        matches.append(
            {
                "home_team": _clean_team_name(m["homeTeam"]["name"]),
                "away_team": _clean_team_name(m["awayTeam"]["name"]),
                "date": date,
                "time": kickoff_time,
            }
        )
    return matches


def _fetch_last_result() -> dict | None:
    data = _get_json(
        f"/teams/{MILLWALL_TEAM_ID}/matches?status=FINISHED&competitions={COMPETITION}&limit=5"
    )
    if data is None:
        return None

    matches = data.get("matches", [])
    if not matches:
        return None

    m = matches[-1]
    home_score = m["score"]["fullTime"]["home"]
    away_score = m["score"]["fullTime"]["away"]
    if home_score is None or away_score is None:
        return None

    date, _ = _to_uk(m["utcDate"])
    return {
        "home_team": _clean_team_name(m["homeTeam"]["name"]),
        "away_team": _clean_team_name(m["awayTeam"]["name"]),
        "home_score": home_score,
        "away_score": away_score,
        "date": date,
    }


def get_next_fixture(team_id: str = MILLWALL_TEAM_ID) -> dict | None:
    matches = _cached("scheduled", _fetch_scheduled)
    if not matches:
        return None
    return {**matches[0], "venue": "", "league": "EFL Championship"}


def get_fixture_after(home: str, away: str) -> dict | None:
    """Pure look-ahead: given a fixture's teams, find the next scheduled
    league match after it. Not used for opening matches automatically -
    just an informational preview."""
    matches = _cached("scheduled", _fetch_scheduled)
    if not matches:
        return None

    home_l, away_l = home.lower(), away.lower()
    for i, m in enumerate(matches):
        if {m["home_team"].lower(), m["away_team"].lower()} == {home_l, away_l}:
            return matches[i + 1] if i + 1 < len(matches) else None
    return None


def get_last_result(team_id: str = MILLWALL_TEAM_ID) -> dict | None:
    return _cached("last_result", _fetch_last_result)

import json
import urllib.error
import urllib.request

API_BASE = "https://www.thesportsdb.com/api/v1/json/3"
MILLWALL_TEAM_ID = "133634"


def get_next_fixture(team_id: str = MILLWALL_TEAM_ID) -> dict | None:
    url = f"{API_BASE}/eventsnext.php?id={team_id}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None

    events = data.get("events")
    if not events:
        return None

    event = events[0]
    return {
        "home_team": event.get("strHomeTeam"),
        "away_team": event.get("strAwayTeam"),
        "date": event.get("dateEvent"),
        "time": event.get("strTime"),
        "venue": event.get("strVenue"),
        "league": event.get("strLeague"),
    }


def get_last_result(team_id: str = MILLWALL_TEAM_ID) -> dict | None:
    url = f"{API_BASE}/eventslast.php?id={team_id}"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None

    results = data.get("results")
    if not results:
        return None

    event = results[0]
    home_score = event.get("intHomeScore")
    away_score = event.get("intAwayScore")
    if home_score is None or away_score is None:
        return None

    return {
        "home_team": event.get("strHomeTeam"),
        "away_team": event.get("strAwayTeam"),
        "home_score": int(home_score),
        "away_score": int(away_score),
        "date": event.get("dateEvent"),
    }

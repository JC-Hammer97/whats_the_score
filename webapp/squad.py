import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://en.wikipedia.org/w/api.php"
PAGE_TITLE = "Millwall F.C."
SECTION_NAME = "Current squad"
USER_AGENT = "MillwallPredictor/1.0 (small friend-group prediction app; no contact on file)"

BLOCK_RE = re.compile(r"\{\{[Ff]s player\|(.*?)\}\}")
NAME_RE = re.compile(r"name=(\[\[.*?\]\])")
POS_RE = re.compile(r"\bpos=([A-Za-z]+)")
NO_RE = re.compile(r"\bno=(\d+)")

_cache: dict = {"squad": [], "fetched_at": 0.0}
CACHE_TTL_SECONDS = 6 * 60 * 60


def _get_json(params: dict) -> dict | None:
    url = API_BASE + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None


def _display_name(wikilink: str) -> str:
    inner = wikilink.strip("[]")
    if "|" in inner:
        _target, display = inner.split("|", 1)
        return display.strip()
    return re.sub(r"\s*\([^)]*\)\s*$", "", inner).strip()


def _fetch_squad() -> list[dict] | None:
    sections = _get_json(
        {"action": "parse", "page": PAGE_TITLE, "prop": "sections", "format": "json"}
    )
    if sections is None:
        return None

    section_index = None
    for section in sections.get("parse", {}).get("sections", []):
        if section.get("line") == SECTION_NAME:
            section_index = section.get("index")
            break
    if section_index is None:
        return None

    parsed = _get_json(
        {
            "action": "parse",
            "page": PAGE_TITLE,
            "section": section_index,
            "prop": "wikitext",
            "format": "json",
        }
    )
    if parsed is None:
        return None

    wikitext = parsed.get("parse", {}).get("wikitext", {}).get("*", "")
    if not wikitext:
        return None

    players = []
    seen = set()
    for block in BLOCK_RE.finditer(wikitext):
        params = block.group(1)
        name_match = NAME_RE.search(params)
        if not name_match:
            continue
        name = _display_name(name_match.group(1))
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())

        pos_match = POS_RE.search(params)
        no_match = NO_RE.search(params)
        players.append(
            {
                "name": name,
                "position": pos_match.group(1).upper() if pos_match else "",
                "number": int(no_match.group(1)) if no_match else None,
            }
        )

    return players


POSITION_ORDER = ["GK", "DF", "MF", "FW"]
POSITION_LABELS = {"GK": "Goalkeepers", "DF": "Defenders", "MF": "Midfielders", "FW": "Forwards"}


def group_by_position(players: list[dict]) -> list[tuple[str, list[dict]]]:
    groups: dict[str, list[dict]] = {}
    for p in players:
        groups.setdefault(p["position"], []).append(p)

    ordered = []
    for code in POSITION_ORDER:
        if code in groups:
            ordered.append((POSITION_LABELS[code], groups.pop(code)))
    for code, remaining in groups.items():
        ordered.append((POSITION_LABELS.get(code, "Other"), remaining))
    return ordered


def get_squad() -> list[dict]:
    now = time.time()
    if _cache["squad"] and now - _cache["fetched_at"] < CACHE_TTL_SECONDS:
        return _cache["squad"]

    players = _fetch_squad()
    if players:
        _cache["squad"] = players
        _cache["fetched_at"] = now
        return players

    return _cache["squad"]


if __name__ == "__main__":
    for p in get_squad():
        print(p)

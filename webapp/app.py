import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from fixtures import get_last_result, get_next_fixture
from scoring import score_prediction
from squad import get_squad, group_by_position

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("DB_PATH", BASE_DIR / "predictor.db"))
SCHEMA_PATH = BASE_DIR / "schema.sql"

MAX_NAME_LEN = 40
MAX_TEAM_LEN = 60
MAX_NOTE_LEN = 160
MAX_SCORER_LEN = 40
MAX_SCORERS = 15
MAX_SCORE = 30
MIN_PIN_LEN = 4
MAX_PIN_LEN = 40

# Millwall play in England, so kickoff times (both from the API and typed in
# by the admin) are treated as UK local time rather than UTC.
KICKOFF_TZ = ZoneInfo("Europe/London")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "millwall")

# Fly.io sits in front of this app as a reverse proxy - without this, every
# request looks like it comes from Fly's proxy IP, not the real visitor,
# which would make IP-based rate limiting either useless or block everyone
# as one client.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["60 per minute", "600 per hour"],
    storage_uri="memory://",
)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.executescript(SCHEMA_PATH.read_text())
        _migrate(db)


def _migrate(db) -> None:
    columns = {row[1] for row in db.execute("PRAGMA table_info(matches)")}
    if "kickoff_at" not in columns:
        db.execute("ALTER TABLE matches ADD COLUMN kickoff_at TEXT")
        db.commit()


def parse_kickoff_input(raw: str) -> str | None:
    """Parse an <input type="datetime-local"> value (e.g. "2026-08-29T15:00")
    as UK local time and return it as an ISO string, or None if blank/invalid."""
    raw = raw.strip()
    if not raw:
        return None
    try:
        naive = datetime.strptime(raw, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return naive.replace(tzinfo=KICKOFF_TZ).isoformat()


def parse_fixture_kickoff(fixture: dict) -> str | None:
    """Same idea, but from TheSportsDB's separate date/time fields."""
    try:
        naive = datetime.strptime(f"{fixture['date']} {fixture['time']}", "%Y-%m-%d %H:%M:%S")
    except (ValueError, KeyError, TypeError):
        return None
    return naive.replace(tzinfo=KICKOFF_TZ).isoformat()


def predictions_open(match) -> bool:
    if not match or match["status"] != "open":
        return False
    kickoff_at = match["kickoff_at"]
    if not kickoff_at:
        return True
    try:
        kickoff = datetime.fromisoformat(kickoff_at)
    except ValueError:
        return True
    return datetime.now(KICKOFF_TZ) < kickoff


def parse_score(raw: str) -> int | None:
    raw = raw.strip()
    if not raw.isdigit() or len(raw) > 2:
        return None
    value = int(raw)
    return value if value <= MAX_SCORE else None


def parse_scorers(raw: str) -> list[str]:
    scorers = [s.strip()[:MAX_SCORER_LEN] for s in raw.split(",") if s.strip()]
    return scorers[:MAX_SCORERS]


def join_scorers(scorers: list[str]) -> str:
    return ";".join(scorers)


def split_scorers(raw: str) -> list[str]:
    return [s for s in (raw or "").split(";") if s]


def current_match(db):
    return db.execute("SELECT * FROM matches ORDER BY id DESC LIMIT 1").fetchone()


def match_predictions(db, match_id):
    return db.execute(
        "SELECT * FROM predictions WHERE match_id = ? ORDER BY submitted_at", (match_id,)
    ).fetchall()


def match_actual(match) -> dict:
    return {
        "home": match["result_home"],
        "away": match["result_away"],
        "scorers": split_scorers(match["result_scorers"]),
    }


def prediction_dict(row) -> dict:
    return {"home": row["home"], "away": row["away"], "scorers": split_scorers(row["scorers"])}


def leaderboard_rows(db):
    totals: dict[str, int] = {}
    for m in db.execute("SELECT * FROM matches WHERE status = 'final'").fetchall():
        actual = match_actual(m)
        for p in match_predictions(db, m["id"]):
            totals[p["user"]] = totals.get(p["user"], 0) + score_prediction(
                prediction_dict(p), actual
            )
    rows = [{"user": user, "points": points} for user, points in totals.items()]
    rows.sort(key=lambda r: (-r["points"], r["user"].lower()))
    return rows


def is_admin() -> bool:
    return bool(session.get("is_admin"))


@app.route("/")
def index():
    db = get_db()
    match = current_match(db)
    predictions = match_predictions(db, match["id"]) if match else []

    scored = []
    if match and match["status"] == "final":
        actual = match_actual(match)
        for p in predictions:
            pred = prediction_dict(p)
            scored.append(
                {
                    "user": p["user"],
                    "home": pred["home"],
                    "away": pred["away"],
                    "scorers": pred["scorers"],
                    "points": score_prediction(pred, actual),
                }
            )
        scored.sort(key=lambda r: (-r["points"], r["user"].lower()))

    history = db.execute(
        "SELECT * FROM matches WHERE status = 'final' ORDER BY id DESC"
    ).fetchall()

    saved_name = request.cookies.get("predictor_name", "")
    my_prediction = None
    if match and saved_name:
        for p in predictions:
            if p["user"].lower() == saved_name.lower():
                my_prediction = prediction_dict(p)
                break

    return render_template(
        "index.html",
        match=match,
        open_for_predictions=predictions_open(match),
        predictions=predictions,
        scored=scored,
        leaderboard=leaderboard_rows(db),
        history=history,
        saved_name=saved_name,
        my_prediction=my_prediction,
        squad_groups=group_by_position(get_squad()),
    )


@app.route("/predict", methods=["POST"])
@limiter.limit("10 per minute")
def predict():
    db = get_db()
    match = current_match(db)
    if not predictions_open(match):
        flash("Predictions are closed for this match - kick-off has passed.", "error")
        return redirect(url_for("index"))

    user = request.form.get("user", "").strip()[:MAX_NAME_LEN]
    pin = request.form.get("pin", "").strip()[:MAX_PIN_LEN]
    home = parse_score(request.form.get("home", ""))
    away = parse_score(request.form.get("away", ""))
    scorer = request.form.get("scorer", "").strip()[:MAX_SCORER_LEN]
    scorers = [scorer] if scorer else []

    if not user or home is None or away is None:
        flash(f"Enter your name and a whole-number score (0-{MAX_SCORE}).", "error")
        return redirect(url_for("index"))

    existing_user = db.execute(
        "SELECT * FROM users WHERE name = ? COLLATE NOCASE", (user,)
    ).fetchone()
    if existing_user:
        if not pin or not check_password_hash(existing_user["pin_hash"], pin):
            flash(
                f"Wrong PIN for '{existing_user['name']}'. If that's not your name, "
                "use a different one - if it is and you forgot your PIN, ask the admin to reset it.",
                "error",
            )
            return redirect(url_for("index"))
    else:
        if len(pin) < MIN_PIN_LEN:
            flash(f"Choose a PIN ({MIN_PIN_LEN}+ characters) to protect this name - you'll enter it again next time.", "error")
            return redirect(url_for("index"))
        db.execute(
            "INSERT INTO users (name, pin_hash) VALUES (?, ?)",
            (user, generate_password_hash(pin)),
        )

    existing = db.execute(
        "SELECT id FROM predictions WHERE match_id = ? AND user = ? COLLATE NOCASE",
        (match["id"], user),
    ).fetchone()
    if existing:
        db.execute("DELETE FROM predictions WHERE id = ?", (existing["id"],))

    db.execute(
        "INSERT INTO predictions (match_id, user, home, away, scorers, submitted_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            match["id"],
            user,
            home,
            away,
            join_scorers(scorers),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    db.commit()

    flash("Prediction saved.", "info")
    resp = redirect(url_for("index"))
    resp.set_cookie("predictor_name", user, max_age=60 * 60 * 24 * 365)
    return resp


@app.route("/admin/login", methods=["GET", "POST"])
@limiter.limit("5 per 15 minutes", methods=["POST"])
def admin_login():
    if request.method == "POST":
        if request.form.get("password") == ADMIN_PASSWORD:
            session["is_admin"] = True
            return redirect(url_for("admin"))
        flash("Wrong password.", "error")
    return render_template("login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("index"))


@app.route("/admin")
def admin():
    if not is_admin():
        return redirect(url_for("admin_login"))

    db = get_db()
    match = current_match(db)
    open_now = bool(match and match["status"] == "open")
    next_week = (match["week"] + 1) if match else 1

    fixture_prefill = None
    result_prefill = None
    if request.args.get("fetch") == "1":
        if open_now:
            result_prefill = get_last_result()
            if result_prefill is None:
                flash("Couldn't fetch the last result - enter it manually.", "error")
        else:
            fixture_prefill = get_next_fixture()
            if fixture_prefill is None:
                flash("Couldn't fetch the next fixture - enter it manually.", "error")

    registered_users = db.execute("SELECT name FROM users ORDER BY name COLLATE NOCASE").fetchall()

    return render_template(
        "admin.html",
        match=match,
        open_now=open_now,
        next_week=next_week,
        fixture_prefill=fixture_prefill,
        result_prefill=result_prefill,
        predictions=match_predictions(db, match["id"]) if match else [],
        registered_users=registered_users,
        squad_groups=group_by_position(get_squad()),
    )


@app.route("/admin/reset-pin", methods=["POST"])
def reset_pin():
    if not is_admin():
        return redirect(url_for("admin_login"))

    name = request.form.get("name", "").strip()
    db = get_db()
    result = db.execute("DELETE FROM users WHERE name = ? COLLATE NOCASE", (name,))
    db.commit()
    if result.rowcount:
        flash(f"PIN reset for '{name}' - they'll set a new one next time they predict.", "info")
    else:
        flash(f"No registered player found matching '{name}'.", "error")
    return redirect(url_for("admin"))


@app.route("/admin/set-kickoff", methods=["POST"])
def set_kickoff():
    if not is_admin():
        return redirect(url_for("admin_login"))

    db = get_db()
    match = current_match(db)
    if not match or match["status"] != "open":
        flash("No open match to set a kick-off time for.", "error")
        return redirect(url_for("admin"))

    kickoff_at = parse_kickoff_input(request.form.get("kickoff", ""))
    if not kickoff_at:
        flash("Enter a valid kick-off date/time.", "error")
        return redirect(url_for("admin"))

    db.execute("UPDATE matches SET kickoff_at = ? WHERE id = ?", (kickoff_at, match["id"]))
    db.commit()
    flash("Kick-off time updated.", "info")
    return redirect(url_for("admin"))


@app.route("/admin/open-match", methods=["POST"])
def open_match():
    if not is_admin():
        return redirect(url_for("admin_login"))

    week = request.form.get("week", "").strip()
    home = request.form.get("home", "").strip()[:MAX_TEAM_LEN]
    away = request.form.get("away", "").strip()[:MAX_TEAM_LEN]
    note = request.form.get("note", "").strip()[:MAX_NOTE_LEN]
    kickoff_at = parse_kickoff_input(request.form.get("kickoff", ""))

    if not week.isdigit() or len(week) > 4 or not home or not away:
        flash("Fill in the week, home team and away team.", "error")
        return redirect(url_for("admin"))

    db = get_db()
    db.execute(
        "INSERT INTO matches (week, home, away, note, status, kickoff_at) VALUES (?, ?, ?, ?, 'open', ?)",
        (int(week), home, away, note, kickoff_at),
    )
    db.commit()
    flash(f"Week {week} is open for predictions.", "info")
    return redirect(url_for("admin"))


@app.route("/admin/record-result", methods=["POST"])
def record_result():
    if not is_admin():
        return redirect(url_for("admin_login"))

    db = get_db()
    match = current_match(db)
    if not match or match["status"] != "open":
        flash("No open match to record a result for.", "error")
        return redirect(url_for("admin"))

    home = parse_score(request.form.get("home", ""))
    away = parse_score(request.form.get("away", ""))
    scorers = parse_scorers(request.form.get("scorers", ""))

    if home is None or away is None:
        flash(f"Enter a whole-number final score (0-{MAX_SCORE}).", "error")
        return redirect(url_for("admin"))

    db.execute(
        "UPDATE matches SET status = 'final', result_home = ?, result_away = ?,"
        " result_scorers = ? WHERE id = ?",
        (home, away, join_scorers(scorers), match["id"]),
    )
    db.commit()
    flash("Result recorded - leaderboard updated.", "info")

    _auto_open_next_match(db, after_week=match["week"])

    return redirect(url_for("admin"))


def _auto_open_next_match(db, after_week: int) -> None:
    """Called right after a result is recorded, so the admin doesn't have to
    separately fetch and open next week's fixture - it just happens."""
    fixture = get_next_fixture()
    if fixture is None:
        flash("Couldn't auto-fetch the next fixture - open it manually below.", "error")
        return

    note = ""
    if fixture.get("date") and fixture.get("time"):
        note = f"{fixture['date']} {fixture['time']}"
        if fixture.get("venue"):
            note += f", {fixture['venue']}"

    db.execute(
        "INSERT INTO matches (week, home, away, note, status, kickoff_at)"
        " VALUES (?, ?, ?, ?, 'open', ?)",
        (
            after_week + 1,
            fixture["home_team"],
            fixture["away_team"],
            note,
            parse_fixture_kickoff(fixture),
        ),
    )
    db.commit()
    flash(
        f"Next fixture auto-opened: {fixture['home_team']} v {fixture['away_team']}.",
        "info",
    )


@app.route("/healthz")
def healthz():
    return {"ok": True}


init_db()

if __name__ == "__main__":
    app.run(debug=True, port=5000)

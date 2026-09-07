# Millwall Predictor (web app)

A hosted version of the prediction game: anyone with the link can submit a prediction, an admin records the real result, and football-data.org fills in fixtures/results automatically since this runs server-side (no browser CSP restrictions).

## Run it locally

```bash
cd webapp
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

Open http://127.0.0.1:5000. The database (`predictor.db`, SQLite) is created automatically on first run.

Admin panel is at `/admin` — default password is `millwall`. Set your own before deploying:

```bash
set ADMIN_PASSWORD=your-password-here
set SECRET_KEY=some-random-string
```

Fixture/result lookups need a free football-data.org API key (sign up at client.football-data.org/register, no card needed):

```bash
set FOOTBALL_DATA_API_KEY=your-key-here
```

Without it, the "Fetch from API" buttons and the "Up next after this" preview just quietly do nothing (return `None`) rather than erroring — the rest of the app works fine using manual entry.

## Deploy to Fly.io

1. Install the CLI and sign up (free, requires a card on file for verification): https://fly.io/docs/hands-on/install-flyctl/
2. From the `webapp` folder:
   ```bash
   fly launch --copy-config --no-deploy
   ```
   Pick a unique app name when prompted (edit `app =` in `fly.toml` if it clashes).
3. Create a small persistent volume so the database survives redeploys:
   ```bash
   fly volumes create predictor_data --size 1
   ```
4. Set secrets (don't leave the defaults in place for a public app):
   ```bash
   fly secrets set ADMIN_PASSWORD=your-password-here SECRET_KEY=some-random-string FOOTBALL_DATA_API_KEY=your-key-here
   ```
5. Deploy:
   ```bash
   fly deploy
   ```
6. Share the URL Fly gives you (`fly status` shows it) with your mates.

To push a later code change, just run `fly deploy` again from this folder — the database on the volume is untouched.

## Notes

- Scoring rules: 3 pts exact score, 1 pt correct result, +1 pt per correct goalscorer (or for correctly calling no scorers).
- The admin panel's "Fetch from API" buttons call football-data.org (`fixtures.py`) — needs `FOOTBALL_DATA_API_KEY` (see above). Both buttons only pre-fill the form; nothing is saved until you separately submit "Open predictions" or "Record final result". The result-fetch button also checks the fetched match's teams against the currently open fixture — if they don't match (meaning the fixture hasn't been played yet and the API is returning the previous completed match instead), it shows an error explaining that instead of silently pre-filling the wrong score.
- **"Up next after this"**: the home page also shows a one-line preview of the fixture *after* the current one (e.g. spot who's coming up while Wrexham is still the active match) — a pure read-only lookahead via `get_fixture_after()`, not wired into opening matches or predictions at all.
- Squad data (name, position, number) is pulled from Wikipedia's "Current squad" table via its API, cached for 6 hours.
  - **Prediction form**: a single goalscorer dropdown, grouped by position (Goalkeepers/Defenders/Midfielders/Forwards) — you pick exactly one guess, or "No scorer". This is enforced both ways: predicting Millwall to score requires picking a scorer (rejected otherwise), and predicting Millwall to *not* score forces the scorer back to "No scorer" automatically, even if one was selected before the score was changed. Checked live in the browser as you type, and re-checked server-side on submit (whichever side of the fixture is Millwall is detected from the team names, so this works whether Millwall are home or away).
  - **Admin's result form**: stays multi-scorer, since a real match can have more than one — clickable chips (also grouped by position) append to a free-text field, so scorers outside the squad list (opponent goals, own goals) can still be typed in.
- **Player PINs**: the first time someone predicts under a name, they choose a PIN (4+ characters); predicting under that name again requires the same PIN, so no one can submit as someone else. If a player forgets their PIN, an admin can reset it from `/admin` ("Player PINs" section) — their name becomes claimable again with a fresh PIN next time they predict.
- **Abuse protection**: `/predict` is capped at 10 submissions/minute per IP, `/admin/login` at 5 attempts per 15 minutes per IP, plus a general 60/minute per IP across the app. Input fields are length- and range-capped server-side, not just in the form.
- **Auto-close at kick-off**: every match has a UK-time kick-off (set when opening it, or fetched with the match); once that moment passes, `/predict` stops accepting new or changed predictions automatically — no scheduler needed, it's just checked live on each request. The site shows a distinct "Kicked off — awaiting result" state until the admin records the result. A match opened without a kick-off time (or an already-open one from before this feature existed) stays open the old way until you set one from `/admin`. `fixtures.py` converts football-data.org's UTC `utcDate` to Europe/London properly (handles BST) before storing it as `kickoff_at`.
- **Displayed kick-off time** on the home page always comes from the match's stored `kickoff_at` (the same value that drives auto-close), never a separately-typed note — so there's only ever one time shown, and it can't drift out of sync with what actually closes predictions. The "note" field is venue/free-text only.
- **Auto-opens the next fixture**: recording a result now automatically fetches and opens the next Millwall fixture from football-data.org right afterward — no separate "fetch + open" step most weeks. The manual "Open the next match" form in `/admin` is still there as a fallback (first-ever match, or if the auto-fetch fails).
- **Stale-fixture guard**: kept as a safety net even after moving off TheSportsDB (which was the actual cause of a real incident — it kept listing the just-finished Southampton game as "next" instead of Wrexham, since its data hadn't updated). Both the auto-open-after-result flow and the manual "Fetch next fixture" button compare the fetched fixture's teams against the match that was just finalized (or last recorded) and refuse to open a duplicate if they match, showing a clear message instead of silently creating a phantom re-run of the last match.
- **History page** (`/history`, linked from the nav and the home page's "Past results" section): a top-scorers table tallying goals across every recorded result, and a full match history — click any week to expand everyone's prediction and points for that match, permanently, not just while it's the current fixture.
- **Reveal at kick-off, not just at full-time**: once kick-off passes, everyone's predictions for the current match are shown immediately (no one can change them any more, so there's nothing left to hide) — points show as "Pending" until the admin records the actual result, then update in place.
- **Editing your prediction**: if you've already predicted for the open match, the form shows what you predicted and pre-fills it so you can just change what's wrong rather than retyping everything. This only works for your own prediction, based on the same "remembered name" cookie set after a successful submit — visiting with a different name or a fresh browser never reveals anyone else's prediction, keeping the hidden-until-result design intact.

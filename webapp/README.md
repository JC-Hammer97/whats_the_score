# Millwall Predictor (web app)

A hosted version of the prediction game: anyone with the link can submit a prediction, an admin records the real result, and TheSportsDB API fills in fixtures/results automatically since this runs server-side (no browser CSP restrictions).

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
   fly secrets set ADMIN_PASSWORD=your-password-here SECRET_KEY=some-random-string
   ```
5. Deploy:
   ```bash
   fly deploy
   ```
6. Share the URL Fly gives you (`fly status` shows it) with your mates.

To push a later code change, just run `fly deploy` again from this folder — the database on the volume is untouched.

## Notes

- Scoring rules: 3 pts exact score, 1 pt correct result, +1 pt per correct goalscorer (or for correctly calling no scorers).
- The admin panel's "Fetch from API" buttons call TheSportsDB — no key needed.
- Squad data (name, position, number) is pulled from Wikipedia's "Current squad" table via its API, cached for 6 hours.
  - **Prediction form**: a single goalscorer dropdown, grouped by position (Goalkeepers/Defenders/Midfielders/Forwards) — you pick exactly one guess, or "No scorer".
  - **Admin's result form**: stays multi-scorer, since a real match can have more than one — clickable chips (also grouped by position) append to a free-text field, so scorers outside the squad list (opponent goals, own goals) can still be typed in.
- **Player PINs**: the first time someone predicts under a name, they choose a PIN (4+ characters); predicting under that name again requires the same PIN, so no one can submit as someone else. If a player forgets their PIN, an admin can reset it from `/admin` ("Player PINs" section) — their name becomes claimable again with a fresh PIN next time they predict.
- **Abuse protection**: `/predict` is capped at 10 submissions/minute per IP, `/admin/login` at 5 attempts per 15 minutes per IP, plus a general 60/minute per IP across the app. Input fields are length- and range-capped server-side, not just in the form.
- **Auto-close at kick-off**: every match has a UK-time kick-off (set when opening it, or fetched with the match); once that moment passes, `/predict` stops accepting new or changed predictions automatically — no scheduler needed, it's just checked live on each request. The site shows a distinct "Kicked off — awaiting result" state until the admin records the result. A match opened without a kick-off time (or an already-open one from before this feature existed) stays open the old way until you set one from `/admin`.
- **Auto-opens the next fixture**: recording a result now automatically fetches and opens the next Millwall fixture from TheSportsDB right afterward — no separate "fetch + open" step most weeks. The manual "Open the next match" form in `/admin` is still there as a fallback (first-ever match, or if the auto-fetch fails).
- **Editing your prediction**: if you've already predicted for the open match, the form shows what you predicted and pre-fills it so you can just change what's wrong rather than retyping everything. This only works for your own prediction, based on the same "remembered name" cookie set after a successful submit — visiting with a different name or a fresh browser never reveals anyone else's prediction, keeping the hidden-until-result design intact.

# Member Registry Portal — Windows Local Edition

This edition runs entirely on one Windows computer. It does not use Plesk,
MySQL, Node.js, Docker, WSL, or an internet connection. The included SQLite
database is the source of truth.

## Requirements

- Windows 10 or 11
- Python 3.10 or newer from https://www.python.org/downloads/windows/
- During Python installation, select **Add python.exe to PATH**

## Start the portal

1. Extract the ZIP to a normal folder such as `Documents\Member Registry Portal`.
2. Double-click `START_PORTAL.bat`.
3. The portal opens automatically at http://127.0.0.1:8000.
4. Keep the black command window open while using the portal.
5. Press `Ctrl+C` in that window to stop it.

Alternative PowerShell start: `python server.py`

## Public website and Flask app

The community homepage is served at `/`. The original Member Registry portal
is preserved at `/portal`; its profile and signup pages remain available at
`/profile.html` and `/signup.html`. Members activate their account once at
`/activate.html`, choose a unique username and password, then sign in and
manage their account at `/profile.html`. Existing accounts that have not
chosen a username can continue signing in with their Member ID.

The public homepage and member portal can be installed as a Progressive Web
App (PWA) in supported browsers. The app caches only its static page shell;
sign-in, account APIs, and private member information still require a network
connection and are never cached for offline use. The old `/member-profile.html`
address redirects to the current member sign-in/dashboard page.

To run the Flask app locally, install the project requirements and start it
from the project folder:

```powershell
python3 -m pip install -r requirements.txt
python3 app.py
```

Open `http://127.0.0.1:8000/` for the community homepage,
`http://127.0.0.1:8000/portal` for the Member Registry portal, and
`http://127.0.0.1:8000/api/health` to check the API and database connection.

## Telegram notifications

For local Flask runs, configure `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`
in the project `.env` file. Keep `.env` private; it is excluded from Vercel
deployments. For production, set those names as Vercel Production Environment
Variables instead. Restart or redeploy after changing environment variables.

Set `ADMIN_PASSWORD` as a private local `.env` value and as a Vercel Production
Environment Variable to enable password sign-in in `/portal`. Set
`ADMIN_SESSION_SECRET` to a separate strong secret for signing admin sessions;
if omitted, the configured admin password/token is used. Password sign-in uses
an HttpOnly, time-limited cookie. The existing `ADMIN_TOKEN` remains supported
for compatibility. The portal's Telegram control sends a real message to
`TELEGRAM_CHAT_ID` after confirmation.

## Features

- Original SQLite database and tables preserved
- Public Bulgaria community homepage with its supplied photos
- Member Registry portal preserved at `/portal`
- Live dashboard and database counts
- Add, edit, search, filter, view, and archive member records
- Related spouse, child, core-family, and sibling records
- General database table browser
- CSV import into a new table
- Amharic/English interface
- One-click timestamped database backups

## Your data

- Live database: `data\members.db`
- Backups: `backups\members-backup-YYYYMMDD-HHMMSS.db`
- Imported CSV tables are added to the live database.

Back up the whole project folder regularly. Do not email or publicly upload it;
it contains personal member information.

The server uses only Python's standard library, so there is no package-install step.
# member-registry

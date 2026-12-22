# Group A: Calendar and availability

Shows when each member is busy and when the whole team can meet, across shifts and time zones.

**Status:** prototype, v0.1. The shared contract with Group B is still a proposal.

## What it does

- Sign in with Google or Microsoft (Outlook), with a team invite code the first time.
- Link both calendars to one person.
- Add, edit and delete your own work shifts, once or every week.
- Plan up to 10 weeks ahead. Change `WEEKS` in `app/index.html` for more.
- See common free time. Nights (22:00 to 08:00 in each person's time zone) are excluded.

It reads **busy times only**. It never reads titles, guests or locations, and it cannot create or change events.

## Try it in 5 minutes (no Google or Microsoft needed)

In GitHub: **Code > Codespaces > Create codespace**. Then, in the terminal:

```
cd calendar
python -m app.setup
DEMO_MODE=1 uvicorn app.main:app --reload
```

Open port 8000 and press **Try the demo team**. The interactive API docs are at `/docs`.

On your own computer, run `cd calendar` and `pip install -r requirements.txt` first, then the last two commands, and open `http://localhost:8000`.

## Connect the real calendars

Secrets go in `.env` only. Never in the repository, a chat or an issue.

First find your callback address: it is the app's address plus `/auth/google/callback` or `/auth/microsoft/callback`. For example `http://localhost:8000/auth/google/callback`. A new codespace has a new address, so you must register it again.

### Google

1. In [Google Cloud Console](https://console.cloud.google.com), create a project and enable **Google Calendar API**.
2. Configure the OAuth consent screen: audience **External**, status **Testing**. Add each teammate as a test user.
3. Add the scopes `https://www.googleapis.com/auth/calendar.freebusy` and `.../auth/userinfo.email` (shown as `email`, so Group B can reach members).
4. Create an OAuth client of type **Web application** and add the callback address.
5. Put the client ID and secret in `.env`.

In Testing status, Google ends each authorization after 7 days, so everyone reconnects weekly.

### Microsoft

1. In [Microsoft Entra admin center](https://entra.microsoft.com), open **App registrations > New registration**. You need a directory (tenant); a free Azure account includes one.
2. Supported accounts: **any organizational directory and personal Microsoft accounts**.
3. Add a **Web** platform with the callback address.
4. Add the delegated Microsoft Graph permissions `User.Read` and `Calendars.ReadBasic`.
5. Create a client secret. Put its **value** (not its ID) and the application ID in `.env`.

Some universities and employers block outside apps. Those members can use a personal account or add shifts by hand.

Restart the app after changing `.env`.

## Publish it for the team (free)

The database lives in Neon and the app in Render.

1. In [Neon](https://neon.com), create a project and copy its connection string (`postgresql://...`). It contains a password, so treat it as a secret.
2. In [Render](https://dashboard.render.com), choose **New > Blueprint**, connect this repository and pick the branch. Render reads `render.yaml`.
3. Enter `DATABASE_URL` (from Neon), `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` when Render asks.
4. Copy the app's address. In Google Cloud, add `<address>/auth/google/callback` to the client's redirect URIs.
5. Find `INVITE_CODE` in Render under **Environment**. Share it privately with the team.

Each member needs to be a Google test user. The free server sleeps after 15 minutes without visits, and the next visit takes about a minute.

For Outlook, add `MICROSOFT_CLIENT_ID` and `MICROSOFT_CLIENT_SECRET` under **Environment**.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| POST | `/auth/join` | Check the invite code |
| GET | `/auth/{google or microsoft}/login` | Sign in, or link a second calendar |
| POST | `/auth/logout` | Sign out |
| GET, PATCH, DELETE | `/me` | See, set time zone, delete account |
| GET, POST | `/shifts` | List or add my shifts |
| POST | `/shifts/batch` | Add, edit and delete many shifts at once |
| PUT, DELETE | `/shifts/{id}` | Edit or delete my shift |
| GET | `/availability?start=&days=&minutes=` | Team busy times and common free slots. Each member has `id`, `name`, `email` (`null` if unknown), `timezone`, `status` and `busy`. Needs a sign in, or the Group B API key (see below) |
| GET | `/health` | Status |
| GET, POST | `/survey` | Public survey page and its answers (no sign in) |
| GET | `/survey/results.csv` | Download survey answers (members only) |

### Group B API key

Another app can read `/availability` from its server with a shared secret instead of a sign in:

```
curl -H "Authorization: Bearer $GROUP_B_API_KEY" "https://your-app.onrender.com/availability?days=7"
```

- Set `GROUP_B_API_KEY` to a long random secret: `python -c 'import secrets; print(secrets.token_urlsafe(32))'`. Share it only with Group B, privately.
- Leave it empty and the option is off: every Bearer request gets 401.
- A wrong key gets 401. The key opens `/availability` only, read-only. All other endpoints still need a sign in.
- It reads the installation's single team (the team of the first user).
- `email` comes from Google or Microsoft at sign in. People who signed in before this change show `null` until they sign in again.

## How the code is organized

| File | Job |
|---|---|
| `app/main.py` | Endpoints |
| `app/providers.py` | Google and Microsoft, behind one interface |
| `app/availability.py` | Time calculations, no network or database |
| `app/db.py` | SQLite or Postgres, tables and token encryption |
| `app/config.py`, `app/setup.py` | Settings and secrets |
| `app/index.html` | Simple test page |

Run the tests with `pytest`. They simulate Google and Microsoft.

## Known limits

- Google sign in works with a real account. Microsoft has only been tested with a simulation.
- One team per installation. Only each person's main calendar is read.
- No limit on invite code attempts. Keep the long generated code.
- Deleting an account removes our stored tokens. To also revoke access, remove the app in your Google or Microsoft account settings.

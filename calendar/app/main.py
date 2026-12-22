"""The API. Start it with: uvicorn app.main:app --reload"""

import base64
import csv
import hashlib
import html
import io
import json
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from pydantic import AwareDatetime, BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from app import config
from app.availability import Block, free_slots, merge, night_blocks
from app.db import Database, create_tables, decrypt, encrypt, get_db
from app.providers import PROVIDERS, Provider, ProviderError, as_text, parse_utc


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    yield


app = FastAPI(title="Group A: Calendar and availability", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SESSION_SECRET,
    same_site="lax",
    https_only=config.BASE_URL.startswith("https://"),
)

ERROR_PAGE = """<!DOCTYPE html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in problem</title>
<body style="margin:0;font:1rem/1.5 'Avenir Next','Segoe UI',system-ui,sans-serif;color:#1b2530">
<main style="max-width:26rem;margin:auto;padding:2.5rem 1.25rem">
<h1 style="color:#6b0f2a;line-height:1.2">We couldn't sign you in</h1>
<p>Try again, and tick the calendar box when Google asks.</p>
<p><a href="/" style="display:inline-block;padding:.625rem 1.125rem;border-radius:.375rem;
background:#34506f;color:#fff;font-weight:600;text-decoration:none">Back to sign in</a></p>
<p style="color:#56626f;overflow-wrap:anywhere">Details: {detail}</p></main></body></html>"""


@app.exception_handler(HTTPException)
async def show_error(request: Request, error: HTTPException):
    """People see a page if sign in fails. Programs still get JSON."""
    wants_page = "text/html" in request.headers.get("accept", "")
    if wants_page and request.url.path.startswith("/auth/"):
        page = ERROR_PAGE.replace("{detail}", html.escape(str(error.detail)))
        return HTMLResponse(page, status_code=error.status_code)
    return await http_exception_handler(request, error)


Db = Annotated[Database, Depends(get_db)]


def current_user(request: Request, db: Db) -> dict:
    user = db.execute(
        "SELECT * FROM users WHERE id = ?", (request.session.get("user_id"),)
    ).fetchone()
    if user is None:
        raise HTTPException(401, "Sign in first")
    return user


User = Annotated[dict, Depends(current_user)]


def find_provider(name: str) -> Provider:
    if name not in PROVIDERS:
        raise HTTPException(404, "Unknown provider")
    if not PROVIDERS[name].is_configured():
        raise HTTPException(503, f"{name} is not configured yet. See the README.")
    return PROVIDERS[name]


# ---------- Page and status ----------


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(Path(__file__).parent / "index.html")


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "demo": config.DEMO_MODE,
        "providers": {name: p.is_configured() for name, p in PROVIDERS.items()},
    }


# ---------- Sign in ----------


class Join(BaseModel):
    code: str


@app.post("/auth/join", status_code=204)
def join(body: Join, request: Request) -> None:
    """New people need the team's invite code once, before their first sign in."""
    if not secrets.compare_digest(body.code.encode(), config.INVITE_CODE.encode()):
        raise HTTPException(403, "Wrong invite code")
    request.session["invited"] = True


@app.get("/auth/{name}/login")
def login(name: str, request: Request) -> RedirectResponse:
    """Send the person to Google or Microsoft."""
    provider = find_provider(name)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    request.session["oauth"] = {"provider": name, "state": state, "verifier": verifier}
    return RedirectResponse(
        provider.login_url(f"{config.BASE_URL}/auth/{name}/callback", state, challenge)
    )


@app.get("/auth/{name}/callback", include_in_schema=False)
def callback(
    name: str, request: Request, db: Db, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    """The person comes back here. Sign them in, or link a second calendar."""
    provider = find_provider(name)
    started = request.session.pop("oauth", None)
    if (
        not started
        or started["provider"] != name
        or not secrets.compare_digest(started["state"].encode(), state.encode())
    ):
        raise HTTPException(400, "This sign in expired. Please start again.")
    if error or not code:
        raise HTTPException(400, "Sign in was cancelled")

    try:
        tokens = provider.exchange_code(
            code, f"{config.BASE_URL}/auth/{name}/callback", started["verifier"]
        )
        provider.check_calendar(tokens)
        subject, display_name, email = provider.identity(tokens["access_token"])
    except ProviderError as problem:
        raise HTTPException(502, str(problem)) from problem

    owner = db.execute(
        "SELECT user_id FROM connections WHERE provider = ? AND subject = ?", (name, subject)
    ).fetchone()
    signed_in = db.execute(
        "SELECT id FROM users WHERE id = ?", (request.session.get("user_id"),)
    ).fetchone()

    if owner and signed_in and owner["user_id"] != signed_in["id"]:
        raise HTTPException(409, "That calendar already belongs to another member")
    if signed_in:
        user_id = signed_in["id"]
    elif owner:
        user_id = owner["user_id"]
    elif request.session.get("invited"):
        user_id = db.execute(
            "INSERT INTO users (name, timezone) VALUES (?, ?) RETURNING id",
            (display_name, config.DEFAULT_TIMEZONE),
        ).fetchone()["id"]
    else:
        raise HTTPException(403, "Enter the invite code first")

    if email:  # also fills in people who signed up before we stored emails
        db.execute("UPDATE users SET email = ? WHERE id = ?", (email, user_id))
    db.execute(
        "INSERT INTO connections (user_id, provider, subject, refresh_token) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (user_id, provider) DO UPDATE"
        " SET subject = excluded.subject, refresh_token = excluded.refresh_token",
        (user_id, name, subject, encrypt(tokens["refresh_token"])),
    )
    db.commit()
    request.session.clear()
    request.session["user_id"] = user_id
    return RedirectResponse("/")


@app.post("/auth/logout", status_code=204)
def logout(request: Request) -> None:
    request.session.clear()


# ---------- My account ----------


class Profile(BaseModel):
    timezone: str


@app.get("/me")
def me(user: User, db: Db) -> dict:
    rows = db.execute("SELECT provider FROM connections WHERE user_id = ?", (user["id"],))
    return {**dict(user), "connections": [row["provider"] for row in rows]}


@app.patch("/me")
def update_me(body: Profile, user: User, db: Db) -> dict:
    try:
        ZoneInfo(body.timezone)
    except (KeyError, ValueError, OSError) as problem:
        raise HTTPException(422, "Use a name like America/Santiago") from problem
    db.execute("UPDATE users SET timezone = ? WHERE id = ?", (body.timezone, user["id"]))
    return {**dict(user), "timezone": body.timezone}


@app.delete("/me", status_code=204)
def delete_me(request: Request, user: User, db: Db) -> None:
    """Deletes the account, its shifts and its stored calendar tokens."""
    db.execute("DELETE FROM users WHERE id = ?", (user["id"],))
    request.session.clear()


# ---------- Shifts ----------


class Shift(BaseModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime


def shift_times(body: Shift) -> tuple[str, str]:
    """Check the shift and return its start and end as UTC text."""
    if not timedelta(0) < body.ends_at - body.starts_at <= timedelta(hours=24):
        raise HTTPException(422, "A shift must end after it starts and last 24 hours at most")
    return as_text(body.starts_at), as_text(body.ends_at)


@app.get("/shifts")
def list_shifts(user: User, db: Db) -> list[dict]:
    rows = db.execute(
        "SELECT id, starts_at, ends_at FROM shifts WHERE user_id = ? ORDER BY starts_at",
        (user["id"],),
    )
    return [dict(row) for row in rows]


@app.post("/shifts", status_code=201)
def add_shift(body: Shift, user: User, db: Db) -> dict:
    starts_at, ends_at = shift_times(body)
    shift_id = db.execute(
        "INSERT INTO shifts (user_id, starts_at, ends_at) VALUES (?, ?, ?) RETURNING id",
        (user["id"], starts_at, ends_at),
    ).fetchone()["id"]
    return {"id": shift_id, "starts_at": starts_at, "ends_at": ends_at}


class ShiftEdit(Shift):
    id: int


class ShiftChanges(BaseModel):
    add: list[Shift] = Field(default=[], max_length=100)
    edit: list[ShiftEdit] = Field(default=[], max_length=100)
    delete: list[int] = Field(default=[], max_length=100)


@app.post("/shifts/batch", status_code=204)
def change_shifts(body: ShiftChanges, user: User, db: Db) -> None:
    """Many changes at once, for shifts that repeat. If one fails, none is saved."""
    for shift in body.add:
        values = (user["id"], *shift_times(shift))
        exists = db.execute(
            "SELECT id FROM shifts WHERE user_id = ? AND starts_at = ? AND ends_at = ?", values
        ).fetchone()
        if not exists:
            db.execute("INSERT INTO shifts (user_id, starts_at, ends_at) VALUES (?, ?, ?)", values)
    for shift in body.edit:
        edit_shift(shift.id, shift, user, db)
    for shift_id in body.delete:
        delete_shift(shift_id, user, db)


@app.put("/shifts/{shift_id}")
def edit_shift(shift_id: int, body: Shift, user: User, db: Db) -> dict:
    starts_at, ends_at = shift_times(body)
    changed = db.execute(
        "UPDATE shifts SET starts_at = ?, ends_at = ? WHERE id = ? AND user_id = ?",
        (starts_at, ends_at, shift_id, user["id"]),
    ).rowcount
    if not changed:
        raise HTTPException(404, "Shift not found")
    return {"id": shift_id, "starts_at": starts_at, "ends_at": ends_at}


@app.delete("/shifts/{shift_id}", status_code=204)
def delete_shift(shift_id: int, user: User, db: Db) -> None:
    deleted = db.execute(
        "DELETE FROM shifts WHERE id = ? AND user_id = ?", (shift_id, user["id"])
    ).rowcount
    if not deleted:
        raise HTTPException(404, "Shift not found")


# ---------- Team availability ----------


def calendar_busy(db: Database, user_id: int, start: datetime, end: datetime):
    """Ask every connected calendar. Nothing we read here is stored."""
    blocks: list[Block] = []
    connections = db.execute("SELECT * FROM connections WHERE user_id = ?", (user_id,)).fetchall()
    for connection in connections:
        provider = PROVIDERS[connection["provider"]]
        tokens = provider.refresh(decrypt(connection["refresh_token"]))
        if tokens.get("refresh_token"):  # providers may replace the old token
            db.execute(
                "UPDATE connections SET refresh_token = ? WHERE user_id = ? AND provider = ?",
                (encrypt(tokens["refresh_token"]), user_id, provider.name),
            )
            db.commit()
        blocks += provider.busy(tokens["access_token"], start, end)
    return blocks


def show(blocks: list[Block]) -> list[dict]:
    return [{"start": as_text(start), "end": as_text(end)} for start, end in blocks]


def team_for_availability(request: Request, db: Db) -> str:
    """Who is asking? A signed-in member, or Group B's server with the shared key.

    The key opens /availability and nothing else. It is off while the setting is empty.
    """
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return current_user(request, db)["team_id"]
    sent = header[7:].strip()
    if not config.GROUP_B_API_KEY or not secrets.compare_digest(
        sent.encode(), config.GROUP_B_API_KEY.encode()
    ):
        raise HTTPException(401, "Wrong or missing API key")
    first = db.execute("SELECT team_id FROM users ORDER BY id LIMIT 1").fetchone()
    return first["team_id"] if first else "default"


Team = Annotated[str, Depends(team_for_availability)]


@app.get("/availability")
def availability(
    team_id: Team,
    db: Db,
    start: AwareDatetime | None = None,
    days: Annotated[int, Query(ge=1, le=14)] = 7,
    minutes: Annotated[int, Query(ge=15, le=480)] = 30,
) -> dict:
    """When each member is busy, and when the whole team can meet.

    Open to signed-in members, or to a server that sends the Group B API key.
    """
    begin = (start or datetime.now(UTC)).astimezone(UTC).replace(second=0, microsecond=0)
    end = begin + timedelta(days=days)
    members, unknown, everyone = [], [], []

    for member in db.execute(
        "SELECT * FROM users WHERE team_id = ? ORDER BY name", (team_id,)
    ).fetchall():
        shifts = db.execute(
            "SELECT * FROM shifts WHERE user_id = ? AND ends_at > ? AND starts_at < ?",
            (member["id"], as_text(begin), as_text(end)),
        )
        busy = [(parse_utc(s["starts_at"]), parse_utc(s["ends_at"])) for s in shifts]
        status = "ok"
        try:
            busy += calendar_busy(db, member["id"], begin, end)
        except ProviderError:
            # Not knowing is different from being free, so we say it.
            status = "reconnect_needed"
            unknown.append(member["name"])
        members.append(
            {
                "id": member["id"],
                "name": member["name"],
                "email": member["email"],
                "timezone": member["timezone"],
                "status": status,
                "busy": show(merge(busy)),
            }
        )
        everyone += busy + night_blocks(member["timezone"], begin, end)

    return {
        "start": as_text(begin),
        "end": as_text(end),
        "members": members,
        "unknown_members": unknown,
        "common_slots": show(free_slots(everyone, begin, end, minutes)),
    }


# ---------- Public survey ----------

Answer = (
    Annotated[str, Field(max_length=1000)]
    | Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)]
)


class SurveyAnswers(BaseModel):
    lang: Annotated[str, Field(pattern="^(es|pt|en)$")]
    answers: Annotated[
        dict[Annotated[str, Field(pattern="^[a-z_]{1,40}$")], Answer], Field(max_length=40)
    ]
    website: str = ""  # hidden field: people leave it empty, spam bots fill it


@app.get("/survey", include_in_schema=False)
def survey_page() -> FileResponse:
    return FileResponse(Path(__file__).parent / "survey.html")


@app.post("/survey", status_code=204)
def answer_survey(body: SurveyAnswers, db: Db) -> None:
    """Anyone with the link can answer. No name, email or account is stored."""
    if body.website:
        return  # looks like a bot: pretend it worked
    answers = {key: value for key, value in body.answers.items() if value not in ("", [])}
    if not answers:
        raise HTTPException(422, "Answer at least one question")
    db.execute(
        "INSERT INTO survey_responses (created_at, lang, answers) VALUES (?, ?, ?)",
        (
            datetime.now(UTC).strftime("%Y-%m-%d"),
            body.lang,
            json.dumps(answers, ensure_ascii=False),
        ),
    )


def cell(value) -> str:
    """One spreadsheet cell. Text that starts like a formula is kept as text."""
    text = "; ".join(value) if isinstance(value, list) else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


@app.get("/survey/results.csv")
def survey_results(user: User, db: Db) -> Response:
    """Every answer, for team members who are signed in."""
    rows = db.execute("SELECT * FROM survey_responses ORDER BY id").fetchall()
    answers = [json.loads(row["answers"]) for row in rows]
    columns = sorted({key for answer in answers for key in answer})
    table = io.StringIO()
    writer = csv.writer(table)
    writer.writerow(["date", "language", *columns])
    for row, answer in zip(rows, answers, strict=True):
        writer.writerow(
            [row["created_at"], row["lang"], *(cell(answer.get(key, "")) for key in columns)]
        )
    return Response(
        "\ufeff" + table.getvalue(),  # lets Excel read accents
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="survey-results.csv"'},
    )


# ---------- Demo ----------


@app.post("/demo", status_code=204)
def demo(request: Request, db: Db) -> None:
    """Fake team to try the app without Google or Microsoft."""
    if not config.DEMO_MODE:
        raise HTTPException(404, "Not Found")
    db.execute("DELETE FROM users WHERE team_id = 'demo'")
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    people = [
        ("Ana (demo)", "America/Santiago", 12, 18),
        ("Ben (demo)", "America/New_York", 13, 21),
        ("Chloe (demo)", "Europe/Paris", 8, 14),
    ]
    for name, timezone, first_hour, last_hour in people:
        user_id = db.execute(
            "INSERT INTO users (team_id, name, timezone) VALUES ('demo', ?, ?) RETURNING id",
            (name, timezone),
        ).fetchone()["id"]
        for day in range(0, 8, 2):
            date = today + timedelta(days=day)
            db.execute(
                "INSERT INTO shifts (user_id, starts_at, ends_at) VALUES (?, ?, ?)",
                (
                    user_id,
                    as_text(date + timedelta(hours=first_hour)),
                    as_text(date + timedelta(hours=last_hour)),
                ),
            )
    request.session.clear()
    request.session["user_id"] = user_id

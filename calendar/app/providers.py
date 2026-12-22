"""Google and Microsoft behind one interface.

Each provider knows how to sign a person in and how to read when they are busy.
We ask only for busy times. Titles, guests and locations are never read.
"""

import os
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.availability import Block


class ProviderError(Exception):
    """The provider refused or failed. Usually the person must reconnect."""


def short_reason(response: httpx.Response) -> str:
    """The provider's error code, such as accessNotConfigured. Never the full text."""
    try:
        error = response.json()["error"]
        if isinstance(error, dict):
            details = error.get("errors") or [{}]
            error = details[0].get("reason") or error.get("status") or error.get("code")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        error = None
    reason = str(error)
    return reason if re.fullmatch(r"[A-Za-z_.]{1,60}", reason) else "unknown"


def call(method: str, url: str, **options) -> dict:
    try:
        response = httpx.request(method, url, timeout=15, **options)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        status, reason = error.response.status_code, short_reason(error.response)
        raise ProviderError(f"The calendar provider answered {status}: {reason}") from error
    except (httpx.HTTPError, ValueError) as error:
        # The details may include tokens, so they are not passed on.
        raise ProviderError("The calendar provider request failed") from error


def parse_utc(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def as_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Provider:
    name = ""
    authorize_url = ""
    token_url = ""
    scopes = ""
    calendar_scope = ""
    extra_login_options: dict[str, str] = {}

    def client(self) -> dict[str, str]:
        prefix = self.name.upper()
        return {
            "client_id": os.environ.get(f"{prefix}_CLIENT_ID", ""),
            "client_secret": os.environ.get(f"{prefix}_CLIENT_SECRET", ""),
        }

    def is_configured(self) -> bool:
        return all(self.client().values())

    def login_url(self, redirect_uri: str, state: str, challenge: str) -> str:
        return f"{self.authorize_url}?" + urlencode(
            {
                "client_id": self.client()["client_id"],
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": self.scopes,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                **self.extra_login_options,
            }
        )

    def exchange_code(self, code: str, redirect_uri: str, verifier: str) -> dict:
        tokens = call(
            "POST",
            self.token_url,
            data={
                **self.client(),
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            },
        )
        if "refresh_token" not in tokens:
            raise ProviderError("No refresh token was returned")
        return tokens

    def check_calendar(self, tokens: dict) -> None:
        """Read the next hour for real. People can untick the calendar permission,
        and the project may not have the calendar API enabled."""
        now = datetime.now(UTC)
        try:
            self.busy(tokens["access_token"], now, now + timedelta(hours=1))
        except ProviderError as error:
            granted = tokens.get("scope") or "none listed"
            raise ProviderError(
                f"Could not read the calendar. {error}. Permissions granted: {granted}"
            ) from error

    def refresh(self, refresh_token: str) -> dict:
        return call(
            "POST",
            self.token_url,
            data={
                **self.client(),
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )

    def identity(self, access_token: str) -> tuple[str, str, str | None]:
        """Return (permanent id, display name, email or None)."""
        raise NotImplementedError

    def busy(self, access_token: str, start: datetime, end: datetime) -> list[Block]:
        raise NotImplementedError


class Google(Provider):
    name = "google"
    authorize_url = "https://accounts.google.com/o/oauth2/v2/auth"
    token_url = "https://oauth2.googleapis.com/token"
    calendar_scope = "https://www.googleapis.com/auth/calendar.freebusy"
    scopes = f"openid profile email {calendar_scope}"
    extra_login_options = {"access_type": "offline", "prompt": "consent"}

    def identity(self, access_token: str) -> tuple[str, str, str | None]:
        person = call(
            "GET",
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        return person["sub"], person.get("name") or "Unnamed", person.get("email")

    def busy(self, access_token: str, start: datetime, end: datetime) -> list[Block]:
        answer = call(
            "POST",
            "https://www.googleapis.com/calendar/v3/freeBusy",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "timeMin": as_text(start),
                "timeMax": as_text(end),
                "items": [{"id": "primary"}],
            },
        )
        blocks = []
        for calendar in answer["calendars"].values():
            if calendar.get("errors"):
                raise ProviderError("Google could not read the calendar")
            blocks += [(parse_utc(b["start"]), parse_utc(b["end"])) for b in calendar["busy"]]
        return blocks


class Microsoft(Provider):
    name = "microsoft"
    authorize_url = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
    token_url = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
    calendar_scope = "Calendars.ReadBasic"
    scopes = f"openid profile offline_access User.Read {calendar_scope}"
    extra_login_options = {"prompt": "select_account"}

    def identity(self, access_token: str) -> tuple[str, str, str | None]:
        person = call(
            "GET",
            "https://graph.microsoft.com/v1.0/me?$select=id,displayName,mail,userPrincipalName",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        # mail is empty for some accounts. The sign in name is usually an email address.
        email = person.get("mail") or person.get("userPrincipalName")
        return person["id"], person.get("displayName") or "Unnamed", email

    def busy(self, access_token: str, start: datetime, end: datetime) -> list[Block]:
        url = "https://graph.microsoft.com/v1.0/me/calendarView?" + urlencode(
            {
                "startDateTime": as_text(start),
                "endDateTime": as_text(end),
                "$select": "start,end,showAs,isCancelled",
                "$top": "100",
            }
        )
        blocks = []
        while url:  # long calendars come in pages
            page = call(
                "GET",
                url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Prefer": 'outlook.timezone="UTC"',
                },
            )
            for event in page["value"]:
                if event.get("isCancelled") or event.get("showAs") in ("free", "workingElsewhere"):
                    continue
                blocks.append(
                    (parse_utc(event["start"]["dateTime"]), parse_utc(event["end"]["dateTime"]))
                )
            url = page.get("@odata.nextLink")
        return blocks


PROVIDERS: dict[str, Provider] = {"google": Google(), "microsoft": Microsoft()}

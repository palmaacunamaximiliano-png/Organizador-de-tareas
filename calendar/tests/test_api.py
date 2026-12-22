"""Full sign in and availability flow, with Google and Microsoft simulated."""

import json
import sqlite3
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, providers
from app.db import Database, create_tables
from app.main import app

START = "2026-12-21T00:00:00Z"


class FakeInternet:
    """Answers the way the Google and Microsoft documentation describes."""

    def __init__(self):
        self.subject = "person-1"
        self.broken = False
        self.calendar_error = ""

    def request(self, method, url, **options):
        request = httpx.Request(method, url)
        if self.broken:
            return httpx.Response(400, json={"error": "invalid_grant"}, request=request)
        if "freeBusy" in url and self.calendar_error:
            error = {"code": 403, "errors": [{"reason": self.calendar_error}]}
            return httpx.Response(403, json={"error": error}, request=request)
        return httpx.Response(200, json=self.answer(url, options), request=request)

    def answer(self, url, options):
        if "token" in url:
            return {
                "access_token": "access",
                "refresh_token": "secret-refresh-token",
                "scope": "openid profile",
            }
        if "userinfo" in url:
            return {
                "sub": self.subject,
                "name": f"Google {self.subject}",
                "email": f"{self.subject}@gmail.test",
            }
        if "freeBusy" in url:
            busy = [{"start": "2026-12-21T09:00:00Z", "end": "2026-12-21T10:00:00Z"}]
            return {"calendars": {"primary": {"busy": busy}}}
        if "calendarView" in url:

            def event(start, end, show_as):
                return {
                    "start": {"dateTime": f"2026-12-21T{start}:00:00.0000000"},
                    "end": {"dateTime": f"2026-12-21T{end}:00:00.0000000"},
                    "showAs": show_as,
                }

            if "page2" in url:
                return {"value": [event("15", "16", "busy")]}
            return {
                "value": [event("12", "13", "busy"), event("18", "19", "free")],
                "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/calendarView?page2",
            }
        return {
            "id": self.subject,
            "displayName": f"Outlook {self.subject}",
            "mail": None,  # some accounts have no mail, so the sign in name is used
            "userPrincipalName": f"{self.subject}@outlook.test",
        }


@pytest.fixture
def internet(monkeypatch):
    fake = FakeInternet()
    monkeypatch.setattr(providers.httpx, "request", fake.request)
    return fake


@pytest.fixture
def client(tmp_path, monkeypatch, internet):
    monkeypatch.setattr(config, "DATABASE", str(tmp_path / "test.db"))
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client
    if config.DATABASE_URL:
        db = Database()
        db.execute("DROP TABLE survey_responses, shifts, connections, users")
        db.commit()
        db.close()


def query(text):
    db = Database()
    row = db.execute(text).fetchone()
    db.close()
    return row


def sign_in(client, provider="google", invite=True):
    if invite:
        assert client.post("/auth/join", json={"code": "let-me-in"}).status_code == 204
    location = client.get(f"/auth/{provider}/login").headers["location"]
    state = parse_qs(urlparse(location).query)["state"][0]
    return client.get(f"/auth/{provider}/callback", params={"state": state, "code": "abc"})


def test_private_data_needs_sign_in(client):
    for path in ("/me", "/shifts", "/availability"):
        assert client.get(path).status_code == 401


def test_strangers_cannot_join(client):
    assert client.post("/auth/join", json={"code": "wrong"}).status_code == 403
    assert sign_in(client, invite=False).status_code == 403


def test_callback_rejects_a_wrong_state(client):
    client.get("/auth/google/login")
    answer = client.get("/auth/google/callback", params={"state": "forged", "code": "abc"})
    assert answer.status_code == 400


@pytest.mark.parametrize("reason", ["insufficientPermissions", "accessNotConfigured"])
def test_sign_in_fails_with_a_reason_if_the_calendar_cannot_be_read(client, internet, reason):
    internet.calendar_error = reason
    answer = sign_in(client)
    assert answer.status_code == 502
    assert reason in answer.json()["detail"]
    assert "secret-refresh-token" not in answer.text
    assert client.get("/me").status_code == 401


def test_people_see_a_page_when_sign_in_fails(client):
    answer = client.get("/auth/google/callback", headers={"accept": "text/html"})
    assert answer.status_code == 400
    assert "Back to sign in" in answer.text


def test_sign_in_works_whatever_the_permission_is_called(client):
    # The fake provider never lists the calendar permission, yet the calendar can be read.
    assert sign_in(client).status_code == 307


def test_emails_are_stored_at_sign_in(client):
    assert sign_in(client).status_code == 307
    assert query("SELECT email FROM users")["email"] == "person-1@gmail.test"
    # Linking Outlook while signed in saves its email, taken from the sign in name.
    assert sign_in(client, "microsoft", invite=False).status_code == 307
    assert query("SELECT email FROM users")["email"] == "person-1@outlook.test"


def test_google_busy_times(client):
    assert sign_in(client).status_code == 307
    team = client.get("/availability", params={"start": START, "days": 1}).json()
    assert team["members"][0]["busy"] == [
        {"start": "2026-12-21T09:00:00Z", "end": "2026-12-21T10:00:00Z"}
    ]
    assert team["common_slots"] == [
        {"start": "2026-12-21T08:00:00Z", "end": "2026-12-21T09:00:00Z"},
        {"start": "2026-12-21T10:00:00Z", "end": "2026-12-21T22:00:00Z"},
    ]


def test_outlook_reads_all_pages_and_ignores_free_events(client):
    sign_in(client, "microsoft")
    team = client.get("/availability", params={"start": START, "days": 1}).json()
    starts = [block["start"][11:13] for block in team["members"][0]["busy"]]
    assert starts == ["12", "15"]


def test_one_person_can_link_both_calendars(client):
    sign_in(client, "google")
    sign_in(client, "microsoft", invite=False)
    assert sorted(client.get("/me").json()["connections"]) == ["google", "microsoft"]
    team = client.get("/availability", params={"start": START, "days": 1}).json()
    assert len(team["members"]) == 1
    assert len(team["members"][0]["busy"]) == 3


def test_reconnecting_replaces_the_old_token(client):
    sign_in(client)
    assert sign_in(client, invite=False).status_code == 307
    assert query("SELECT COUNT(*) AS total FROM connections")["total"] == 1
    assert query("SELECT COUNT(*) AS total FROM users")["total"] == 1


def test_cannot_take_a_calendar_from_another_member(client, internet):
    sign_in(client)
    client.post("/auth/logout")
    internet.subject = "person-2"
    sign_in(client)
    internet.subject = "person-1"
    assert sign_in(client, invite=False).status_code == 409


def test_broken_connection_is_reported_not_shown_as_free(client, internet):
    sign_in(client)
    internet.broken = True
    team = client.get("/availability").json()
    assert team["members"][0]["status"] == "reconnect_needed"
    assert team["unknown_members"] == ["Google person-1"]


def test_tokens_are_encrypted_and_never_returned(client):
    sign_in(client)
    stored = query("SELECT refresh_token FROM connections")["refresh_token"]
    assert "secret-refresh-token" not in stored
    assert "token" not in json.dumps(client.get("/me").json())


def test_shifts_count_as_busy_and_belong_to_one_person(client, internet):
    sign_in(client)
    shift = {"starts_at": "2026-12-21T11:00:00-05:00", "ends_at": "2026-12-21T15:00:00-05:00"}
    created = client.post("/shifts", json=shift).json()
    assert created["starts_at"] == "2026-12-21T16:00:00Z"
    client.post("/auth/logout")
    internet.subject = "person-2"
    sign_in(client)
    assert client.put(f"/shifts/{created['id']}", json=shift).status_code == 404
    assert client.delete(f"/shifts/{created['id']}").status_code == 404


def test_editing_a_shift_replaces_its_times(client):
    sign_in(client)
    old = {"starts_at": "2026-12-21T11:00:00Z", "ends_at": "2026-12-21T12:00:00Z"}
    new = {"starts_at": "2026-12-21T14:00:00Z", "ends_at": "2026-12-21T16:00:00Z"}
    shift_id = client.post("/shifts", json=old).json()["id"]
    assert client.put(f"/shifts/{shift_id}", json=new).status_code == 200
    assert client.get("/shifts").json() == [{"id": shift_id, **new}]
    team = client.get("/availability", params={"start": START, "days": 1}).json()
    starts = [block["start"][11:13] for block in team["members"][0]["busy"]]
    assert starts == ["09", "14"]

    backwards = {"starts_at": new["ends_at"], "ends_at": new["starts_at"]}
    assert client.put(f"/shifts/{shift_id}", json=backwards).status_code == 422
    assert client.get("/shifts").json() == [{"id": shift_id, **new}]


def test_many_shifts_can_change_at_once(client):
    sign_in(client)

    def shift(day, hour):
        start = f"2026-12-{day}T{hour}:00:00Z"
        return {"starts_at": start, "ends_at": start.replace(":00:00Z", ":30:00Z")}

    add = [shift(21, 10), shift(22, 10), shift(23, 10), shift(21, 10)]
    assert client.post("/shifts/batch", json={"add": add}).status_code == 204
    first, second, third = client.get("/shifts").json()  # the repeated one is added once

    changes = {"edit": [{"id": first["id"], **shift(21, 15)}], "delete": [third["id"]]}
    assert client.post("/shifts/batch", json=changes).status_code == 204
    assert client.get("/shifts").json() == [{"id": first["id"], **shift(21, 15)}, second]


def test_if_one_change_fails_none_is_saved(client, internet):
    sign_in(client)
    good = {"starts_at": "2026-12-21T10:00:00Z", "ends_at": "2026-12-21T11:00:00Z"}
    other = client.post("/shifts", json=good).json()["id"]
    client.post("/auth/logout")
    internet.subject = "person-2"
    sign_in(client)
    assert client.post("/shifts/batch", json={"add": [good], "delete": [other]}).status_code == 404
    assert client.get("/shifts").json() == []
    assert query("SELECT COUNT(*) AS total FROM shifts")["total"] == 1


def test_anyone_can_answer_the_survey_but_only_members_see_results(client):
    answer = {
        "lang": "es",
        "answers": {"country": "Chile", "hardest": ["=1+1", "housing"], "wish": ""},
    }
    assert client.get("/survey").status_code == 200
    assert client.post("/survey", json=answer).status_code == 204
    assert client.get("/survey/results.csv").status_code == 401
    sign_in(client)
    lines = client.get("/survey/results.csv").text.lstrip("\ufeff").splitlines()
    assert lines[0] == "date,language,country,hardest"
    assert lines[1].endswith(",es,Chile,'=1+1; housing")


def test_survey_rejects_empty_answers_and_ignores_bots(client):
    assert client.post("/survey", json={"lang": "es", "answers": {}}).status_code == 422
    bot = {"lang": "es", "answers": {"country": "Spam"}, "website": "http://spam"}
    assert client.post("/survey", json=bot).status_code == 204
    assert query("SELECT COUNT(*) AS total FROM survey_responses")["total"] == 0


def test_shift_must_end_after_it_starts(client):
    sign_in(client)
    shift = {"starts_at": "2026-12-21T15:00:00Z", "ends_at": "2026-12-21T11:00:00Z"}
    assert client.post("/shifts", json=shift).status_code == 422


def test_time_zone_is_checked(client):
    sign_in(client)
    assert client.patch("/me", json={"timezone": "America/Santiago"}).status_code == 200
    assert client.patch("/me", json={"timezone": "Not/AZone"}).status_code == 422


def test_delete_account_removes_tokens(client):
    sign_in(client)
    assert client.delete("/me").status_code == 204
    assert query("SELECT COUNT(*) AS total FROM connections")["total"] == 0
    assert client.get("/me").status_code == 401


def test_demo_is_off_by_default_and_separate_from_the_real_team(client, monkeypatch):
    assert client.post("/demo").status_code == 404
    sign_in(client)
    monkeypatch.setattr(config, "DEMO_MODE", True)
    assert client.post("/demo").status_code == 204
    names = [member["name"] for member in client.get("/availability").json()["members"]]
    assert len(names) == 3 and all("demo" in name for name in names)


def test_group_b_key_reads_availability_with_emails(client, monkeypatch):
    sign_in(client)
    client.post("/auth/logout")
    monkeypatch.setattr(config, "GROUP_B_API_KEY", "group-b-key")
    answer = client.get(
        "/availability",
        params={"start": START, "days": 1},
        headers={"Authorization": "Bearer group-b-key"},
    )
    assert answer.status_code == 200
    assert [m["email"] for m in answer.json()["members"]] == ["person-1@gmail.test"]


def test_group_b_key_opens_nothing_else(client, monkeypatch):
    sign_in(client)
    client.post("/auth/logout")
    monkeypatch.setattr(config, "GROUP_B_API_KEY", "group-b-key")
    key = {"Authorization": "Bearer group-b-key"}
    for path in ("/me", "/shifts", "/survey/results.csv"):
        assert client.get(path, headers=key).status_code == 401
    assert client.post("/shifts", json={}, headers=key).status_code == 401
    assert client.post("/shifts/batch", json={}, headers=key).status_code == 401
    assert client.patch("/me", json={"timezone": "UTC"}, headers=key).status_code == 401
    assert client.delete("/me", headers=key).status_code == 401
    assert query("SELECT COUNT(*) AS total FROM users")["total"] == 1


def test_wrong_group_b_key_is_refused(client, monkeypatch):
    monkeypatch.setattr(config, "GROUP_B_API_KEY", "group-b-key")
    wrong = {"Authorization": "Bearer not-the-key"}
    assert client.get("/availability", headers=wrong).status_code == 401


def test_group_b_key_is_off_when_the_setting_is_empty(client):
    assert config.GROUP_B_API_KEY == ""
    for token in ("", "anything"):
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/availability", headers=headers).status_code == 401


def test_members_still_use_their_session_for_availability(client, monkeypatch):
    monkeypatch.setattr(config, "GROUP_B_API_KEY", "group-b-key")
    sign_in(client)
    team = client.get("/availability", params={"start": START, "days": 1})
    assert team.status_code == 200
    assert team.json()["members"][0]["email"] == "person-1@gmail.test"


def test_an_old_database_gets_the_email_column(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE users (id INTEGER PRIMARY KEY, team_id TEXT, name TEXT, timezone TEXT)"
    )
    old.execute("INSERT INTO users (team_id, name, timezone) VALUES ('default', 'Old', 'UTC')")
    old.commit()
    old.close()
    monkeypatch.setattr(config, "DATABASE_URL", "")
    monkeypatch.setattr(config, "DATABASE", str(path))
    create_tables()
    create_tables()  # running twice is safe
    assert query("SELECT name, email FROM users")["email"] is None

# Rules for AI helpers in team-calendar (Group A)

This repository (GitHub: Organizador-de-tareas) holds team-calendar. The app lives in `calendar/`. These rules come from the connection pack agreed with Group B.

## The project

- team-calendar is Group A's module: calendar, shifts and availability.
- It is part of Project Switchback, together with Group B's module, W-T Project (tasks, decisions, channels).
- Group B's app: https://wt-proyect.pages.dev, with its API at `/v1`.

## The shared contract (agreed by both groups)

- **Data owners:**
  - Group A owns events and availability.
  - Group B owns tasks.
  - Each side reads the other's data only through the API, never through the database.
- **Times:** UTC in ISO 8601 (`2026-12-21T16:00:00Z`). Screens convert to local time.
- **IDs:** other modules store IDs, never copies of names or time zones.
- **Privacy:** private calendar details never leave Group A. Others see only busy or free.
- **Unknown is not free:** if a calendar can't be read, say so (`status: "reconnect_needed"`, `unknown_members`). Never report it as free.
- **Tasks:** each task has exactly one `owner_id`, plus an optional team in `assignee_ids` (up to 4 more people).

## `/availability` is used by Group B. Keep it stable.

- Group B's server calls `GET /availability?start=<ISO>&days=<1..14>&minutes=30` with `Authorization: Bearer <GROUP_B_API_KEY>`.
- Group B reads these fields: `members[].email`, `members[].name`, `members[].timezone`, `members[].status` and `members[].busy[].start/end`.
- **Do not rename or remove these fields**, and do not change their meaning, without telling Group B first.
- **Adding** new fields is fine.
- The key opens only `/availability`, read-only. Never let it open `/me`, `/shifts` or anything that writes.
- Compare keys with `secrets.compare_digest`. An empty `GROUP_B_API_KEY` means the key option is off.

## Secrets

- Never commit `.env`, keys, tokens or the Neon `DATABASE_URL`.
- Never print secrets in logs, errors, issues or chats.
- `SESSION_SECRET`, `TOKEN_KEY` and `INVITE_CODE` are internal. Never share them with Group B or anyone else.
- `GROUP_B_API_KEY` is shared with Group B privately, one to one.

## Working rules

- Run `cd calendar && pytest && ruff check .` before every pull request. All must pass.
- Small pull requests, with tests. Never push to `main`, never force-push, never merge your own PR without review.
- Write docs and comments in plain, short English.
- MIT-compatible code only: do not copy GPL or AGPL code. Pin dependencies in `requirements.txt`.
- If a change touches the shared contract above, write it in `docs/adr/` and tell Group B.

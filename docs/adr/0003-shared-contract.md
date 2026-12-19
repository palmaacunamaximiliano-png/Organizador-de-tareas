# ADR-0003: Shared contract between Calendar and Communication

- **Status:** Proposed
- **Date:** 2026-12-18
- **Deciders:** Group A and Group B (add names)

ADR-0002 stays reserved for the stack decision.

## Context

Group A builds calendar and availability. Group B builds channels, tasks and owners. Both need the same people and teams. If each group defines them alone, the modules will not fit together.

## Options considered

1. **One shared database, both modules read every table.** Fast to start. Any table change can break the other group.
2. **Two modules that talk only through an API.** Clear boundary, each group moves alone. Needs an agreed format first.
3. **Event bus between modules.** Very decoupled. Too much for a small team this week.

## Decision

Proposed: option 2. Each kind of data has one owner, and the other module uses it through the API.

| Data | Owner | Minimum fields |
|---|---|---|
| User | Core (Group A hosts it at first) | `id`, `name`, `timezone` |
| Team | Core (Group A hosts it at first) | `id`, `name`, `member_ids` |
| Event (shift or meeting) | Group A | `id`, `team_id`, `title`, `starts_at`, `ends_at`, `attendee_ids`, `task_id` (optional) |
| Task | Group B | `id`, `team_id`, `title`, `owner_id`, `status`, `due_at` (optional) |

### Rules

1. Times travel in UTC, ISO 8601: `2026-12-21T16:00:00Z`. Each screen converts to local time.
2. Every record has a `team_id`.
3. Other modules store IDs, never copies of names or time zones.
4. Every task has exactly one `owner_id`.
5. Private calendar details never leave Group A. Others see only busy or free.
6. "Unknown" is never shown as "free".

### How they talk

- Group B asks `GET /availability` before proposing a meeting or a due date.
- Group A will accept `task_id` in an event, so a meeting links back to its task.

## Consequences

- **Easier:** working in parallel, testing alone, replacing one module.
- **Harder:** changes to these fields need agreement from both groups.
- **Today's prototype covers part of this:** users, shifts and availability. Teams, meetings and access for Group B's module are not built yet.

## To agree with Group B

1. Are users and teams a third, shared module?
2. Are IDs numbers or text (UUID)?
3. How does Group B's module sign in to our API?
4. Which task statuses do we use?

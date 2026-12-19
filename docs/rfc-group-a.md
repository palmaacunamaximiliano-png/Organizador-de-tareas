# RFC: Calendar and availability (Group A)

- **Status:** Draft, for Group A to discuss
- **Authors (Group A):** Clemente Páez, Matias Vela, Maximiliano Palma
- **Users of the tool:**
  - Clemente Páez
  - Matias Vela
  - Maximiliano Palma
  - Jean Carlo Vignatti
  - Francesco Gangitano
  - André (last name)

## Problem

We work different shifts, in different time zones, with different calendars. Nobody can see when the team is free.

## Goal

In one view, we know when everyone can work and meet.

## What we will build

1. Sign in with Google or Microsoft, and link both to one person.
2. Read busy times from each person's main calendar.
3. Manual shifts, for work that is not in any calendar.
4. One team view: busy times, plus common free slots that respect each person's night.
5. An API that Group B can use.

## What we will reuse

| Tool | Decision | Why |
|---|---|---|
| Google Calendar API, Microsoft Graph | **Use** | Official, and both offer permissions limited to availability or basic event data. |
| FastAPI, httpx | **Use** | Small, and generates API docs by itself. Proposed stack, pending team agreement. |
| Cal.diy (MIT) | **Learn from, do not adopt now** | Built for booking pages. Its README warns that self-hosting needs advanced server and database knowledge, and team features were removed. The MIT license lets us reuse parts later if we keep its notice. |
| Crab Fit (GPLv3) | **Ideas only** | Good heat map idea. Copying its code would bring GPL obligations into our MIT repo. |
| Rallly (AGPLv3) | **Do not use** | Polls solve a different problem, and the mentor notes that multi-user self-hosting needs a paid license. |

## What we will not build (for now)

- Creating or editing calendar events. Reading is safer and enough for the goal.
- Booking pages, polls, reminders or video calls.
- Chat and tasks. Those belong to Group B.
- Apple Calendar.

## Privacy

We store name, time zone, shifts, the provider's account ID and an encrypted access token. Calendar busy times are read when needed and not stored. Event titles are never requested.

## Risks

| Risk | Plan |
|---|---|
| Google ends authorizations after 7 days while the app is in Testing | Accept it this week. Show "reconnect needed", never "free". Review publishing later. |
| A university or employer blocks our Microsoft app | Personal account or manual shifts. |
| Free hosting erases local files (Render does this on restart) | Keep the data in Neon's free Postgres, which has no time limit. Render's free one expires after 30 days. |
| GitHub Pages cannot run the API | Pages for a future frontend, a separate host for the API. |

## Done when

- Every member appears in the team view with a real calendar or shifts.
- We schedule one real meeting using it.

## Open questions

1. Who in Group A owns Google, Microsoft, the interface and deployment?
2. Is 22:00 to 08:00 right for "night", given our shifts?
3. Is Python the right stack for both groups?

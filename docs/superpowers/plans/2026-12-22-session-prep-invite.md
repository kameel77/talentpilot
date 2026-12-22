# Session prep invite (step 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A coach invites a participant by email to a password-less preparation page that shows their Top 5 or lets them upload the Gallup PDF.

**Architecture:** New `session_preps` table with a hashed, expiring, revocable token. Coach endpoints under `/api/session-preps`, public endpoints under `/api/prepare` with the token in the `X-Prepare-Token` header. The Next.js page `/prepare` reads the token from the URL fragment and talks only to the public endpoints. Everything sits behind `SESSION_PREP_ENABLED` (default `false`).

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest; Next.js, TypeScript, next-intl.

**Spec:** `docs/superpowers/specs/2026-12-22-session-prep-invite-design.md`

## Global Constraints

- Before grepping or reading source, orient with `graphify query/explain/path`; after code changes run `graphify update .`. Never commit `graphify-out/`.
- Code and comments in English. UI strings in `frontend/messages/pl.json` and `en.json`, never inline.
- Talent names come from backend translations, never from a frontend map.
- Dead link in any form: HTTP 404, detail `"Preparation link not found"`.
- All datetimes: convert to UTC before saving; treat naive values read back as UTC (pattern `routers/invitations.py:268-270`). One helper `as_utc(dt)` in `backend/utils.py`, used by service and schemas. SQLite drops offsets, so without this tests fail for the wrong reason.
- No back-reference relationship on `User` for the new tables; relationships on `SessionPrep` name `foreign_keys` explicitly. Otherwise `db.delete(user)` tries to null a NOT NULL column.
- Never log token, link, full email, coach message or talents.
- Existing behaviour of `/invitations/*`, `/users/{id}/resend-invitation`, `gallup.py` and team targets in `PersonForm` stays unchanged.
- No push, no deploy, no production data. Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. Participant is moved to a company or team, or deactivated, after the mail went out: link returns 404 (Task 2).
2. Coach message or a name contains HTML or a line break: rendered as text, no header injection (Task 1).
3. Coach imports the report while the participant has the preview open: confirm returns 409 and keeps the coach's data (Task 2).
4. Session time near midnight or across DST: mail and page show the same local date and time (Tasks 1 and 3).
5. SMTP fails: invite is kept, coach sees the failure and can copy a working link (Tasks 1 and 3).

---

### Task 1: Invites, email and coach API

**Files:**
- Create: `backend/alembic/versions/c9d0e1f2a3b4_add_session_preps.py` (down_revision `b8c9d0e1f2a3`), `backend/services/session_prep_service.py`, `backend/routers/session_preps.py`, `backend/tests/test_session_preps.py`
- Modify: `backend/models.py`, `backend/schemas.py`, `backend/main.py`, `backend/services/email_service.py`, `backend/requirements.txt` (add `tzdata` if absent)

**Interfaces — Produces:**

`SessionPrep` columns: `id`; `participant_id`, `coach_id` (FK users, CASCADE, indexed, not null); `created_by` (FK users, SET NULL); `token_hash` String(64) unique; `session_at` tz datetime; `timezone` String(64); `message` Text null; `language` String(10); `expires_at` tz datetime; `revoked_at` null; `email_status` String(20) (`pending|sent|failed`); `last_sent_at` null; `upload_attempts` int default 0; `report_uploaded_at` null; `report_name_mismatch` bool default false; `created_at`.

`SessionPrepSend` (table `session_prep_sends`), the send log that survives deletion of preps, profiles and coaches: `id`; `coach_id` Integer without FK, indexed; `recipient_hash` String(64) indexed (SHA-256 of the normalized email); `sent_at` tz datetime indexed. Rows older than 48 h are deleted on insert.

Settings in `config.py`: `session_prep_enabled: bool = False`, `session_prep_daily_limit_coach: int = 20`, `session_prep_daily_limit_recipient: int = 3`, `session_prep_daily_limit_global: int = 300`. Add `SESSION_PREP_ENABLED` to `docker-compose.prod.yml` as `${SESSION_PREP_ENABLED:-false}`, to the dev compose file and to `backend/.env.example`.

Service `session_prep_service.py`:
- `is_eligible_pair(db, coach: User, participant: User) -> bool`: coach is active with role COACH; participant has role USER, is not superadmin and is `is_active or is_ghost`; `participant.organization_id == coach.organization_id`; that organization has `is_workspace`; participant is in no team. Never use `check_user_access`: it lets superadmins, admins and managers through.
- `create_prep(db, *, actor: User, participant: User, coach: User, session_at: datetime, timezone_name: str, message: str | None) -> tuple[SessionPrep, str]` (raw token second; revokes earlier active preps of the pair; `language` = the participant's organization language, `pl` unless `en`)
- `rotate_token(db, prep) -> str` (new hash, resets `upload_attempts`)
- `resolve_active_prep(db, raw_token: str) -> SessionPrep | None` (spec rule 7, re-checks `is_eligible_pair`)
- `prep_link(prep, raw_token) -> str` = `{frontend_url}/prepare?lang={prep.language}#{raw_token}`
- `reserve_send(db, *, coach_id: int, recipient: str) -> None`: raises 429 `SEND_LIMIT` when any of the three limits is reached, otherwise writes the log row. Runs before the prep is created or rotated, in the same transaction, so a refused send changes nothing. Failed sends count too.
- `deliver_prep_email(db, prep, raw_token) -> None` (runs after commit, then stores `email_status` and `last_sent_at`)

Email: `EmailService.send_email(to_email, subject, html_content, *, from_name=None, reply_to=None) -> bool` (`True` only after a successful SMTP send; existing callers unaffected), `send_session_prep_email(...) -> bool` with the spec copy in PL and EN. Every user value goes through `html.escape`; line breaks are stripped from header values; the From header uses `email.utils.formataddr`. Dates are formatted in `prep.timezone`.

Endpoints (`/api/session-preps`, JWT). With the flag off all except `/config` return 404.

| Method | Body | Result |
|---|---|---|
| `GET "/config"` | – | `{enabled: bool}` |
| `POST ""` | `participant_id, session_at (offset required), timezone="Europe/Warsaw", message?, coach_id?` | 201 `SessionPrepWithLink` |
| `GET ""` | – | newest prep per participant of the calling coach, only pairs that are still eligible |
| `POST "/{id}/resend"` | – | 200 `SessionPrepWithLink`; re-checks eligibility and email |
| `POST "/{id}/confirm-report"` | – | 200 `SessionPrepResponse`, clears `report_name_mismatch` |
| `DELETE "/{id}"` | – | 204, sets `revoked_at` |

`SessionPrepResponse`: `id, participant_id, session_at, timezone, message, expires_at, revoked_at, email_status, last_sent_at, has_report, report_uploaded_at, report_name_mismatch, status`. `status`, first match wins: `revoked`, `expired`, `check_report` (has report and mismatch), `report_ready` (has report), `email_failed`, `awaiting_report`. `SessionPrepWithLink` adds `link`.

`coach_id` defaults to the caller when the caller has role COACH, with or without the superadmin flag. Errors: 403 for ADMIN, MANAGER and USER without the superadmin flag, and for a non-superadmin naming another `coach_id`; 404 for a prep that is not the caller's (superadmin may act on any); 400 with `detail.code` = `PARTICIPANT_NOT_ELIGIBLE` (pair fails `is_eligible_pair`, or participant not found, same answer), `PARTICIPANT_EMAIL_REQUIRED`, `SESSION_DATE_INVALID`, `TIMEZONE_INVALID`, `MESSAGE_HAS_LINK` (`http://`, `https://` or `www.`, case-insensitive), `COACH_REQUIRED` (superadmin without role COACH and without `coach_id`); 409 `PREP_NOT_ACTIVE` for resending a revoked or expired prep; 429 `RESEND_TOO_SOON` (60 s since `last_sent_at`) or `SEND_LIMIT`.

- [ ] **Step 1: Write failing tests** in `test_session_preps.py`, patching SMTP at `services.email_service.smtplib`:
  - `test_coach_invites_own_client`: 201, link contains a token, DB holds only its SHA-256, `expires_at == session_at + 24h`, status `awaiting_report`
  - `test_admin_manager_user_forbidden`, `test_coach_cannot_name_other_recipient`: 403
  - `test_not_eligible`: other coach's client, person in a client company the coach can access, person in a team, deactivated account, unknown id → 400 `PARTICIPANT_NOT_ELIGIBLE`
  - `test_coach_with_superadmin_flag_invites_as_self`
  - `test_feature_flag_off`: 404 everywhere, `/config` says `false` (all other tests enable the flag in a fixture)
  - `test_superadmin_invites_for_coach`, `test_superadmin_without_coach_id_rejected`
  - `test_placeholder_email_rejected`, `test_session_date_must_be_future_and_within_year`, `test_naive_datetime_rejected`, `test_unknown_timezone_rejected`
  - `test_new_invite_revokes_previous`, `test_resend_rotates_token`, `test_resend_too_soon`, `test_resend_revoked_conflict`, `test_message_with_link_rejected`
  - `test_coach_limit_survives_profile_deletion`, `test_recipient_limit_across_coaches`, `test_global_limit`, `test_refused_send_keeps_old_link_working`
  - `test_confirm_report_clears_mismatch`
  - `test_list_returns_only_own_newest`, `test_revoke_foreign_prep_404`
  - `test_smtp_failure_reported`: status `email_failed`, link still returned; same when SMTP is not configured
  - `test_email_escapes_html_and_header_newlines`: message `<script>`, coach name with `\r\n`
  - `test_offset_input_stored_as_utc`: `+02:00` input and its UTC equivalent give the same stored instant
  - `test_email_local_time_across_dst`: `2027-03-28T22:30:00+00:00` in Europe/Warsaw renders 29 March, 00:30
  - `test_logs_have_no_token_or_email`
- [ ] **Step 2:** `cd backend && .venv/bin/python -m pytest tests/test_session_preps.py -q` → all fail
- [ ] **Step 3:** Implement model, migration, schemas, service, email, router and registration
- [ ] **Step 4:** Same command → all pass; full `pytest -q` → no new failures against the baseline taken before the change
- [ ] **Step 5:** Commit `feat(session-prep): add invites, email and coach API`

### Task 2: Public preparation API

**Files:**
- Create: `backend/routers/prepare.py`, `backend/services/talent_import.py`, `backend/tests/test_prepare_public.py`
- Modify: `backend/main.py`, `backend/schemas.py`

**Interfaces — Consumes:** `resolve_active_prep`, `as_utc`. **Produces** (prefix `/api/prepare`, outside `/api/public` because `GET /api/public/{slug_or_token}` would swallow it; `public_rate_limiter` on the router; token only in header `X-Prepare-Token`, missing header → the same 404):

- `GET ""` → `{participant_first_name, coach_name, coach_certified, session_at, timezone, message, language, expires_at, has_report, report_uploaded_at, top5: [{rank, code, name, domain}]}`. Headers `Cache-Control: no-store`, `X-Robots-Tag: noindex, nofollow`. `coach_certified` respects the coach's `show_certification`.
- `POST "/report?confirm=false|true"`, raw PDF bytes as the request body (`Content-Type: application/pdf`, no multipart) → `{saved, name_mismatch, detected_name, top5}`; same headers.
- `import_rankings(db, user_id: int, rankings: dict[str, int]) -> None` in `talent_import.py`: validates codes, writes `UserTalent`, does not commit.

FastAPI reads multipart bodies to disk before dependencies run, so the report handler is `async def` without `File`, `Form` or `Body` parameters. Order: resolve the token and count the attempt → reject `Content-Length` over 10 MB → read `request.stream()` and stop above 10 MB → check `%PDF-` → parse and save. Database work and parsing run through `run_in_threadpool`.

Report rules: 409 `REPORT_EXISTS` when the participant has any talent; on confirm lock the participant row with `with_for_update()` and check again. 413 `FILE_TOO_LARGE`, 400 `NOT_A_PDF`. Parser error, or ranks 1–5 not all present, or unknown code → 422 `REPORT_UNREADABLE`. More than 20 attempts → 429 with `detail.code` `UPLOAD_LIMIT` (the rate limiter's 429 has a plain-text `detail`); increment with one atomic UPDATE, committed before reading the body. The temp file is removed in `finally`. Names compare case- and diacritics-insensitively (map `ł` to `l` explicitly), in any order; a file without a name is not a mismatch.

- [ ] **Step 1: Write failing tests**, patching `extract_gallup_rankings` in `routers.prepare`:
  - `test_get_returns_minimal_payload`: exact key set; no email, phone, last name, organisation or ranks 6+
  - an autouse fixture calls `reset_rate_limiter()`; `test_attempt_limit` also resets it inside the loop
  - `test_dead_links_identical_404`: no header, unknown, expired, revoked, coach inactive, participant deactivated, participant moved to a company, participant added to a team, flag off
  - `test_preview_does_not_save`, `test_confirm_saves_full_ranking` (34 rows, `report_uploaded_at` set)
  - `test_upload_rejected_when_talents_exist`, `test_report_added_between_preview_and_confirm_is_kept`: 409, data unchanged
  - `test_name_mismatch_flagged`, `test_name_match_ignores_case_diacritics_order`
  - `test_body_not_read_for_dead_link`, `test_file_too_large` (with and without `Content-Length`), `test_not_pdf`, `test_unreadable_report`, `test_attempt_limit`, `test_temp_file_removed_on_parser_error`
- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_prepare_public.py -q` → all fail
- [ ] **Step 3:** Implement
- [ ] **Step 4:** Both new files and the full suite pass
- [ ] **Step 5:** Commit `feat(session-prep): add public preparation API`

### Task 3: Participant page and coach UI

**Files:**
- Create: `frontend/app/prepare/page.tsx`, `frontend/components/prepare/PreparationPage.tsx`, `frontend/components/session-prep/SessionPrepFields.tsx`, `frontend/components/session-prep/SessionPrepCard.tsx`, `frontend/components/session-prep/SessionPrepBadge.tsx`
- Modify: `frontend/next.config.ts`, `frontend/lib/api.ts`, `frontend/components/clients/add-client/PersonForm.tsx`, `AddClientFlow.tsx`, `shared.tsx`, `frontend/components/clients/IndividualClientsTab.tsx`, `frontend/app/(dashboard)/dashboard/users/[id]/page.tsx`, `frontend/messages/pl.json`, `en.json`

**Interfaces — Consumes:** the endpoints of Tasks 1 and 2. **Produces:** `api.sessionPreps.{config,create,list,resend,confirmReport,revoke}` and `api.prepare.{get,uploadReport}`. Public calls must not send a JWT and must not trigger the login redirect on error.

Behaviour:
- `page.tsx`: metadata `robots: noindex, nofollow` and `referrer: "no-referrer"`; locale from `?lang=` (`pl` unless `en`), overriding the cookie for this page only by a nested `NextIntlClientProvider` with the `prepare` namespace.
- `next.config.ts` `headers()` for `/prepare`: `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex, nofollow`.
- The token is read once from `window.location.hash`, kept in component state and sent only as `X-Prepare-Token`. It stays in the address bar so that a refresh works. Never put it in storage.
- The privacy note from the spec sits before the upload button and at the bottom.
- `PreparationPage`: loading, dead link ("Ten link już nie działa. Poproś coacha o nowy."), network error with retry, and the content from the spec. File chosen → preview with Top 5 and the question "Czy to twój wynik?" → confirm. Mismatch shows a warning in the preview. Every error code has its own message and the user can choose another file. After a 409 reload the data. Labelled inputs, visible focus, usable at 360 px.
- `SessionPrepFields`: date, time, message (500 characters with a counter). `session_at` is built with the browser's offset for the chosen date, `timezone` from `Intl.DateTimeFormat().resolvedOptions().timeZone`.
- `PersonForm`: for `organizationId` targets the `invite` source becomes "Zaproś do przygotowania" with `SessionPrepFields`; after `createGhostInvite` it calls `api.sessionPreps.create` **instead of** `resendInvitation`, so only one mail goes out. Retry after a failure must not create a second person (existing `created` state). `teamId` targets, and every target while `/config` says disabled, keep today's option and copy.
- `AddClientFlow` done screen: sent, or "Nie udało się wysłać maila" with a copy-link button.
- `SessionPrepCard` on the user page, only for role `coach`, participant role `user`, participant in the coach's own organization and in no team, and the feature enabled: invite form, status, resend, "Raport jest właściwy" for `check_report`, revoke with confirmation, copy link while it is known. A placeholder email shows a field that saves the address first through the existing user update call; on `EMAIL_CONFLICT` show that the address belongs to another account and do not offer a merge.
- `SessionPrepBadge` in `IndividualClientsTab`. A failed list call must not break the client list.

- [ ] **Step 1:** Implement the API client, page and coach UI
- [ ] **Step 2:** `cd frontend && npx tsc --noEmit && npx eslint <changed files> && npm run build` → no new errors; `pl.json` and `en.json` have the same keys
- [ ] **Step 3:** Commit `feat(session-prep): add participant page and coach UI`

### Task 4: Review and live check

- [ ] `arbiter` reviews the whole branch diff against the spec
- [ ] Migration `upgrade head`, `downgrade -1`, `upgrade head` on the local PostgreSQL
- [ ] On the same PostgreSQL: deleting an invited profile, and merging it with another account, removes its preps without an error
- [ ] Browser: invite → page at 360 px and desktop → preview → confirm → status at the coach; dead link; failed mail

## Release gate

The flag stays off in production until the three conditions in the spec section "Warunki włączenia na produkcji" are met. Merging to `dev` or `main` does not enable the feature.

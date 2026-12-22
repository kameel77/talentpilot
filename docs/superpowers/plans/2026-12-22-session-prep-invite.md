# Session prep invite (step 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A coach invites a participant by email to a password-less preparation page that shows their Top 5 or lets them upload the Gallup PDF.

**Architecture:** New `session_preps` table with a hashed, expiring, revocable token. Coach endpoints under `/api/session-preps`, public token endpoints under `/api/public/prepare`. The Next.js page `/prepare/[token]` talks only to the public endpoints.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest; Next.js, TypeScript, next-intl.

**Spec:** `docs/superpowers/specs/2026-12-22-session-prep-invite-design.md`

## Global Constraints

- Before grepping or reading source, orient with `graphify query/explain/path`; after code changes run `graphify update .`. Never commit `graphify-out/`.
- Code and comments in English. UI strings in `frontend/messages/pl.json` and `en.json`, never inline.
- Talent names come from backend translations, never from a frontend map.
- Dead link in any form: HTTP 404, detail `"Preparation link not found"`.
- Never log token, link, full email, coach message or talents.
- Existing behaviour of `/invitations/*`, `/users/{id}/resend-invitation`, `gallup.py` and team targets in `PersonForm` stays unchanged.
- No push, no deploy, no production data. Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. Coach loses access or participant is deactivated after the mail went out: link returns 404 (Task 2).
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

`SessionPrep` columns: `id`; `participant_id`, `coach_id` (FK users, CASCADE, indexed, not null); `created_by` (FK users, SET NULL); `token_hash` String(64) unique; `session_at` tz datetime; `timezone` String(64); `message` Text null; `language` String(10); `expires_at` tz datetime; `revoked_at` null; `email_status` String(20) (`pending|sent|failed`); `last_sent_at` null; `send_count` int default 0; `upload_attempts` int default 0; `report_uploaded_at` null; `report_name_mismatch` bool default false; `created_at`.

Service:
- `create_prep(db, *, actor: User, participant: User, coach: User, session_at: datetime, timezone_name: str, message: str | None) -> tuple[SessionPrep, str]` (raw token second; revokes earlier active preps of the same pair)
- `rotate_token(db, prep) -> str` (new hash, resets `upload_attempts`, not `created_at`)
- `resolve_active_prep(db, raw_token: str) -> SessionPrep | None` (all conditions of spec rule 5; coach access through `check_user_access(db, coach, participant)`; participant must be `is_active or is_ghost`)
- `prep_link(prep, raw_token) -> str` = `{frontend_url}/prepare/{raw_token}?lang={prep.language}`
- `deliver_prep_email(db, prep, raw_token) -> None` (sends after the row is committed, then stores `email_status` and `last_sent_at`)

Email: `EmailService.send_email(to_email, subject, html_content, *, from_name=None, reply_to=None) -> bool` (`True` only after a successful SMTP send; existing callers unaffected), `send_session_prep_email(...) -> bool` with the spec copy in PL and EN. Every user value goes through `html.escape`; line breaks are stripped from header values; the From header uses `email.utils.formataddr`. Dates are formatted in `prep.timezone`.

Endpoints (`/api/session-preps`, JWT):

| Method | Body | Result |
|---|---|---|
| `POST ""` | `participant_id, session_at (offset required), timezone="Europe/Warsaw", message?, coach_id?` | 201 `SessionPrepWithLink` |
| `GET ""` | – | caller's newest prep per participant, `list[SessionPrepResponse]` |
| `POST "/{id}/resend"` | – | 200 `SessionPrepWithLink` |
| `DELETE "/{id}"` | – | 204, sets `revoked_at` |

`SessionPrepResponse`: `id, participant_id, session_at, timezone, message, expires_at, revoked_at, email_status, last_sent_at, has_report, report_uploaded_at, report_name_mismatch, status`. `status`: `revoked | expired | email_failed | awaiting_report | check_report | report_ready`, first match in that order, except that a present report wins over `email_failed`. `SessionPrepWithLink` adds `link`.

Errors: 403 for ADMIN, MANAGER, USER, for a non-superadmin sending `coach_id`, and for a coach without access; 404 for a prep that is not the caller's; 400 with `detail.code` = `PARTICIPANT_EMAIL_REQUIRED`, `PARTICIPANT_NOT_ELIGIBLE`, `SESSION_DATE_INVALID`, `TIMEZONE_INVALID`, `COACH_REQUIRED` (superadmin without `coach_id`) or `COACH_NOT_ELIGIBLE`; 409 `PREP_NOT_ACTIVE` for resending a revoked or expired prep; 429 `SEND_LIMIT` (50 per coach per 24 h, resends counted) or `RESEND_TOO_SOON` (60 s). Superadmin may resend and revoke any prep.

Send limit: sum `send_count` over the coach's preps whose `last_sent_at` falls in the last 24 h. Failed attempts count too. Counting older sends of the same row is acceptable.

- [ ] **Step 1: Write failing tests** in `test_session_preps.py`, patching SMTP at `services.email_service.smtplib`:
  - `test_coach_invites_own_client`: 201, link contains a token, DB holds only its SHA-256, `expires_at == session_at + 24h`, status `awaiting_report`
  - `test_admin_manager_user_forbidden`, `test_coach_cannot_invite_foreign_client`, `test_coach_cannot_name_other_recipient`: 403
  - `test_superadmin_invites_for_coach` and `test_superadmin_coach_without_access_rejected`
  - `test_placeholder_email_rejected`, `test_session_date_must_be_future_and_within_year`, `test_naive_datetime_rejected`, `test_unknown_timezone_rejected`
  - `test_new_invite_revokes_previous`, `test_resend_rotates_token`, `test_resend_too_soon`, `test_resend_revoked_conflict`, `test_daily_send_limit`
  - `test_list_returns_only_own_newest`, `test_revoke_foreign_prep_404`
  - `test_smtp_failure_reported`: status `email_failed`, link still returned; same when SMTP is not configured
  - `test_email_escapes_html_and_header_newlines`: message `<script>`, coach name with `\r\n`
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

**Interfaces — Consumes:** `resolve_active_prep`. **Produces** (`/api/public/prepare`, `public_rate_limiter` on the router):

- `GET "/{token}"` → `{participant_first_name, coach_name, coach_certified, session_at, timezone, message, language, expires_at, has_report, report_uploaded_at, top5: [{rank, code, name, domain}]}`. Headers `Cache-Control: no-store`, `X-Robots-Tag: noindex, nofollow`. `coach_certified` respects the coach's `show_certification`.
- `POST "/{token}/report"` multipart `file`, form `confirm: bool = false` → `{saved, name_mismatch, detected_name, top5}`; same headers.
- `import_rankings(db, user_id: int, rankings: dict[str, int]) -> None` in `talent_import.py`: validates codes, writes `UserTalent`, does not commit.

Report rules: 409 `REPORT_EXISTS` when the participant has any talent; on confirm lock the participant row with `with_for_update()` and check again. Read at most 10 MB + 1 byte → 413 `FILE_TOO_LARGE`. No `%PDF-` prefix → 400 `NOT_A_PDF`. Parser error, or ranks 1–5 not all present, or unknown code → 422 `REPORT_UNREADABLE`. More than 20 attempts → 429 `UPLOAD_LIMIT`; the counter is committed before parsing. The temp file is removed in `finally`. Names compare case- and diacritics-insensitively, in any order; a file without a name is not a mismatch. Handlers are sync `def`, so parsing stays in the threadpool.

- [ ] **Step 1: Write failing tests**, patching `extract_gallup_rankings` in `routers.prepare`:
  - `test_get_returns_minimal_payload`: exact key set; no email, phone, last name, organisation or ranks 6+
  - `test_dead_links_identical_404`: unknown, expired, revoked, coach inactive, coach without access, participant deactivated
  - `test_preview_does_not_save`, `test_confirm_saves_full_ranking` (34 rows, `report_uploaded_at` set)
  - `test_upload_rejected_when_talents_exist`, `test_report_added_between_preview_and_confirm_is_kept`: 409, data unchanged
  - `test_name_mismatch_flagged`, `test_name_match_ignores_case_diacritics_order`
  - `test_file_too_large`, `test_not_pdf`, `test_unreadable_report`, `test_attempt_limit`, `test_temp_file_removed_on_parser_error`
- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_prepare_public.py -q` → all fail
- [ ] **Step 3:** Implement
- [ ] **Step 4:** Both new files and the full suite pass
- [ ] **Step 5:** Commit `feat(session-prep): add public preparation API`

### Task 3: Participant page and coach UI

**Files:**
- Create: `frontend/app/prepare/[token]/page.tsx`, `frontend/components/prepare/PreparationPage.tsx`, `frontend/components/session-prep/SessionPrepFields.tsx`, `frontend/components/session-prep/SessionPrepCard.tsx`, `frontend/components/session-prep/SessionPrepBadge.tsx`
- Modify: `frontend/lib/api.ts`, `frontend/components/clients/add-client/PersonForm.tsx`, `AddClientFlow.tsx`, `shared.tsx`, `frontend/components/clients/IndividualClientsTab.tsx`, `frontend/app/(dashboard)/dashboard/users/[id]/page.tsx`, `frontend/messages/pl.json`, `en.json`

**Interfaces — Consumes:** the endpoints of Tasks 1 and 2. **Produces:** `api.sessionPreps.{create,list,resend,revoke}` and `api.prepare.{get,uploadReport}`. Public calls must not send a JWT and must not trigger the login redirect on error.

Behaviour:
- `page.tsx`: metadata `robots: noindex, nofollow` and `referrer: "no-referrer"`; locale from `?lang=` (`pl` unless `en`), overriding the cookie for this page only by a nested `NextIntlClientProvider` with the `prepare` namespace.
- `PreparationPage`: loading, dead link ("Ten link już nie działa. Poproś coacha o nowy."), network error with retry, and the content from the spec. File chosen → preview with Top 5 and the question "Czy to twój wynik?" → confirm. Mismatch shows a warning in the preview. Every error code has its own message and the user can choose another file. After a 409 reload the data. Labelled inputs, visible focus, usable at 360 px.
- `SessionPrepFields`: date, time, message (500 characters with a counter). `session_at` is built with the browser's offset for the chosen date, `timezone` from `Intl.DateTimeFormat().resolvedOptions().timeZone`.
- `PersonForm`: for `organizationId` targets the `invite` source becomes "Zaproś do przygotowania" with `SessionPrepFields`; after `createGhostInvite` it calls `api.sessionPreps.create`. Retry after a failure must not create a second person (existing `created` state). `teamId` targets keep today's option and copy.
- `AddClientFlow` done screen: sent, or "Nie udało się wysłać maila" with a copy-link button.
- `SessionPrepCard` on the user page, only for role `coach` and participant role `user`: invite form, status, resend, revoke with confirmation, copy link while it is known. A placeholder email shows a field that saves the address first through the existing user update call.
- `SessionPrepBadge` in `IndividualClientsTab`. A failed list call must not break the client list.

- [ ] **Step 1:** Implement the API client, page and coach UI
- [ ] **Step 2:** `cd frontend && npx tsc --noEmit && npx eslint <changed files> && npm run build` → no new errors; `pl.json` and `en.json` have the same keys
- [ ] **Step 3:** Commit `feat(session-prep): add participant page and coach UI`

### Task 4: Review and live check

- [ ] `arbiter` reviews the whole branch diff against the spec
- [ ] Migration `upgrade head`, `downgrade -1`, `upgrade head` on the local PostgreSQL
- [ ] Browser: invite → page at 360 px and desktop → preview → confirm → status at the coach; dead link; failed mail

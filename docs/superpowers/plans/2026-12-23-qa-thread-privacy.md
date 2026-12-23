# Q&A Thread Privacy (Stage 0) Implementation Plan

> **For agentic workers:** execute task by task, test first. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Deleting a Q&A thread really removes its content from the database, and an author can always see and delete their own threads.

**Architecture:** A new `backend/services/conversation_service.py` owns row locking, content scrubbing and deletion. `routers/qa.py` calls it from both answer paths and from DELETE. No migration.

**Tech Stack:** FastAPI, SQLAlchemy, PostgreSQL + pgvector (SQLite in unit tests), Next.js, next-intl.

**Spec:** `docs/superpowers/specs/2026-12-23-situation-conversations-design.md`, section "Etap 0". Stages 1 and 2 are out of scope: no `kind`, no feature flag, no prompt changes.

## Global Constraints

- No schema change and no Alembic migration.
- `user_queries` rows survive deletion because they count towards the 24 h limit. Scrubbed values: `question=""`, `question_hash=""`, `embedding=[0.0]*1536`, `target_user_id=None`.
- Delete child rows explicitly. SQLite in tests does not enforce `ON DELETE CASCADE`.
- Every path that touches a thread and its answers locks the thread row FIRST, before it inserts or deletes anything.
- Never log question or answer text.
- Code and comments in English. UI copy in PL and EN.

## Review Focus

- Thread deleted while its answer is being generated: no orphan answer, question scrubbed, daily count unchanged (Task 1).
- Another user's or another organization's thread: DELETE stays 404 and touches nothing (Task 1).
- Thread about a person whose account was deleted (`target_user_id` NULL, context `team`): listed as locked, deletable (Task 2).
- Locked entries must leak neither title nor name nor ids of the person (Task 2).
- Deleting one thread leaves the same author's other threads, and the queries of other users, intact (Task 1).

---

### Task 1: Complete deletion, safe against a finishing answer

**Files:**
- Create: `backend/services/conversation_service.py`
- Modify: `backend/routers/qa.py` (`_persist_thread_turn`, `query_qa`, `query_qa_stream`, `delete_thread`)
- Test: `backend/tests/test_thread_privacy.py`, `backend/tests/pg/test_thread_delete_concurrency.py`

**Interfaces, produced:**

```python
def lock_owned_thread(db: Session, *, thread_id: int, user_id: int, organization_id: int) -> ConversationThread | None
    # SELECT ... FOR UPDATE with populate_existing(); None when missing or not owned
def scrub_queries(db: Session, query_ids: Collection[int]) -> None
    # scrubs these rows AND rows whose matched_query_id is in query_ids; no commit; no-op when empty
def delete_thread_content(db: Session, thread: ConversationThread) -> None
    # thread must already be locked; collects query_ids from messages AFTER the lock; no commit
```

`delete_thread_content` order: collect ids → answer ids → `UserFeedback` (by answer id OR query id, scrubbed matched rows included) → `AnswerReview` → `GeneratedAnswer` → `scrub_queries` → messages → thread.

- [ ] **Step 1: Failing unit tests** in `test_thread_privacy.py`. Reuse the mock pattern of `_patch_qa_mocks` in `test_conversation_threads.py` (import it).
  - `test_delete_thread_removes_all_content`: two turns, one feedback with `comment="sekret-komentarz"`, one `AnswerReview` with `edited_text`, one extra `UserQuery` with `matched_query_id` pointing at turn 1. After DELETE (204): zero `ConversationThread`, `ConversationMessage`, `GeneratedAnswer`, `AnswerReview`, `UserFeedback` for it; every remaining `UserQuery` has the four scrubbed values; the `UserQuery` count is unchanged; `GET /history` is `[]`.
  - `test_delete_thread_keeps_other_threads`: a second thread of the same author still opens with its original messages.
  - `test_delete_foreign_thread_is_404_and_untouched`: another user, and the right user with another active organization.
  - `test_delete_thread_does_not_reset_daily_limit`: `daily_query_limit=1`, ask, delete, ask again → 429.
  - `test_thread_deleted_during_generation`, parametrized over sync and stream: delete the thread inside the mocked LLM call of turn 2. Sync → 404 `Thread not found`. Stream → an `error` event and no `done`. In both: no `GeneratedAnswer` for the turn 2 query, its row is scrubbed and still exists.
- [ ] **Step 2:** `cd backend && .venv/bin/python -m pytest tests/test_thread_privacy.py -q` → FAIL.
- [ ] **Step 3: Implement.** For an existing thread, both answer paths call `lock_owned_thread` before adding `GeneratedAnswer`. When it returns `None`: roll back, `scrub_queries(db, [query_id])`, commit, then 404 or the SSE `error` event with detail `Ta rozmowa została usunięta.`. This path must not reach `discard_unanswered_query`, which deletes the row and would hand back a paid question.
- [ ] **Step 4:** the same command → PASS.
- [ ] **Step 5: PostgreSQL tests** (`@pytest.mark.postgres`, two sessions and threads, pattern from `test_daily_limit_concurrency.py`). They must drive the real service functions, and the real `_persist_thread_turn` for the writer.
  - `test_delete_waits_for_finishing_answer`: the writer holds the lock, inserts answer and messages, commits; the deleter started meanwhile. Afterwards no answer remains and all queries are scrubbed.
  - `test_finishing_answer_sees_deleted_thread`: the deleter holds the lock and commits first; the writer gets `None` and no answer is stored.
  - `test_similarity_search_ignores_scrubbed_rows`: `find_similar_query` with a scrubbed row present neither raises nor returns it.
- [ ] **Step 6:** `TEST_POSTGRES_URL=<local tp_test* db> .venv/bin/python -m pytest tests/pg -q` → PASS.
- [ ] **Step 7: Commit** `fix(qa): delete thread content completely and safely`.

### Task 2: Author never loses control of a thread

**Files:**
- Modify: `backend/routers/qa.py` (`list_threads`, `get_history`), `backend/schemas.py` (`QAThreadSummary`)
- Test: `backend/tests/test_thread_privacy.py`, and update three existing expectations in `backend/tests/test_conversation_threads.py`

**Interfaces, produced:** `QAThreadSummary.is_locked: bool = False`. A locked item has `title=""`, `target_user_id=None`, `target_user_name=None`, `team_id=None`, `message_count=0`, `context="team"`, real `id`, `created_at`, `updated_at`.

- [ ] **Step 1: Failing tests**
  - `test_locked_thread_after_access_loss`: a USER leaves the shared team. The list contains the thread with exactly the values above, and the response body contains neither the question nor the person's name. Detail and append → 404. DELETE → 204, then gone from the list.
  - `test_locked_thread_after_person_deleted`: the same with `target_user_id=None`, `context="team"`.
  - `test_history_hides_inaccessible_and_other_org`: `/history` omits a query about a person the caller can no longer access and a query from another organization, and still returns an accessible older one when 20 newer inaccessible ones exist.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement.** `list_threads` paginates over all owned threads, locked included. `get_history` gains `active_org_id` and restricts `target_user_id` to accessible people before `LIMIT 20`.
- [ ] **Step 4:** update the three existing tests that assert hidden threads are absent (`test_deleted_target_thread_…`, `test_thread_target_access_revocation_…`, `test_list_threads_pagination_…`). Keep every 404 assertion. Rename the pagination test to describe locked entries, and keep its check that access is computed once per person.
- [ ] **Step 5:** `.venv/bin/python -m pytest tests/test_thread_privacy.py tests/test_conversation_threads.py tests/test_qa_render_mode.py -q` → PASS.
- [ ] **Step 6: Commit** `fix(qa): keep threads deletable after losing access to the person`.

### Task 3: Close the admin path and SQL error logs

**Files:**
- Modify: `backend/routers/admin.py` (`list_pending_queries`, `review_answer`), `backend/database.py`
- Test: `backend/tests/test_thread_privacy.py`

- [ ] **Step 1: Failing tests**
  - `test_admin_cannot_review_thread_answer`, parametrized over `pending`, `approved`, `rejected`: superadmin → 409, no `AnswerReview` and no `KnowledgeItem` created.
  - `test_admin_queries_exclude_thread_answers`: a pending review on a thread answer is not listed, one on a non-thread answer is.
  - `test_engine_hides_sql_parameters`: `database.engine.hide_parameters is True`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3: Implement.** "Belongs to a thread" means a `ConversationMessage` exists with the answer's `query_id`. Set `hide_parameters=True` in `create_engine`.
- [ ] **Step 4:** `.venv/bin/python -m pytest tests/test_thread_privacy.py tests/test_assistant.py tests/test_security_superadmin.py -q` → PASS.
- [ ] **Step 5: Commit** `fix(admin): keep private Q&A threads out of answer review`.

### Task 4: Locked threads in the Q&A screen

**Files:**
- Modify: `frontend/lib/api.ts` (`QAThreadSummary.is_locked: boolean`), `frontend/app/(dashboard)/dashboard/qa/page.tsx` (thread list), `frontend/messages/pl.json`, `frontend/messages/en.json`

- [ ] **Step 1: Implement.** A locked entry is not clickable. It shows the copy below, the date (`updated_at ?? created_at`, current locale) and the existing delete button.

| Key (`qa.`) | PL | EN |
|---|---|---|
| `lockedThread` | Rozmowa niedostępna | Conversation unavailable |
| `lockedThreadHint` | Nie masz już dostępu do tej osoby. Możesz usunąć tę rozmowę. | You no longer have access to this person. You can delete this conversation. |

- [ ] **Step 2:** `cd frontend && npx tsc --noEmit && npx eslint "app/(dashboard)/dashboard/qa/page.tsx" lib/api.ts` → no new errors.
- [ ] **Step 3: Commit** `feat(qa): show locked threads with a delete action`.

### Before deployment (not part of the code)

Read-only check on production. If either number is above 0, Kamil decides what to do with those entries:

```sql
SELECT count(*) FROM answer_reviews r JOIN generated_answers a ON a.id = r.generated_answer_id
 WHERE EXISTS (SELECT 1 FROM conversation_messages m WHERE m.query_id = a.query_id);
SELECT count(*) FROM knowledge_items k
 WHERE EXISTS (SELECT 1 FROM conversation_messages m WHERE m.query_id = k.source_query_id);
```

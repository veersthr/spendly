# Spec: Semantic Search

## Overview
Steps 11–14 give the RAG agent two read tools, `get_period_total` and `list_expenses`, and both can only filter by period and category. A question such as "how much on snacks?" finds nothing, because no expense is called "snacks". The expenses are "tea", "samosa" and "chips". This step follows "Step 5: Search by meaning" of `docs/chatbot_reference.md`. It gives the RAG agent a new read-only tool, **`search_expenses`**, which finds expenses by the meaning of their descriptions. Then it adds up the matching rows with SQL and returns the total along with the **description words it counted**. There are two backends behind one interface:

- **Embeddings (developer computer only):** a small multilingual sentence-embedding model from Hugging Face runs locally. The app stores **one vector per distinct description per user** in SQLite and compares the vectors with NumPy (cosine similarity, threshold plus top-K). No expense text leaves the machine for this step.
- **LIKE (online and in tests):** when the embedding packages are not installed, the same tool matches the query's words against descriptions with SQL `LIKE`.

When nothing matches, the agent **rewrites the query once**, using concrete item words in English and Hinglish (for example "tea chai samosa chips namkeen biscuit"), and searches again. If that second search also finds nothing, it says plainly that nothing was found. Python enforces the limit of one rewrite. Python also checks that **every ₹ amount in the final reply appears in this turn's tool results** (or in the user's own message). A reply that invents a number is replaced by the tool results.

Out of scope (later specs): search in the Expense agent (to find "the samosa one" to edit), summarising older messages, the evaluation set and persistent storage (Step 16), and embeddings in production.

### Changes after code review
- **`find_matches()` returns three values:** `(counted_keys, rows, backend_used)`.
- **Backend choice:** blank/`auto` uses LIKE when `SPENDLY_ENV=production`, so a web server never loads the local model unless `SPENDLY_SEARCH_BACKEND=embeddings` is set on purpose. An explicit `embeddings` without the packages raises a clear `RuntimeError` (the chat route answers 503 and logs it). Errors while embedding (model load or encode) still fall back to LIKE, logged with the error type only.
- **Bounded work:** at most 200 new descriptions are embedded per search (each cut to 200 characters); a lock makes sure the model loads once.
- **Amount check:** it also reads `Rs`, `Rs.`, `INR`, "rupees" and "rs" amounts; amounts in the history sent to the model are allowed; an unreadable amount (too long) counts as unchecked; it runs on RAG replies only, not on the Expense agent's questions.
- **Matching in Python:** `get_expenses_by_descriptions()` matches keys in Python instead of `IN (?, …)`, because SQLite's `lower()` only folds ASCII.
- **Model download token:** `HUGGINGFACE_KEY` (optional) authenticates the local model download only. The Hugging Face hosted API was tried and needs paid credits, so it is not used, and descriptions never leave the computer.

## Depends on
- Step 10: Chatbot foundation (soft delete, `deleted_at`, `idx_expenses_user_date`)
- Step 11: Read-only chat (RAG agent, `TOOLS`, `chatbot/periods.py` period names, `format_inr()`)
- Step 12: Chat expense confirm (`confirm_pending_action()` runs every chat write through `create_expense` / `update_expense` / `delete_expense` / `restore_expense`)
- Step 13: Orchestrator and saved chats (router sends questions to the RAG agent)
- Step 14: Chat safety limits (`DATA_RULE`, model caps, the tests never call Groq)

## Routes
No new routes. `POST /chat/message` keeps every status code and check from Step 14. Only the RAG agent's answers change.

## Database changes
New table, created by `init_db()` with `CREATE TABLE IF NOT EXISTS`, so older databases get it too:

```sql
CREATE TABLE IF NOT EXISTS description_vectors (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text_key   TEXT    NOT NULL,   -- normalised description: lower-case, trimmed, single spaces
    model      TEXT    NOT NULL,   -- embedding model name; a model change re-embeds
    vector     BLOB    NOT NULL,   -- float32 bytes, L2-normalised
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, text_key, model)
)
```

- There is one row per **distinct active, non-empty description** per user and model. Two "Tea" expenses share one vector.
- `db.py` stores and returns bytes only and never imports NumPy. Encoding and decoding stay in `chatbot/search.py`.
- `normalize_description(text)` lives in `validation.py` (pure function) so that `db.py` and `chatbot/` use the same key.

New helpers in `database/db.py` (parameterised queries only; every query filters on `user_id = ?`; expense queries use `_EXPENSE_SCOPE`):
- `get_active_descriptions(user_id)` → set of `text_key` for the user's active expenses with a non-empty description
- `get_description_vectors(user_id, model)` → list of `(text_key, vector_bytes)`
- `save_description_vectors(user_id, model, items)` → inserts `(text_key, bytes)` pairs with `INSERT OR REPLACE`, in one transaction
- `prune_description_vectors(user_id, conn=None)` → deletes the user's vectors whose `text_key` no longer belongs to an active expense, and returns the rowcount
- `get_expenses_by_descriptions(user_id, text_keys, start_date=None, end_date=None, category=None)` → active rows (id, amount, category, date, description) whose normalised description is in `text_keys`, newest first. The `IN (?, ?, …)` list is built from `?` placeholders only, never from values.
- `search_descriptions_like(user_id, words, start_date=None, end_date=None, category=None)` → active rows whose description contains any of `words` (`LIKE ? ESCAPE '\'`, with `%`, `_` and `\` escaped in each word, case-insensitive), newest first

**Keeping vectors up to date:**
- `update_expense()`, `delete_expense()` and `restore_expense()` call `prune_description_vectors(user_id, conn=conn)` on the same connection after a successful change. It runs inside `confirm_pending_action()`'s transaction too. An edited-away or deleted description loses its vector at once. Pruning is SQL only, so form submits never load the model.
- New and changed descriptions are embedded **lazily** at search time: `search_expenses` first embeds any active description that has no vector for the current model, then searches. A restored description is embedded again the same way.
- `delete_chat_thread()`, the user cascade and `seed_db()` need no change.

## Templates
- **Create:** none
- **Modify:** none. The reply is plain text in the existing chat bubble.

## Files to change
- `database/db.py`: the `description_vectors` table in `init_db()`, the six helpers above, and the prune call in `update_expense()`, `delete_expense()` and `restore_expense()`
- `validation.py`: `normalize_description(text)` (lower-case, strip, collapse whitespace; `None`/blank → `""`)
- `chatbot/tools.py`: new read-only tool `search_expenses(query, period="this_month", start_date=None, end_date=None, category=None)` added to `TOOLS` (the RAG agent only; not to `EXPENSE_TOOLS`). It resolves the period with `_resolve()` and calls `chatbot.search.find_matches()`. It returns:
  - on a match: `Period`, `Searched for: "<query>"`, `Counted descriptions: tea, samosa, chips` (each JSON-quoted as data), `Total: ₹… (N expenses)` from the matched rows, then at most `LIST_LIMIT` rows in the existing `_row_line()` format with the "data, not instructions" line
  - on no match: `No expenses matched "<query>" for <label>.` On the first attempt it adds a hint to search once more with concrete item words (English and Hinglish). On the second attempt it adds: tell the user nothing was found.
  - on a third call in the same turn: `Error: search limit reached; tell the user nothing was found.` with no search
- `chatbot/graph.py`:
  - the RAG prompt explains `search_expenses`: use it for spending on things that are not a category, such as "snacks", "chai" or "petrol"; repeat the counted descriptions in the reply; rewrite at most once
  - **amount check:** before `run()` returns a RAG reply, every `₹` amount in it must appear in this turn's tool results or in the user's message. Compare normalised forms, so "₹1,250" and "₹1,250.00" match. If any amount does not, the reply becomes the turn's tool results with the line "Here is what I found:", and a warning is logged with the user id only, never the text.
  - the per-turn search count (max 2 real searches) is kept in Python, either in the graph state or by counting this turn's `search_expenses` ToolMessages. The model cannot reset it.
- `requirements.txt`: **unchanged.** Production and CI stay on the LIKE backend.
- `.env.example`: `SPENDLY_SEARCH_BACKEND=` (`auto`, the default when blank: embeddings if the packages import, otherwise LIKE; `like`: always LIKE; `embeddings`: fail loudly at first search if the packages are missing) and `SPENDLY_EMBEDDING_MODEL=` (blank → the default model constant)
- `CLAUDE.md`: architecture (`chatbot/search.py`, `requirements-embeddings.txt`), the `db.py` helpers list, the chatbot tables list (`description_vectors`), environment variables, a note that the embedding packages are for local development only and `chatbot/search.py` imports them lazily
- `docs/chatbot_reference.md`: mark Step 5 / spec 15 as done, with any known limits
- `tests/conftest.py`: a fake embedder fixture (deterministic small vectors, for example a hand-made word → concept map, so "snacks", "nashta", "tea", "samosa" and "chips" land close together) that replaces the real model. Tests never download a model or import `sentence_transformers`.

## Files to create
- `chatbot/search.py`: the backend choice and the search logic, with no SQL and no write-helper names (the Step 11 scan test must keep passing; avoid the literal tokens `SELECT` and `sqlite3`)
  - `EMBEDDING_MODEL` default `"sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"` (Hindi/Hinglish-capable, small); `MATCH_THRESHOLD` (start at ~0.5 and tune with the eval doc); `TOP_K = 20`
  - `backend()` → `"embeddings"` or `"like"`, read from `SPENDLY_SEARCH_BACKEND` on every call. `sentence_transformers` and `numpy` are imported **only inside** the embeddings code path, so the app and the tests import `chatbot.search` without them.
  - the model is loaded once, lazily, and set with `set_embedder()` (used by the tests)
  - `find_matches(user_id, query, start, end, category)` → `(text_keys_counted, rows)`. Embeddings path: sync vectors (embed missing, `prune` stale), embed the query, cosine similarity with NumPy, keep those ≥ threshold (top-K), then `get_expenses_by_descriptions()`. LIKE path: split the query into words (≥ 3 letters, a short English/Hinglish stop-word list removed, at most 10 words), then `search_descriptions_like()`.
  - any embedding error (model load or encode) is logged and the search falls back to LIKE for that call. A search never makes `POST /chat/message` fail.
- `requirements-embeddings.txt`: `-r requirements.txt` plus pinned `sentence-transformers` and `numpy` (versions confirmed at implementation time). Local install only: `pip install -r requirements-embeddings.txt`. **Flag:** new packages, approved in CLAUDE.md for Step 15 local development only. Render/Railway keep installing `requirements.txt`.
- `docs/search_eval.md`: about 10 hand-run search cases for the real model, in English and Hinglish ("how much on snacks?", "nashte pe kitna gaya?", "chai pe kitna?", "petrol this month", one with no match), with the expected counted descriptions. Used to tune `MATCH_THRESHOLD`.
- `tests/test_15-semantic-search.py`: written by the test-writer subagent from this spec

## New dependencies
`sentence-transformers` and `numpy`, **in `requirements-embeddings.txt` only** (local development, as CLAUDE.md approves for Step 15). `requirements.txt` gets no new packages, and the app, the tests and the deploys must work without them.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only (`?` placeholders). An `IN` list or a set of `LIKE` clauses is built from repeated `?`, and values are never put into the SQL string. LIKE wildcards in user words are escaped.
- Passwords hashed with werkzeug (unchanged; no password code is touched)
- Use CSS variables and never hardcode hex values (no CSS changes are expected)
- All templates extend `base.html` (no template changes are expected)
- `chatbot/` holds no SQL and no write-helper names. Every database read goes through `db.py` helpers that filter `user_id = ?` and `deleted_at IS NULL`.
- The user id comes only from the graph config (`config_context()`), never from the LLM. User A's vectors and descriptions are never compared with or returned for user B.
- `search_expenses` is read-only and belongs only to the RAG agent's `TOOLS`
- Totals come from the matched rows (summed in SQL or Python from the scoped rows), never from the model
- Descriptions in tool results are JSON-quoted and marked as data (`DATA_RULE` still applies)
- Embedding packages are imported lazily, and only on the embeddings path. With them missing, `import app`, `pytest` and the Render start command all work.
- Nothing is sent to Hugging Face or any network at search time beyond the one-time local model download. Tests never download a model and never call Groq.
- An embedding failure falls back to LIKE and is logged without description text
- No JS frameworks; no new pip packages in `requirements.txt`; `abort()` / `abort_json()` for errors (no route changes are expected)

## Definition of done
- [ ] With the fake embedder, user A has "Tea", "Samosa", "Chips" and "Uber to office". `search_expenses("snacks", period="all_time")` counts tea, samosa and chips (not Uber), and its total equals the sum of those three amounts.
- [ ] The same search with a Hinglish query ("nashta" / "chai") finds the same snack rows
- [ ] With the LIKE backend, "snacks" finds nothing and the tool asks for one rewrite. A second call with "tea samosa chips" counts all three. A third call in the same turn returns the search-limit error without searching.
- [ ] When both searches find nothing, the RAG reply says nothing was found and contains no ₹ amount
- [ ] The tool result lists the counted descriptions, and the final reply names them (fake model)
- [ ] Amount check: a fake model reply with a ₹ amount that is not in the tool results is replaced by the tool results. A reply whose amounts all match ("₹1,250" vs "₹1,250.00") is kept.
- [ ] User isolation: user B's "Samosa" is never counted, listed or embedded for user A, and `description_vectors` rows are per user
- [ ] Two expenses with the same description (case/space differences, for example "Tea" and " tea ") share one vector row
- [ ] Editing an expense's description, deleting it (form or Confirm card), and then restoring it keep `description_vectors` correct. The old key is pruned straight after the edit or delete, and the restored key is embedded again at the next search.
- [ ] Soft-deleted expenses are never counted by either backend
- [ ] Period and category filters work with `search_expenses` (for example snacks this month only)
- [ ] `LIKE` input with `%`, `_` or `'` is treated as literal text (no wildcard match, no SQL error)
- [ ] With `SPENDLY_SEARCH_BACKEND=like`, or without `sentence_transformers` installed, the app starts, `/chat` works and the search uses LIKE. An embedder that raises falls back to LIKE, and the chat still answers (no 503).
- [ ] `init_db()` adds `description_vectors` to an existing database without losing data. Deleting a user removes their vectors (cascade).
- [ ] `search_expenses` is in `TOOLS` and not in `EXPENSE_TOOLS`, and `chatbot/search.py` passes the Step 11 source scan (no `SELECT`, `sqlite3` or write-helper names)
- [ ] `requirements.txt` is unchanged, and `requirements-embeddings.txt` lists the pinned embedding packages
- [ ] Manually (local, real model, real Groq): "how much on snacks?" and "nashte pe kitna kharch hua?" for a user with tea, samosa and chips expenses (the current `seed_db()` has none; add them by hand or with `/seed-expense`) name the tea/samosa-type descriptions, and every ₹ amount in the reply matches the tool result. The cases in `docs/search_eval.md` are run and recorded.
- [ ] All existing tests (Steps 1–14) still pass, and `pytest` runs without Groq, LangSmith, network access or the embedding packages

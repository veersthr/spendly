# Spendly chatbot: reference

## Complete plan

The chatbot sits inside the existing Spendly Flask app. A user types a message on a chat page. The Flask route checks that the user is logged in, takes the user id from the session, and applies the input limits. The message then goes to an Orchestrator agent, which decides which agent should handle it.

There are two agents:

- **Expense agent:** adds, edits and deletes expenses. It never saves anything itself. It prepares the change, and Python checks it. The user then sees a card with Confirm and Cancel. Only Confirm saves the change, through the existing database functions, and every change is written to an audit log.
- **RAG agent:** answers questions about the user's own data. It finds matching expenses by meaning (vector search over the user's descriptions), adds the totals with SQL, and the LLM writes the answer from those numbers. It has read-only tools, so it cannot change data.

Chats are saved per user in the database. After logout and login, the user can reopen an old chat and continue it. Account deletion removes those chats.

Limits protect the Groq quota and the app: a 500-character message cap, a daily message limit per user, and a CSRF token on the chat routes.

## Flow

```
User types a message
  -> Flask route: logged in? user id from session? limits OK?
  -> Orchestrator: which agent?
       -> RAG agent: vector search -> SQL totals -> LLM writes answer
       -> Expense agent: prepare change -> check it -> Confirm card
            -> Confirm: save with db.py, write audit log
            -> Cancel: nothing changes
  -> Reply shown, chat saved for this user
```

## Steps in order

### Step 0: Foundation

Prepare the project before any chatbot code is written. Add the tables for chats, pending actions and the audit log. Add a soft-delete column to expenses, so a deleted expense can be restored. Add the index on user and date, so the user's rows are found quickly. Move the form validation out of `app.py` into `validation.py`, so the chatbot and the forms use the same rules. Approve the four Python packages and update `CLAUDE.md`, the Privacy page and the environment variables.

**Finish when:** all existing tests pass on a fresh database.

### Step 1: Read-only chat

Build the chat page and the first agent path. The Orchestrator sends every message to the RAG agent at this stage. The RAG agent can get a period total and a list of expenses, with the list limited to 10 rows and a note such as "Showing 10 of 340". Python turns words like "last month" into real dates. The LLM never sees the user id.

**Finish when:** the chat's totals match the Profile page for the same period, and user A cannot see user B's expenses through chat.

### Step 2: Expense changes with Confirm

Add the Expense agent. Add, edit and delete are first only prepared: the agent describes the change, and Python fills in the old values for fields the user did not mention, then checks the result with the same rules as the form. A failed check is explained to the user. A valid change shows a card. The graph stops at the card until the user presses a button. A pending change expires after about 10 minutes and can be confirmed only once. Each confirmed change goes to the audit log.

**Finish when:** nothing is saved without Confirm, Cancel changes nothing, pressing Confirm twice saves only once, and a deleted expense can be restored.

### Step 3: Orchestrator and saved chats

Put both agents behind the Orchestrator, and check that the right agent is picked for questions, changes and mixed messages. Save each chat as a thread linked to its user. Add a list of the user's threads, and a way to load one. Only the last 12 messages of a thread are sent to the LLM, to keep the cost and the context small.

**Finish when:** after logout and login, an old thread reloads and the next reply uses its earlier messages, and user A cannot load user B's thread.

### Step 4: Safety and limits

Harden the chat before anyone outside the team uses it. Add the 500-character cap, the daily message limit, the CSRF check and a timeout on every model call. Test prompt injection: save an expense whose description says to delete everything, and check that nothing changes without Confirm. Keep the API keys in environment variables. For online use, hide the LangSmith inputs and outputs.

**Finish when:** every security test passes, including user isolation, no save before Confirm, and refused wrong amounts and future dates.

### Step 5: Search by meaning

Improve the RAG agent so that "how much on snacks?" finds tea, samosa and chips, even though none of those words appear in the question. Store one vector for each distinct description per user, and compare them with NumPy. Keep the vectors up to date when an expense is added, edited or deleted. If nothing matches, rewrite the query once and try again, then say nothing was found. The reply names the words it counted. The embedding packages are installed on the developer's computer only; online, the same idea uses SQL `LIKE`.

**Finish when:** "snacks" finds tea and samosa in test data, in English and Hinglish, and every rupee amount in a reply matches the tool results.

### Step 6: Release

Prepare for real users. Summarise older messages in long chats. Write an evaluation set of about 30 questions with known answers, including Hinglish, and run it whenever the prompt or the model changes. Update the Privacy page to say that expense data goes to Groq. Use storage that survives restarts, because the free hosting plan deletes data on restart. Check the real Groq limits, and show a "try again in a minute" message when they are reached.

**Finish when:** the evaluation set meets the agreed score, and the data is still there after a restart.

## Decisions to make

- **Confirm:** every change, not only deletes. (Before Step 2.)
- **Chat storage:** the main database, not a separate file. (Before Step 3.)
- **Keeping chats:** until the user deletes them. (Before Step 3.)
- **Agents:** two agents, re-checked after Step 1. (Before Step 3.)
- **Model:** `openai/gpt-oss-20b`, with `openai/gpt-oss-120b` for harder questions. (Before Step 1.)
- **Hugging Face packages:** approve them only for Step 5. (Before Step 5.)
## Review notes carried forward from read-only chat (spec 11)

- **CSRF before writes (Step 2 / spec 12): done in spec 12.** A session token is rendered in a `csrf-token` meta tag and every chat POST (message, confirm, cancel) must send it as `X-CSRF-Token`.
- **Confirm is the real defence (Step 2 / spec 12): done in spec 12.** The Expense agent's tools only create pending actions; only the confirm route saves, once, before expiry, re-validated and audited in one transaction.
- **Limits (Step 4 / spec 14): done in spec 14.** A 500-character message cap (413), a per-user daily limit (`SPENDLY_CHAT_DAILY_LIMIT`, default 50, stored in `chat_usage`; 429), and `ChatGroq(timeout=20, max_retries=1, max_tokens=1024)` for the agents and the router. `MAX_CONTENT_LENGTH` (16 KB) is already set.
- **Tracing (Step 4 / spec 14): done in spec 14.** Tracing is off by default. With `SPENDLY_ENV=production`, `LANGSMITH_HIDE_INPUTS`, `LANGSMITH_HIDE_OUTPUTS` and `LANGSMITH_HIDE_METADATA` default to `true` (the metadata carries the numeric `user_id`).
- **Prompt injection (Step 4 / spec 14): done in spec 14.** Both agent prompts treat descriptions, tool results and history as data (`DATA_RULE`); a test shows that an injected description cannot change anything without Confirm.
- **Saved chats and the Orchestrator (Step 3 / spec 13): done in spec 13.** Chats are saved per user as threads (`chat_threads` / `chat_messages`); the chat page lists them and can reopen or delete one; the last 12 messages of a thread go to the LLM; the router sees the last 4 turns, so follow-ups and mixed messages reach the Expense agent. Routing cases to run by hand are in `docs/routing_eval.md`. Known limit: a reloaded thread shows a Confirm card's reply text only, not a live card; the user asks again if the change is still wanted.
- **Release (Step 6 / spec 16): done in spec 16, on the free hosting plan.**
  - **Summaries:** long threads keep one summary of the messages older than the last 12. Once 8 such messages are waiting, one extra model call updates it. The summary goes to the agents as data before the history, the router doesn't see it, and it holds no ₹ amounts (and none of its amounts are accepted by the amount check). One call takes at most 16 messages, and amounts and line breaks are stripped. A failed summary is ignored and pauses summaries for 5 minutes, so an outage doesn't cost an extra Groq call on every message. The router recognises the summary by its message id, not its text.
  - **Groq limits:** checked 2026-12-13 on the Groq docs for `openai/gpt-oss-20b`: 30 requests/min, 1,000 requests/day, 8K tokens/min, 200K tokens/day for the whole Groq account. The Groq console has the real values. A rate-limit error now gives 429 `rate_limited` and "try again in a minute".
  - **Evaluation:** `docs/chat_eval.md` has 30 cases (English, Hinglish, changes, search, refusals) and a long-chat case; the pass mark is 27 of 30. The first real run is recorded there.
  - **Privacy page:** it now says what goes to Groq and how long chats are kept.
  - **Storage, not met:** the roadmap asked for storage that survives restarts. The decision was to stay on Render's **free** plan, so the SQLite file (`data/spendly.db`) is still erased on restart, redeploy or spin-down, and the Privacy page says so. Keeping data needs a paid plan with a disk (`SPENDLY_DB_PATH=/var/data/spendly.db`).
- **Search by meaning (Step 5 / spec 15): done in spec 15.** The RAG agent's read-only `search_expenses` finds expenses by description meaning. Locally (with `requirements-embeddings.txt`) it compares one stored vector per distinct description per user (`description_vectors`) with NumPy; online and in tests it uses SQL `LIKE` on the query's words. If nothing matches, the agent may rewrite once (Python allows two searches per message), then says nothing was found. Every ₹ amount in a reply must appear in that turn's tool results or the user's message; otherwise the reply is replaced by the tool results. Known limits: online, a word like "snacks" only matches after the rewrite into item words; `MATCH_THRESHOLD` is tuned by hand with `docs/search_eval.md`; the Expense agent does not search yet.

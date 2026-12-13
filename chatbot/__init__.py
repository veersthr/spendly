"""Spendly chat assistant (questions since Step 11, Confirm-card changes since
Step 12, saved threads with history since Step 13, limits since Step 14,
summaries of long chats and the Groq rate-limit error since Step 16).

Kept light to import: LangGraph and Groq load only when a message is answered.
"""

import logging
import os
import time
from contextlib import contextmanager
from datetime import date

logger = logging.getLogger(__name__)

# The last HISTORY_LIMIT stored messages of a thread go to the model (Step 13).
# Defined here, not in graph.py, so app.py can use it without loading LangGraph.
HISTORY_LIMIT = 12
# Each history message is cut to this many characters before it is sent.
HISTORY_ITEM_MAX = 2000

# Limits (Step 14). A chat message may be at most MESSAGE_MAX characters
# (after stripping), and each user may send daily_limit() messages a day.
MESSAGE_MAX = 500
DEFAULT_DAILY_LIMIT = 50

# Summaries (Step 16). Once SUMMARY_BATCH messages have dropped out of the
# HISTORY_LIMIT window without being summarised, they are folded into the
# thread's summary, which is cut to SUMMARY_MAX characters.
SUMMARY_BATCH = 8
SUMMARY_MAX = 1000
# At most this many older messages go into one summary call; the rest wait
# for the next message, so a backlog never makes one huge request.
SUMMARY_BATCH_MAX = 2 * SUMMARY_BATCH
# After a failed summary call (a Groq outage, a rate limit, an empty reply),
# no summary is tried for this many seconds, in any thread: summaries are
# optional, and retrying on every message would drain the shared Groq quota.
SUMMARY_RETRY_SECONDS = 300
_summary_paused_until = 0.0


class RateLimited(Exception):
    """Groq refused the request because of its rate limits (Step 16).

    Raised instead of the Groq error so app.py never imports groq.
    """


class SummaryPaused(RuntimeError):
    """A recent summary call failed, so summaries are paused for now."""


@contextmanager
def _rate_limit_as_error():
    """Turn a Groq rate-limit error raised inside into RateLimited."""
    from chatbot.graph import is_rate_limit

    try:
        yield
    except Exception as exc:
        if is_rate_limit(exc):
            raise RateLimited() from exc
        raise


def is_available():
    """True when a Groq key is configured. Read on every call, never cached."""
    return bool(os.environ.get("GROQ_API_KEY", "").strip())


def daily_limit():
    """Chat messages a user may send per day, from SPENDLY_CHAT_DAILY_LIMIT.

    Read on every call. Unset or blank gives DEFAULT_DAILY_LIMIT; 0 turns the
    chat off for everyone. A non-integer or negative value also turns it off
    (with a warning), so a typo never opens the chat wider than intended.
    """
    raw = os.environ.get("SPENDLY_CHAT_DAILY_LIMIT", "").strip()
    if not raw:
        return DEFAULT_DAILY_LIMIT
    try:
        value = int(raw)
    except ValueError:
        value = -1
    if value < 0:
        logger.warning("Invalid SPENDLY_CHAT_DAILY_LIMIT; chat is turned off")
        return 0
    return value


def answer(message, user_id, today=None, history=None, thread_id=None, summary=None):
    """{"reply": str, "action_id": int | None} for message, using only
    user_id's expenses. history is the thread's earlier messages
    ({"role", "content"}; the last 12 are sent). summary is the thread's
    summary of older messages, sent as data. thread_id links a prepared
    change to its thread. action_id names a pending change waiting for Confirm.
    Raises RateLimited when Groq's rate limits are reached."""
    from chatbot.graph import run

    with _rate_limit_as_error():
        return run(
            message,
            user_id,
            today or date.today(),
            history=history,
            thread_id=thread_id,
            summary=summary,
        )


def summarise(previous_summary, messages):
    """The thread's new summary: previous_summary (or None) updated with
    messages ({"role", "content"}, oldest first). Raises RateLimited when
    Groq's rate limits are reached, and other errors as they come. After any
    failure, calls raise SummaryPaused for SUMMARY_RETRY_SECONDS."""
    global _summary_paused_until
    from chatbot.graph import summarise as graph_summarise

    if time.monotonic() < _summary_paused_until:
        raise SummaryPaused()
    try:
        with _rate_limit_as_error():
            return graph_summarise(previous_summary, messages)
    except Exception:
        _summary_paused_until = time.monotonic() + SUMMARY_RETRY_SECONDS
        raise

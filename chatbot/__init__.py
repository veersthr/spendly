"""Spendly chat assistant (questions since Step 11, Confirm-card changes since
Step 12, saved threads with history since Step 13, limits since Step 14).

Kept light to import: LangGraph and Groq load only when a message is answered.
"""

import logging
import os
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


def answer(message, user_id, today=None, history=None, thread_id=None):
    """{"reply": str, "action_id": int | None} for message, using only
    user_id's expenses. history is the thread's earlier messages
    ({"role", "content"}; the last 12 are sent). thread_id links a prepared
    change to its thread. action_id names a pending change waiting for Confirm."""
    from chatbot.graph import run

    return run(
        message, user_id, today or date.today(), history=history, thread_id=thread_id
    )

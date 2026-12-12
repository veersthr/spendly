"""Spendly chat assistant (questions since Step 11, Confirm-card changes since
Step 12, saved threads with history since Step 13).

Kept light to import: LangGraph and Groq load only when a message is answered.
"""

import os
from datetime import date

# The last HISTORY_LIMIT stored messages of a thread go to the model (Step 13).
# Defined here, not in graph.py, so app.py can use it without loading LangGraph.
HISTORY_LIMIT = 12
# Each history message is cut to this many characters before it is sent.
HISTORY_ITEM_MAX = 2000


def is_available():
    """True when a Groq key is configured. Read on every call, never cached."""
    return bool(os.environ.get("GROQ_API_KEY", "").strip())


def answer(message, user_id, today=None, history=None, thread_id=None):
    """{"reply": str, "action_id": int | None} for message, using only
    user_id's expenses. history is the thread's earlier messages
    ({"role", "content"}; the last 12 are sent). thread_id links a prepared
    change to its thread. action_id names a pending change waiting for Confirm."""
    from chatbot.graph import run

    return run(
        message, user_id, today or date.today(), history=history, thread_id=thread_id
    )

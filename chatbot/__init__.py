"""Spendly chat assistant (questions since Step 11, Confirm-card changes since Step 12).

Kept light to import: LangGraph and Groq load only when a message is answered.
"""

import os
from datetime import date


def is_available():
    """True when a Groq key is configured. Read on every call, never cached."""
    return bool(os.environ.get("GROQ_API_KEY", "").strip())


def answer(message, user_id, today=None):
    """{"reply": str, "action_id": int | None} for message, using only
    user_id's expenses. action_id names a pending change waiting for Confirm."""
    from chatbot.graph import run

    return run(message, user_id, today or date.today())

"""Spendly chat assistant (read-only at Step 11).

Kept light to import: LangGraph and Groq load only when a message is answered.
"""

import os
from datetime import date


def is_available():
    """True when a Groq key is configured. Read on every call, never cached."""
    return bool(os.environ.get("GROQ_API_KEY", "").strip())


def answer(message, user_id, today=None):
    """The assistant's reply to message, using only user_id's expenses."""
    from chatbot.graph import run

    return run(message, user_id, today or date.today())

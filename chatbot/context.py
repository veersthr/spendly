"""The run context the Flask route puts in the graph config.

The user id and today's date travel only in ``config["configurable"]``, never
in a message, so the LLM can neither see nor set them.
"""

import datetime as dt

from validation import parse_iso


def config_context(config):
    """(user_id, today) from a graph or tool config.

    A missing user id raises PermissionError (not ValueError), so the request
    fails instead of the error being handed back to the model as text.
    """
    configurable = (config or {}).get("configurable") or {}
    user_id = configurable.get("user_id")
    if not user_id:
        raise PermissionError("No user in the chat config.")
    try:
        today = parse_iso(configurable.get("today"))
    except ValueError:
        today = None
    return user_id, today or dt.date.today()


def config_thread_id(config):
    """The chat thread id from a graph or tool config, or None.

    Never raises: a message outside a thread is fine. The user check stays in
    config_context().
    """
    configurable = (config or {}).get("configurable") or {}
    thread_id = configurable.get("thread_id")
    if isinstance(thread_id, int) and not isinstance(thread_id, bool):
        return thread_id
    return None

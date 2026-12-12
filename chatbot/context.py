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

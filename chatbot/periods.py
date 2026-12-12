"""Turn period names like "last month" into real dates.

Pure functions only: no Flask, no database, no LangChain. The Profile page
presets (app.build_presets) and the chat tools share these definitions, so
the chat's totals always cover the same dates as the Profile page.
"""

from datetime import timedelta

from validation import parse_iso

PERIODS = (
    "today",
    "this_week",
    "last_7_days",
    "this_month",
    "last_month",
    "last_3_months",
    "this_year",
    "all_time",
)


def resolve_period(name, today):
    """(start_iso | None, end_iso | None) for a period name, both inclusive.

    this_week runs Monday to today; last_7_days counts today as one of the
    seven days. all_time has no bounds. An unknown name raises ValueError.
    """
    first_this = today.replace(day=1)
    if name == "today":
        start, end = today, today
    elif name == "this_week":
        start, end = today - timedelta(days=today.weekday()), today
    elif name == "last_7_days":
        start, end = today - timedelta(days=6), today
    elif name == "this_month":
        start, end = first_this, today
    elif name == "last_month":
        end = first_this - timedelta(days=1)
        start = end.replace(day=1)
    elif name == "last_3_months":
        first_prev = (first_this - timedelta(days=1)).replace(day=1)
        start, end = (first_prev - timedelta(days=1)).replace(day=1), today
    elif name == "this_year":
        start, end = today.replace(month=1, day=1), today
    elif name == "all_time":
        return None, None
    else:
        raise ValueError(
            f"Unknown period '{name}'. Use one of: {', '.join(PERIODS)}."
        )
    return start.isoformat(), end.isoformat()


def resolve_range(period, start_date, end_date, today):
    """(start_iso | None, end_iso | None) from a period or explicit dates.

    Explicit YYYY-MM-DD dates win over the period; a missing side stays
    open, like the Profile date filter. Raises ValueError on a bad date,
    start after end, or an unknown period.
    """
    if start_date or end_date:
        try:
            start = parse_iso(start_date)
            end = parse_iso(end_date)
        except ValueError:
            raise ValueError("Dates must be real dates in YYYY-MM-DD format.") from None
        if start and end and start > end:
            raise ValueError("The start date must be on or before the end date.")
        return (
            start.isoformat() if start else None,
            end.isoformat() if end else None,
        )
    return resolve_period(period or "this_month", today)


def format_inr(amount):
    """₹6,800.50 — the same format as the Profile page."""
    return f"₹{amount:,.2f}"


def display_date(iso):
    """'2026-12-01' -> '01 Dec 2026', the date format the Profile page uses."""
    return parse_iso(iso).strftime("%d %b %Y")


# The fields of an expense, in display order, shared by the Confirm card
# (app.py) and the Expense agent's change text (tools.py).
EXPENSE_FIELDS = (
    ("amount", "Amount"),
    ("category", "Category"),
    ("date", "Date"),
    ("description", "Description"),
)


def format_field(key, value):
    """One expense field as display text: ₹ amounts, DD Mon YYYY dates."""
    if key == "amount":
        return format_inr(value)
    if key == "date":
        return display_date(value)
    if key == "description":
        return value or "—"
    return str(value)


def describe_range(start, end):
    """Human text for a resolved range, e.g. '01 Dec 2026 to 12 Dec 2026'."""
    if start and end:
        return f"{display_date(start)} to {display_date(end)}"
    if start:
        return f"from {display_date(start)}"
    if end:
        return f"up to {display_date(end)}"
    return "all time"

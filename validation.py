"""Expense validation rules shared by the web forms and the chatbot.

Pure functions only: no Flask, no database access.
"""

import re
from datetime import datetime


def parse_iso(value):
    """Return a date for 'YYYY-MM-DD', None if blank; raise ValueError if invalid."""
    value = (value or "").strip()
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


_parse_iso = parse_iso  # older name, kept so existing imports keep working


def normalize_description(text):
    """The key one description is stored and searched under (Step 15).

    Lower-case, trimmed, runs of whitespace collapsed to one space; None or
    blank gives "". "Tea", " tea " and "TEA" share one key.
    """
    return re.sub(r"\s+", " ", (text or "").strip().lower())


EXPENSE_CATEGORIES = [
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
]
MAX_AMOUNT = 10_000_000
MAX_DESCRIPTION = 200
AMOUNT_ERROR = "Please enter an amount greater than ₹0."
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter a valid date (not in the future)."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."


# Plain ASCII digits with at most 2 decimals ("499", "499.9", "499.99", ".5").
# Rejects what float() would otherwise accept: signs, exponents ("1e3"),
# "nan"/"inf", underscores ("1_0") and non-ASCII digits.
_AMOUNT_PATTERN = re.compile(r"(?:[0-9]+(?:\.[0-9]{0,2})?|\.[0-9]{1,2})")


def _parse_amount(raw):
    """Return a positive float with at most 2 decimals, or None if invalid."""
    text = (raw or "").strip()
    if not _AMOUNT_PATTERN.fullmatch(text):
        return None
    amount = float(text)
    if amount <= 0 or amount > MAX_AMOUNT:
        return None
    return amount


def validate_expense_form(form, today):
    """(values, error) for the add-expense form.

    On error, values holds the stripped submitted strings for re-filling the
    form. On success, values is {"amount": float, "category", "date": ISO,
    "description": str | None} and error is None.
    """
    raw = {
        key: (form.get(key) or "").strip()
        for key in ("amount", "category", "date", "description")
    }

    amount = _parse_amount(raw["amount"])
    if amount is None:
        return raw, AMOUNT_ERROR
    if raw["category"] not in EXPENSE_CATEGORIES:
        return raw, CATEGORY_ERROR
    try:
        spent_on = parse_iso(raw["date"])
    except ValueError:
        spent_on = None
    if spent_on is None or spent_on > today:
        return raw, DATE_ERROR
    if len(raw["description"]) > MAX_DESCRIPTION:
        return raw, DESCRIPTION_ERROR

    return {
        "amount": amount,
        "category": raw["category"],
        "date": spent_on.isoformat(),
        "description": raw["description"] or None,
    }, None

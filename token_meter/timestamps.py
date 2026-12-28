"""Normalize CLI timestamps independently of the host timezone."""
from datetime import UTC, datetime


def epoch(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()

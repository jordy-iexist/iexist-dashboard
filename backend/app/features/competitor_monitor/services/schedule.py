"""Welke klanten de automatische ronde controleert (pure functies)."""
from __future__ import annotations

from datetime import date

MONDAY = 0  # Python: maandag = 0


def python_weekday(cron_weekday: int) -> int:
    """Dag van de week van celery `crontab` (0 = zondag, 1 = maandag) → Python (maandag = 0)."""
    return (int(cron_weekday) - 1) % 7


def is_due(frequency: str | None, today: date, *, weekday: int = MONDAY) -> bool:
    """weekly: elke maandag; monthly: alleen de eerste maandag van de maand; off (of onbekend):
    nooit. `weekday` (Python-telling) is de rondedag als die via de config verschoven is."""
    if today.weekday() != weekday:
        return False
    if frequency == "weekly":
        return True
    if frequency == "monthly":
        return today.day <= 7
    return False


__all__ = ["is_due", "python_weekday"]

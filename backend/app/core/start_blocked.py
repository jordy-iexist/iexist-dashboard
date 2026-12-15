"""Gedeelde fout voor het starten van een scan of run.

De startfuncties van de features (fase 1–4, Zoekwoorden › Concurrenten, Content gap,
Concurrentieanalyse, Maandrapport) gooien `StartBlocked` in plaats van een `HTTPException`,
zodat zowel de router als de planner (`features/scan_schedules`) ze kan aanroepen.

- `busy=True`: er loopt al een run (de router geeft 409; de planner probeert het later opnieuw).
- anders: starten kan nu niet (400, of 503 als de wachtrij of een koppeling ontbreekt).
"""
from __future__ import annotations

from fastapi import HTTPException


class StartBlocked(Exception):
    """Starten kan niet; `message` is de Nederlandse melding voor de gebruiker."""

    def __init__(self, code: str, message: str, busy: bool = False, *, status_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.busy = busy
        self.status_code = status_code or (409 if busy else 400)


def http_error(exc: StartBlocked) -> HTTPException:
    """De `HTTPException` die de router voor deze blokkade geeft (zelfde code en tekst)."""
    return HTTPException(status_code=exc.status_code, detail=exc.message)


__all__ = ["StartBlocked", "http_error"]

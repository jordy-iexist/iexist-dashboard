"""Client voor de openbare statusfeed van Google Search (sync httpx), alleen-lezen.

Eén ingang: `fetch_incidents()` haalt `incidents.json` op van status.search.google.com. De feed
is openbaar (geen login, geen sleutel) en bevat alle meldingen van het Search Status Dashboard,
nieuwste eerst: ranking-updates ("Ranking") maar ook storingen ("Serving", "Crawling", ...).
Het filteren en uitleggen gebeurt in `features/google_updates/services/feed.py`.

Fouten worden vertaald naar `GoogleSearchStatusError` met een `code` (`timeout`,
`connection_error`, `http_error`, `invalid_response`) en een Nederlandse zin die op het scherm
mag staan.
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from app.core.config import settings

FEED_URL = "https://status.search.google.com/incidents.json"
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 10.0
# Neutrale User-Agent: geen gegevens van het bureau of van klanten in het verzoek.
USER_AGENT = "Mozilla/5.0 (compatible; StatusFeedReader/1.0)"


class GoogleSearchStatusError(Exception):
    def __init__(self, message: str, code: str = "http_error"):
        super().__init__(message)
        self.message = message
        self.code = code


def _retry_wait(response: httpx.Response | None, attempt: int) -> float:
    header = response.headers.get("Retry-After") if response is not None else None
    try:
        wait = float(header) if header else float(2 ** attempt)
    except ValueError:
        wait = float(2 ** attempt)
    return max(0.0, min(wait, MAX_RETRY_WAIT_SECONDS))


def fetch_incidents(*, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """Alle meldingen uit de statusfeed, zoals Google ze levert (nieuwste eerst).

    Herhaalt bij 429 en 5xx (hooguit `MAX_ATTEMPTS` pogingen). Elementen die geen object zijn
    vallen weg. `client` is alleen bedoeld voor tests (httpx.MockTransport).
    """
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    owns_client = client is None
    http = client or httpx.Client(timeout=settings.google_updates_timeout_seconds, follow_redirects=True)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            last_attempt = attempt == MAX_ATTEMPTS
            try:
                response = http.get(FEED_URL, headers=headers)
            except httpx.TimeoutException as exc:
                raise GoogleSearchStatusError(
                    "De statuspagina van Google reageerde niet op tijd. Probeer het later opnieuw.",
                    code="timeout",
                ) from exc
            except httpx.HTTPError as exc:
                raise GoogleSearchStatusError(
                    "Kon geen verbinding maken met de statuspagina van Google.", code="connection_error"
                ) from exc

            if response.status_code == 429 or response.status_code >= 500:
                if last_attempt:
                    raise GoogleSearchStatusError(
                        f"De statuspagina van Google is tijdelijk niet beschikbaar (HTTP {response.status_code}).",
                        code="http_error",
                    )
                time.sleep(_retry_wait(response, attempt))
                continue
            if response.status_code >= 400:
                raise GoogleSearchStatusError(
                    f"De statuspagina van Google gaf een foutmelding (HTTP {response.status_code}).",
                    code="http_error",
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise GoogleSearchStatusError(
                    "De statuspagina van Google gaf een onleesbaar antwoord.", code="invalid_response"
                ) from exc
            if not isinstance(payload, list):
                raise GoogleSearchStatusError(
                    "De statuspagina van Google gaf een onverwacht antwoord.", code="invalid_response"
                )
            return [item for item in payload if isinstance(item, dict)]
        raise GoogleSearchStatusError("Ophalen van de statuspagina van Google is mislukt.", code="http_error")
    finally:
        if owns_client:
            http.close()

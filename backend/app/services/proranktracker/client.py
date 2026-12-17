"""ProRankTracker API v3-client (sync httpx).

Gebruikt voor AI Tracking (AI-zichtbaarheid per prompt), voor de gewone zoekwoordposities per
site (`rank_overview`, `url_history`) en voor het toevoegen van zoekwoorden (scherm Posities).

Lezen gaat met GET (`_request`, kost geen quota, met retries bij 429/5xx). Schrijven gebeurt
alleen via de expliciet benoemde functies `add_terms` en `add_url` (`_post`): die verbruiken
termen uit het PRT-pakket en worden alleen aangeroepen na akkoord van de gebruiker
(`approve_prt_terms` in features/rank_tracking). POST-verzoeken worden nooit automatisch
herhaald: dubbel toevoegen kost dubbel. Verwijderen (trash/delete) zit bewust niet in deze client.
Elk antwoord heeft een envelop `{"result", "data", "error_message"}`; een fout kan ook met HTTP
200 komen, dus `result` wordt altijd gecontroleerd. Fouten worden vertaald naar
`ProRankTrackerServiceError` met een `code`.
"""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import settings

API_URL = "https://api.proranktracker.com/v3"
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 15.0
# Met een kleine `per_page` kapt ProRankTracker de promptlijsten af.
REPORT_PER_PAGE = 10000
PROMPT_RECORDS_PER_PAGE = 100

FATAL_CODES = {"not_configured", "unauthorized", "forbidden"}


class ProRankTrackerServiceError(Exception):
    def __init__(self, message: str, code: str = "prt_error", details: Any = None):
        super().__init__(message)
        self.code = code
        # Bij een POST met `result = "error"`: de `error_details` uit het antwoord (vorm onbekend).
        self.details = details


def is_configured() -> bool:
    return bool(settings.proranktracker_api_token.strip())


def _retry_wait(response: httpx.Response | None, attempt: int) -> float:
    header = response.headers.get("Retry-After") if response is not None else None
    try:
        wait = float(header) if header else float(2 ** attempt)
    except ValueError:
        wait = float(2 ** attempt)
    return max(0.0, min(wait, MAX_RETRY_WAIT_SECONDS))


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(payload, dict) and payload.get("error_message"):
        return str(payload["error_message"])[:300]
    return f"HTTP {response.status_code}"


def _request(path: str, *, params: dict[str, Any] | None = None, client: httpx.Client | None = None) -> Any:
    """Voer één GET-request uit en geef `data` uit de envelop terug.

    `client` is alleen bedoeld voor tests (httpx.MockTransport).
    """
    token = settings.proranktracker_api_token.strip()
    if not token:
        raise ProRankTrackerServiceError(
            "ProRankTracker is niet gekoppeld: PRORANKTRACKER_API_X_TOKEN ontbreekt in de backend-configuratie.",
            code="not_configured",
        )
    headers = {"X-TOKEN": token, "Accept": "application/json"}
    owns_client = client is None
    http = client or httpx.Client(timeout=settings.proranktracker_request_timeout_seconds)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            last_attempt = attempt == MAX_ATTEMPTS
            try:
                response = http.get(f"{API_URL}/{path}", headers=headers, params=params)
            except httpx.TimeoutException as exc:
                raise ProRankTrackerServiceError("Timeout bij verbinden met ProRankTracker.", code="timeout") from exc
            except httpx.HTTPError as exc:
                raise ProRankTrackerServiceError(
                    "Kon geen verbinding maken met ProRankTracker.", code="connection_error"
                ) from exc

            if response.status_code == 401:
                raise ProRankTrackerServiceError(
                    "ProRankTracker weigert het API-token (ongeldig of verlopen).", code="unauthorized"
                )
            if response.status_code == 403:
                raise ProRankTrackerServiceError(
                    f"ProRankTracker staat deze aanvraag niet toe: {_error_message(response)}", code="forbidden"
                )
            if response.status_code == 429 or response.status_code >= 500:
                if last_attempt:
                    code = "rate_limited" if response.status_code == 429 else "prt_error"
                    raise ProRankTrackerServiceError(
                        f"ProRankTracker is tijdelijk niet beschikbaar (HTTP {response.status_code}).", code=code
                    )
                time.sleep(_retry_wait(response, attempt))
                continue
            if response.status_code >= 400:
                raise ProRankTrackerServiceError(
                    f"ProRankTracker-fout: {_error_message(response)}", code="prt_error"
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProRankTrackerServiceError("Onleesbaar antwoord van ProRankTracker.", code="prt_error") from exc
            if not isinstance(payload, dict):
                raise ProRankTrackerServiceError("Onleesbaar antwoord van ProRankTracker.", code="prt_error")
            # Een fout kan ook met HTTP 200 komen; "partial_success" levert wel bruikbare data.
            if payload.get("result") == "error":
                message = str(payload.get("error_message") or "onbekende fout")[:300]
                raise ProRankTrackerServiceError(f"ProRankTracker-fout: {message}", code="prt_error")
            return payload.get("data")
        raise ProRankTrackerServiceError("ProRankTracker-request mislukt.", code="prt_error")
    finally:
        if owns_client:
            http.close()


def _dict(data: Any) -> dict[str, Any]:
    return data if isinstance(data, dict) else {}


def visibility_report(url_id: int | None = None, *, client: httpx.Client | None = None) -> dict[str, Any]:
    """AI-zichtbaarheidsrapport: zonder `url_id` alle getrackte URL's, met `url_id`
    de `summary_cards` en alle prompts van die ene URL."""
    params: dict[str, Any] = {"per_page": REPORT_PER_PAGE}
    if url_id is not None:
        params["url_id"] = url_id
    return _dict(_request("reports/ai/ai-visibility", params=params, client=client))


def prompt_records(url_id: int, prompt: str, *, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """De records (per engine, mentions en links) van één prompt, inclusief antwoordtekst."""
    params = {
        "url_ids[]": url_id,
        "term_match_type": "exact",
        "bulk_terms": prompt,
        "per_page": PROMPT_RECORDS_PER_PAGE,
    }
    data = _dict(_request("ai/urls", params=params, client=client))
    return [row for row in (data.get("url_terms") or []) if isinstance(row, dict)]


def rank_overview(host: str, *, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """Alle gevolgde zoekwoorden (met posities) van één site.

    `host` zonder schema; `bulk_urls` filtert in ProRankTracker op de site.
    Geeft de rijen uit `url_terms` terug, ook de AI-termen: filteren doet de aanroeper.
    """
    params = {"bulk_urls": host, "per_page": REPORT_PER_PAGE}
    data = _dict(_request("reports/overview", params=params, client=client))
    return [row for row in (data.get("url_terms") or []) if isinstance(row, dict)]


def quota(*, client: httpx.Client | None = None) -> dict[str, Any]:
    """Pakket, actieve en resterende termen."""
    return _dict(_request("user/quota", client=client))


# --- hulpgegevens (GET) ------------------------------------------------------------------------


def engines(*, client: httpx.Client | None = None) -> dict[str, str]:
    """De zoekmachines die bij toevoegen gekozen kunnen worden: naam → `se_id` (als tekst).

    Let op (vastgesteld 2026-12-17): de lijst bevat o.a. "Google.com", "YouTube" en de "G Local
    Finder"-varianten, maar niet elke zoekmachine die bestaande termen gebruiken (zoals "Google.nl",
    se_id 18).
    """
    data = _request("util/engines", client=client)
    return {str(name): str(se_id) for name, se_id in _dict(data).items()}


def util_urls(*, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """Alle URL's in het account: `[{id, url, note, exact_domain, business_name}]`."""
    data = _request("util/urls", client=client)
    return [row for row in (data if isinstance(data, list) else []) if isinstance(row, dict)]


def uules(*, client: httpx.Client | None = None) -> dict[str, str]:
    """De zoeklocaties: UULE-id → naam (bijv. "2528" → "Netherlands")."""
    return {str(code): str(name) for code, name in _dict(_request("util/uules", client=client)).items()}


def url_detail(url_id: int, *, client: httpx.Client | None = None) -> dict[str, Any]:
    """Eén URL met al zijn termen: `{id, url, note, toprank, created_at_date, terms[]}`."""
    return _dict(_request(f"urls/{url_id}", client=client))


def all_terms(*, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """Alle gevolgde termen van het hele account (`reports/overview` zonder filter)."""
    data = _dict(_request("reports/overview", params={"per_page": REPORT_PER_PAGE}, client=client))
    return [row for row in (data.get("url_terms") or []) if isinstance(row, dict)]


def url_history(url_id: int, date_from: str, date_to: str, *, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """De positiegeschiedenis van alle termen van één URL tussen twee datums (YYYY-MM-DD).

    `GET urls/history/{url_id}?from=&to=`: per term de velden van `urls/{id}` plus
    `rankhistory[{checked, rank, rank_status, title, matched_url, is_featured_snippet?}]`, één item
    per dag. Vastgesteld 2026-12-17: zonder datums 30 dagen; een jaar of meer in één keer werkt
    (geen paginering); "niet in de top 100" is `rank = 501` met `rank_status = "not_ranked"`.
    Geeft de termen terug.
    """
    params = {"from": date_from, "to": date_to}
    data = _dict(_request(f"urls/history/{url_id}", params=params, client=client))
    return [row for row in (data.get("terms") or []) if isinstance(row, dict)]


# --- schrijven (POST, kost termen; alleen na akkoord) ----------------------------------------------


def _post(path: str, form: list[tuple[str, str]], *, client: httpx.Client | None = None) -> dict[str, Any]:
    """Eén POST (form-encoded) zonder retries; geeft de hele envelop terug.

    `result = "error"` (ook bij HTTP 200) wordt een `ProRankTrackerServiceError`; bij
    `partial_success` komt de envelop terug zodat de aanroeper `error_details` kan lezen. Een
    timeout of verbroken verbinding krijgt code `unknown_outcome`: dan is niet zeker of PRT het
    verzoek verwerkt heeft, dus niet blind opnieuw proberen.
    """
    token = settings.proranktracker_api_token.strip()
    if not token:
        raise ProRankTrackerServiceError(
            "ProRankTracker is niet gekoppeld: PRORANKTRACKER_API_X_TOKEN ontbreekt in de backend-configuratie.",
            code="not_configured",
        )
    headers = {
        "X-TOKEN": token,
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    # Zelf coderen: herhaalde sleutels (`terms[]=a&terms[]=b`) in vaste volgorde, zoals `curl -d`.
    body = urlencode(form)
    owns_client = client is None
    http = client or httpx.Client(timeout=settings.proranktracker_request_timeout_seconds)
    try:
        try:
            response = http.post(f"{API_URL}/{path}", headers=headers, content=body)
        except httpx.ConnectError as exc:
            # De verbinding kwam niet tot stand: er is niets verstuurd.
            raise ProRankTrackerServiceError(
                "Kon geen verbinding maken met ProRankTracker.", code="connection_error"
            ) from exc
        except httpx.HTTPError as exc:
            raise ProRankTrackerServiceError(
                "Geen antwoord van ProRankTracker: onbekend of het verzoek verwerkt is.", code="unknown_outcome"
            ) from exc
        if response.status_code == 401:
            raise ProRankTrackerServiceError(
                "ProRankTracker weigert het API-token (ongeldig of verlopen).", code="unauthorized"
            )
        if response.status_code == 403:
            raise ProRankTrackerServiceError(
                f"ProRankTracker staat deze aanvraag niet toe: {_error_message(response)}", code="forbidden"
            )
        if response.status_code == 429:
            raise ProRankTrackerServiceError(
                "ProRankTracker is tijdelijk niet beschikbaar (te veel verzoeken).", code="rate_limited"
            )
        if response.status_code >= 500:
            raise ProRankTrackerServiceError(
                f"ProRankTracker gaf een serverfout (HTTP {response.status_code}): onbekend of het verzoek "
                "verwerkt is.",
                code="unknown_outcome",
            )
        if response.status_code >= 400:
            raise ProRankTrackerServiceError(f"ProRankTracker-fout: {_error_message(response)}", code="prt_error")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProRankTrackerServiceError(
                "Onleesbaar antwoord van ProRankTracker: onbekend of het verzoek verwerkt is.", code="unknown_outcome"
            ) from exc
        if not isinstance(payload, dict):
            raise ProRankTrackerServiceError(
                "Onleesbaar antwoord van ProRankTracker: onbekend of het verzoek verwerkt is.", code="unknown_outcome"
            )
        if payload.get("result") == "error":
            message = str(payload.get("error_message") or "onbekende fout")[:300]
            raise ProRankTrackerServiceError(
                f"ProRankTracker-fout: {message}", code="prt_error", details=payload.get("error_details")
            )
        return _normalize_term_errors(payload)
    finally:
        if owns_client:
            http.close()


def _normalize_term_errors(payload: dict[str, Any]) -> dict[str, Any]:
    """PRT meldt fouten bij termen toevoegen ook mét `result = "success"`, in `data.errors`
    (vastgesteld 2026-12-17: `{"errors": ["Only google.com is supported. …"], "created_url_term_ids": []}`).

    Niets aangemaakt, bestaand of heractiveerd + fouten → `ProRankTrackerServiceError` (code
    `prt_error`); wel iets gelukt → behandeld als `partial_success` met de fouten in `error_details`.
    """
    data = payload.get("data")
    if not isinstance(data, dict):
        return payload
    errors = [str(item) for item in data.get("errors") or [] if str(item).strip()]
    if not errors:
        return payload
    done = any(data.get(name) for name in ("created_url_term_ids", "existing_url_term_ids", "reactivated_url_term_ids"))
    if not done:
        raise ProRankTrackerServiceError(
            f"ProRankTracker-fout: {'; '.join(errors)[:300]}", code="prt_error", details=errors
        )
    return {**payload, "result": "partial_success", "error_details": errors}




def _term_form(
    terms: list[str],
    engine_ids: list[int | str],
    *,
    mobile_device: list[str] | None = None,
    lang: list[str] | None = None,
    location: list[int | str] | None = None,
) -> list[tuple[str, str]]:
    """De formuliervelden voor nieuwe termen.

    Elke term gaat als aparte `terms[]`-waarde. Het voorbeeld in de PRT-docs gebruikt één
    `terms[]` met komma-gescheiden termen; dat is dubbelzinnig (een komma kan in een zoekwoord
    staan). Bij de eerste echte proef bevestigen dat aparte waarden elk als eigen term binnenkomen.
    `engine_ids[]`, `mobile_device[]`, `lang[]` en `location[]` (UULE-id's) horen per zoekmachine bij
    elkaar (zelfde volgorde).
    """
    form = [("terms[]", str(term)) for term in terms]
    form += [("engine_ids[]", str(se_id)) for se_id in engine_ids]
    form += [("mobile_device[]", str(value)) for value in mobile_device or []]
    form += [("lang[]", str(value)) for value in lang or []]
    form += [("location[]", str(value)) for value in location or []]
    return form


def add_terms(
    url_id: int,
    terms: list[str],
    engine_ids: list[int | str],
    mobile_device: list[str] | None = None,
    lang: list[str] | None = None,
    location: list[int | str] | None = None,
    *,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Termen toevoegen aan een bestaande URL: `POST v3/urls/{url_id}`. KOST TERMEN.

    Alleen aanroepen na akkoord van de gebruiker. Geeft de envelop (`result` is "success" of
    "partial_success" met `error_details`); `result = "error"` wordt een fout.
    """
    if not terms or not engine_ids:
        raise ValueError("add_terms heeft termen en minstens één engine_id nodig")
    form = _term_form(terms, engine_ids, mobile_device=mobile_device, lang=lang, location=location)
    return _post(f"urls/{int(url_id)}", form, client=client)


def add_url(
    url: str,
    terms: list[str],
    engine_ids: list[int | str],
    mobile_device: list[str] | None = None,
    lang: list[str] | None = None,
    location: list[int | str] | None = None,
    *,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Een nieuwe URL met termen toevoegen: `POST v3/urls`. KOST TERMEN.

    Alleen aanroepen na akkoord van de gebruiker. Antwoord zoals bij `add_terms`.
    """
    if not str(url or "").strip() or not terms or not engine_ids:
        raise ValueError("add_url heeft een URL, termen en minstens één engine_id nodig")
    form = [("url", str(url).strip())]
    form += _term_form(terms, engine_ids, mobile_device=mobile_device, lang=lang, location=location)
    return _post("urls", form, client=client)

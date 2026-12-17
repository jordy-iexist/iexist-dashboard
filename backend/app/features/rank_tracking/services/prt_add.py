"""Zoekwoorden in ProRankTracker zetten (POST, kost termen) — alleen na akkoord.

Wordt aangeroepen door `tracked.add_keywords` en `tracked.retry_prt`, nadat daar het akkoord
(`approve_prt_terms`) en het pakket (`user/quota`) gecontroleerd zijn. Hier gebeurt:

1. **Doel bepalen** (`resolve_target`, alleen GET's). De PRT-URL van de klant komt uit de
   organische rijen die we al lezen (`url_id`, de URL met de meeste termen); zonder organische
   rijen uit `util/urls` (zelfde host, zonder `www.`). Staat de site niet in PRT, dan `add_url`
   met de URL van de klant.
   **Zoekmachine: altijd Google.com** (`se_id` uit `util/engines`, anders 1). De API weigert
   andere zoekmachines (vastgesteld 2026-12-17: "Only google.com is supported" bij se_id 18,
   Google.nl), ook al gebruiken de bestaande, in de app gezette termen Google.nl. Met de UULE van
   het land en de taal ("Google.com, Netherlands, NL") meet PRT de Nederlandse resultaten.
   UULE en taal worden overgenomen van de bestaande termen bij dezelfde locatie (eerst die van
   de URL, anders die van het hele account), anders UULE uit `util/uules` op landnaam en de taal
   van de locatie ("nl").
2. **Al in PRT?** Een zoekwoord dat al als term bij de URL staat (zelfde sleutel, locatie en
   apparaat) wordt niet nog eens gepost: het wordt meteen active met die `url_term_id`.
3. **Eén POST** met alle overige zoekwoorden (`add_terms` of `add_url`), nooit automatisch
   herhaald. Apparaat "mobile" → `mobile_device[]=iphone`; desktop stuurt geen `mobile_device`
   (zoals de bestaande termen). De rijen van PRT hebben geen apparaatveld, dus "bestaande
   mobiele termen volgen" kan niet: iphone is de vaste keuze.
4. **Nalezen** (`GET urls/{url_id}`): een nieuwe term (een `url_term_id` die er vóór de POST
   nog niet was) met dezelfde sleutel en locatie maakt het zoekwoord active met die id. Niet gevonden:
   - fout van PRT (`result = "error"`, HTTP 4xx, genoemd in `error_details` bij
     `partial_success`) → failed met de melding (Opnieuw proberen kan, met akkoord);
   - geen antwoord of serverfout (onbekend of PRT het verwerkte) → pending met uitleg; wordt
     active zodra de term in PRT opduikt, zonder dat er opnieuw gepost wordt;
   - gelukt maar (nog) niet terug te lezen → pending met de melding "aangenomen" (zo blijft het
     te onderscheiden van een nooit verstuurd zoekwoord en wordt het niet opnieuw gepost).

Schrijft niets naar de database behalve de velden van de meegegeven rijen; flusht niet.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

import httpx

from app.db.models import CustomerTrackedKeyword, CustomerWebsite
from app.features.customers.rankings import host_of, is_organic, keyword_key
from app.services.proranktracker import client as prt
from app.services.proranktracker.client import ProRankTrackerServiceError

logger = logging.getLogger(__name__)

# Ruimer dan de leesgrens: een POST met veel termen mag even duren.
POST_TIMEOUT_SECONDS = 60.0
READ_TIMEOUT_SECONDS = 30.0
MOBILE_DEVICE = "iphone"
# Fouten waarbij niet zeker is of PRT het verzoek verwerkt heeft.
UNKNOWN_CODES = {"unknown_outcome"}

MESSAGES = {
    "unknown": ("Geen duidelijk antwoord van ProRankTracker; het zoekwoord wordt actief zodra het daar "
                "opduikt. Controleer in ProRankTracker voordat je het opnieuw toevoegt."),
    "partial": "ProRankTracker heeft dit zoekwoord niet toegevoegd.",
    # Ook een teken dat het verstuurd is: zonder melding telt "in afwachting" als nooit verstuurd
    # (`tracked.never_sent_to_prt`) en zou Opnieuw het nog eens posten.
    "sent": "Door ProRankTracker aangenomen; wordt actief zodra het daar te zien is.",
    "no_url": "De URL van deze klant ontbreekt; vul eerst de website van de klant in.",
}


class PrtAddError(Exception):
    """Doel niet te bepalen (er is niets gepost); Nederlandse melding."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Target:
    """Waar en hoe de nieuwe termen in PRT komen."""

    url_id: int | None  # None = de site staat nog niet in PRT (add_url)
    url: str
    engine_id: str
    lang: str | None
    uule: str | None
    # Termen die de URL vóór de POST al had (organisch, de ruwe PRT-rijen).
    terms: list[dict[str, Any]] = field(default_factory=list)

    def form_options(self, device: str) -> dict[str, list[str]]:
        options: dict[str, list[str]] = {}
        if device == "mobile":
            options["mobile_device"] = [MOBILE_DEVICE]
        if self.lang:
            options["lang"] = [self.lang]
        if self.uule:
            options["location"] = [self.uule]
        return options


@dataclass
class Outcome:
    status: str  # active | pending | failed
    prt_url_term_id: int | None = None
    error: str | None = None


# --- hulpfuncties -----------------------------------------------------------------------------


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _text(value: Any) -> str | None:
    text = " ".join(str(value or "").split())
    return text or None


def _location_matches(raw: dict[str, Any], location_name: str) -> bool:
    from app.features.rank_tracking.services.tracked import location_label

    return location_label(raw.get("location"), raw.get("engine")) == location_name


def _device(raw: dict[str, Any]) -> str:
    from app.features.rank_tracking.services.tracked import prt_device

    return prt_device(raw.get("engine"))


API_ENGINE = "Google.com"
API_ENGINE_FALLBACK_ID = "1"  # se_id van Google.com volgens de PRT-docs


def _location_combo(rows: Iterable[dict[str, Any]]) -> tuple[str | None, str | None] | None:
    """Meest voorkomende (uule_id, lang_raw) van rijen met een UULE of taal."""
    counts = Counter(
        (_text(raw.get("uule_id")), _text(raw.get("lang_raw")))
        for raw in rows if _text(raw.get("uule_id")) or _text(raw.get("lang_raw"))
    )
    return counts.most_common(1)[0][0] if counts else None


def _customer_url(customer: CustomerWebsite) -> str:
    text = str(customer.base_url or "").strip()
    if not text:
        return ""
    return text if "://" in text else f"https://{text}"


# --- doel bepalen (alleen GET) -----------------------------------------------------------------


def _api_engine_id(client: httpx.Client) -> str:
    """`se_id` van Google.com, de enige zoekmachine die de API accepteert."""
    wanted = API_ENGINE.casefold()
    found = next((value for name, value in prt.engines(client=client).items()
                  if str(name).strip().casefold() == wanted), None)
    return str(found) if found not in (None, "") else API_ENGINE_FALLBACK_ID


def _location_options(
    location, terms: list[dict[str, Any]], client: httpx.Client
) -> tuple[str | None, str | None]:
    """(uule, lang) voor de locatie: van `terms`, anders van het hele account, anders `util/uules`."""
    combo = _location_combo(raw for raw in terms if _location_matches(raw, location.name))
    if combo is None:
        account = [raw for raw in prt.all_terms(client=client)
                   if is_organic(raw) and _location_matches(raw, location.name)]
        combo = _location_combo(account)
    uule = combo[0] if combo else None
    lang = (combo[1] if combo else None) or location.language
    if uule is None:
        uule = next((code for code, name in prt.uules(client=client).items()
                     if str(name).strip().casefold() == location.prt_name.casefold()), None)
    return uule, lang


def _find_url_id(customer: CustomerWebsite, client: httpx.Client) -> int | None:
    host = host_of(customer.base_url)
    if not host:
        return None
    for row in prt.util_urls(client=client):
        if host_of(row.get("url")) == host and _int(row.get("id")) is not None:
            return _int(row.get("id"))
    return None


def _url_terms(url_id: int, client: httpx.Client) -> list[dict[str, Any]]:
    return [raw for raw in prt.url_detail(url_id, client=client).get("terms") or [] if isinstance(raw, dict)]


def resolve_target(
    customer: CustomerWebsite, organic: list[dict[str, Any]], location, *, client: httpx.Client | None = None
) -> Target:
    """Bepaal URL, zoekmachine, UULE en taal (alleen GET's). Gooit `PrtAddError` of
    `ProRankTrackerServiceError`; er is dan niets gepost."""
    url = _customer_url(customer)
    if not url:
        raise PrtAddError(MESSAGES["no_url"])
    owns = client is None
    http = client or httpx.Client(timeout=READ_TIMEOUT_SECONDS)
    try:
        counts = Counter(_int(raw.get("url_id")) for raw in organic if _int(raw.get("url_id")) is not None)
        url_id = counts.most_common(1)[0][0] if counts else _find_url_id(customer, http)
        se_id = _api_engine_id(http)
        terms = [raw for raw in _url_terms(url_id, http) if is_organic(raw)] if url_id is not None else []
        uule, lang = _location_options(location, terms, http)
        if url_id is None:
            return Target(url_id=None, url=url, engine_id=se_id, lang=lang, uule=uule)
        return Target(url_id=url_id, url=url, engine_id=se_id, lang=lang, uule=uule, terms=terms)
    finally:
        if owns:
            http.close()


# --- uitslag lezen -----------------------------------------------------------------------------


def _strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [f"{key}: {item}" for key, item in value.items() for item in (_strings(item) or [""])]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return [str(value)]


def errors_by_term(details: Any, keywords: list[str]) -> dict[str, str]:
    """Koppel `error_details` (vorm onbekend: tekst, lijst of object) aan zoekwoorden.

    Een melding hoort bij een zoekwoord als het zoekwoord er als los woord (of woordgroep) in
    voorkomt, hoofdletterongevoelig; het langste zoekwoord wint bij overlap. Antwoord: keyword_key → melding (max. 300 tekens).
    """
    found: dict[str, str] = {}
    keys = sorted({keyword_key(k) for k in keywords if keyword_key(k)}, key=len, reverse=True)
    for message in _strings(details):
        text = " ".join(message.split()).casefold()
        for key in keys:
            if re.search(rf"(?<!\w){re.escape(key)}(?!\w)", text):
                found.setdefault(key, " ".join(message.split())[:300])
                break
    return found


def _existing(target: Target, key: str, location_name: str, device: str) -> int | None:
    for raw in target.terms:
        if (keyword_key(raw.get("name")) == key and _location_matches(raw, location_name)
                and _device(raw) == device and _int(raw.get("url_term_id")) is not None):
            return _int(raw.get("url_term_id"))
    return None


def _new_url_id(envelope: dict[str, Any] | None, customer: CustomerWebsite, client: httpx.Client) -> int | None:
    data = (envelope or {}).get("data")
    if isinstance(data, dict):
        for name in ("id", "url_id"):
            if _int(data.get(name)) is not None:
                return _int(data.get(name))
    return _find_url_id(customer, client)


# --- toevoegen ---------------------------------------------------------------------------------


def push(
    customer: CustomerWebsite,
    rows: list[CustomerTrackedKeyword],
    target: Target,
    *,
    location_name: str,
    device: str,
    now: datetime,
    client: httpx.Client | None = None,
) -> dict[str, Outcome]:
    """Zet de zoekwoorden van `rows` in PRT (één POST) en werk de rijen bij.

    Alle rijen hebben hetzelfde apparaat en dezelfde locatie. Antwoord: rij-id → `Outcome`.
    """
    outcomes: dict[str, Outcome] = {}
    to_post: list[CustomerTrackedKeyword] = []
    for row in rows:
        term_id = _existing(target, row.keyword_key, location_name, device)
        if term_id is not None:
            outcomes[row.id] = Outcome("active", term_id)
        else:
            to_post.append(row)

    if to_post:
        outcomes.update(_post_and_read(customer, to_post, target, location_name=location_name, device=device,
                                       client=client))
    for row in rows:
        outcome = outcomes[row.id]
        row.tracker, row.status, row.last_error = "prt", outcome.status, outcome.error
        row.prt_url_term_id = outcome.prt_url_term_id
        row.updated_at = now
    return outcomes


def _post_and_read(
    customer: CustomerWebsite,
    rows: list[CustomerTrackedKeyword],
    target: Target,
    *,
    location_name: str,
    device: str,
    client: httpx.Client | None,
) -> dict[str, Outcome]:
    keywords = [row.keyword for row in rows]
    options = target.form_options(device)
    envelope: dict[str, Any] | None = None
    error: ProRankTrackerServiceError | None = None
    owns = client is None
    http = client or httpx.Client(timeout=POST_TIMEOUT_SECONDS)
    try:
        try:
            if target.url_id is not None:
                envelope = prt.add_terms(target.url_id, keywords, [target.engine_id], client=http, **options)
            else:
                envelope = prt.add_url(target.url, keywords, [target.engine_id], client=http, **options)
        except ProRankTrackerServiceError as exc:
            error = exc
        logger.info("Posities: %d term(en) naar ProRankTracker voor klant %s: %s", len(keywords), customer.id,
                    envelope.get("result") if envelope else getattr(error, "code", "?"))

        # Nalezen (GET), ook na een fout: misschien is (een deel) toch aangekomen.
        new_terms: dict[str, int] = {}
        read_ok = False
        try:
            url_id = target.url_id
            if url_id is None and (error is None or error.code in UNKNOWN_CODES):
                url_id = _new_url_id(envelope, customer, http)
            if url_id is not None:
                before = {_int(raw.get("url_term_id")) for raw in target.terms}
                for raw in _url_terms(url_id, http):
                    term_id = _int(raw.get("url_term_id"))
                    # Geen apparaatcontrole: de rijen van PRT hebben geen apparaatveld; een term die
                    # er vóór de POST nog niet was, is van ons.
                    if (term_id is None or term_id in before or not is_organic(raw)
                            or not _location_matches(raw, location_name)):
                        continue
                    new_terms.setdefault(keyword_key(raw.get("name")), term_id)
                read_ok = True
        except (ProRankTrackerServiceError, httpx.HTTPError) as exc:
            logger.warning("Posities: nalezen in ProRankTracker mislukt voor klant %s (%s)", customer.id,
                           getattr(exc, "code", type(exc).__name__))
    finally:
        if owns:
            http.close()

    details = error.details if error is not None else (envelope or {}).get("error_details")
    partial = envelope is not None and envelope.get("result") == "partial_success"
    per_term = errors_by_term(details, keywords) if (partial or error is not None) else {}
    outcomes: dict[str, Outcome] = {}
    for row in rows:
        term_id = new_terms.get(row.keyword_key)
        if term_id is not None:
            outcomes[row.id] = Outcome("active", term_id)
        elif error is not None and error.code in UNKNOWN_CODES:
            outcomes[row.id] = Outcome("pending", None, MESSAGES["unknown"])
        elif error is not None:
            outcomes[row.id] = Outcome("failed", None, (per_term.get(row.keyword_key) or str(error))[:500])
        elif partial and row.keyword_key in per_term:
            outcomes[row.id] = Outcome("failed", None, per_term[row.keyword_key])
        elif partial and not per_term and read_ok:
            # Deels gelukt, details niet te koppelen: wat niet terug te lezen is, is niet toegevoegd.
            outcomes[row.id] = Outcome("failed", None, MESSAGES["partial"])
        elif partial:
            outcomes[row.id] = Outcome("pending", None, MESSAGES["unknown"])
        else:
            outcomes[row.id] = Outcome("pending", None, MESSAGES["sent"])
    return outcomes


__all__ = ["MESSAGES", "Outcome", "PrtAddError", "Target", "errors_by_term", "push", "resolve_target"]

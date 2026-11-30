"""Ahrefs API v3-client (sync httpx), gedeeld door features.

Elke functie geeft naast de data ook het aantal verbruikte API-units terug
(header `x-api-units-cost-total-actual`), zodat een scan zijn verbruik kan tonen.
Fouten worden vertaald naar `AhrefsServiceError` met een `code`. Elke aanvraag kost
minimaal 50 units; de kosten per rij staan per rapport bij de veldlijsten hieronder.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import httpx

from app.core.config import settings

API_URL = "https://api.ahrefs.com/v3"
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 15.0

# Kolommen per rapport. De unit-kosten per rij staan in de Ahrefs-reference:
# top-pages 24 (sum_traffic en top_keyword_volume kosten 10), pages-by-backlinks 8
# (refdomains_target kost 5), broken-backlinks 5, organic-keywords 24 (gemeten op het
# testdomein ahrefs.com met precies deze zes velden; elk extra veld kost meer units).
TOP_PAGES_FIELDS = (
    "url", "sum_traffic", "keywords", "top_keyword",
    "top_keyword_best_position", "top_keyword_volume",
)
BACKLINK_PAGES_FIELDS = ("url_to", "refdomains_target", "dofollow_to_target", "http_code_target")
BROKEN_BACKLINKS_FIELDS = ("url_from", "url_to", "domain_rating_source", "anchor", "http_code_target")
ORGANIC_KEYWORDS_FIELDS = (
    "keyword", "best_position", "best_position_diff", "best_position_url",
    "volume", "keyword_difficulty",
)
DOMAIN_FIELDS = (
    "domain_rating", "refdomains", "backlinks",
    "org_traffic", "org_keywords", "org_keywords_1_3", "org_cost",
)

# Concurrentieanalyse (gemeten 23-11-2026, "seo bureau", land nl). Een gewoon veld kost
# 1 unit per rij; de velden met een eigen prijs staan in de reference.
#
# serp-overview: rijen onder `positions`, `type` is echt een lijst (bv. ["organic"]).
#   `position` is de plek van het SERP-blok, niet de organische rang: features tellen mee
#   en sitelinks delen de positie van hun resultaat. top_positions=10 gaf 21 rijen
#   (posities 1-10) met maar 8 organische resultaten: 1 organic + 2 sitelink, 2 ai_overview
#   + 6 ai_overview_sitelink, 3 vier keer question, 4-10 organic. Haal dus ruimer op
#   (`SERP_EXTRA_POSITIONS`) en gebruik `organic_rows()`. Kosten: 15 units per rij
#   (refdomains 5 + tien velden van 1), dus 315 voor deze aanroep; feature-rijen tellen mee.
#   `traffic` (10 units) laten we hier weg; alleen Zoekwoorddetail vraagt het op.
#   - ai_overview: één rij zonder url/title.
#   - ai_overview_sitelink: url + title gevuld, metrieken leeg. Dit zijn de bronnen die
#     Google in de AI Overview citeert (`ai_overview_sources()`).
#   - question ("Mensen vragen ook"): vraagtekst in `title`, url leeg (`people_also_ask()`).
#   - Alleen organic-rijen hebben page_type, DR, UR, refdomains, backlinks en keywords.
#     `page_type` is een kommagescheiden string, bv. "/Landing_Page,/Landing_Page/Service_Page".
# keywords-explorer/overview: rijen onder `keywords`, niet in invoervolgorde. 31 units per
#   zoekwoord (volume, difficulty en intents 10, keyword 1); 62 voor twee zoekwoorden.
#   Bundel zoekwoorden in één aanroep (de API rekent vermoedelijk minimaal 50 per request).
#   `intents` is een object met booleans informational/navigational/commercial/
#   transactional/branded/local.
# batch-analysis met mode exact: rijen onder `targets` met `index` (volgorde van de invoer)
#   en `url` zonder protocol ("ahrefs.com/blog/"); koppel dus op `index`. Nominaal 50 units
#   voor twee URL's (minimum per request; per rij 1+1+1+1+5 = 9), op ahrefs.com 0.
SERP_FIELDS = (
    "position", "url", "title", "type", "page_type", "domain_rating", "url_rating",
    "refdomains", "backlinks", "keywords", "update_date",
)
SERP_EXTRA_POSITIONS = 5
KEYWORDS_OVERVIEW_FIELDS = ("keyword", "volume", "difficulty", "intents")
# Zoekwoordkansen: zonder intents, met CPC (dollarcent), traffic potential en parent topic.
# De kosten per zoekwoord zijn nog niet gemeten (zie OPPORTUNITY_UNITS_PER_KEYWORD in
# features/keywords/opportunity_schemas.py).
OPPORTUNITY_OVERVIEW_FIELDS = ("keyword", "volume", "difficulty", "cpc", "traffic_potential", "parent_topic")
# Zoekwoorddetail (één zoekwoord): alles uit de overview plus de maandhistorie. Units per rij
# volgens de spec: keyword 1, volume 10, difficulty 10, cpc 1, traffic_potential 10,
# parent_topic 1, intents 10, serp_features 1 (= 44) en volume_monthly_history 2 per maand
# (24 maanden = 48), samen ±92. De historie vraagt `volume_monthly_date_from`/`_to`.
KEYWORD_DETAIL_OVERVIEW_FIELDS = (
    "keyword", "volume", "difficulty", "cpc", "traffic_potential", "parent_topic", "intents",
    "serp_features", "volume_monthly_history",
)
# Zoekwoorddetail: de SERP met het geschatte verkeer per resultaat (`traffic` kost 10 units per
# rij, dus 25 per rij samen met `SERP_FIELDS`).
KEYWORD_DETAIL_SERP_FIELDS = SERP_FIELDS + ("traffic",)
# Typenamen voor advertenties bovenaan en het local pack (enum van `type` in de OpenAPI-spec van
# serp-overview; ook `serp_features` van keywords-explorer/overview gebruikt deze namen).
PAID_TOP_TYPE = "paid_top"
LOCAL_PACK_TYPES = frozenset({"local_pack", "local_teaser"})
URL_METRICS_FIELDS = ("index", "url", "domain_rating", "url_rating", "refdomains")
BATCH_MAX_TARGETS = 100

# Zoekwoorden › Concurrenten (gemeten 25-11-2026 op het testdomein ahrefs.com, land nl).
# Elke aanvraag kost minimaal 50 units.
# organic-competitors: rijen onder `competitors`, 6 units per rij met deze zes velden;
#   `share` is een percentage als float (bv. 8.4). Een `where` op `competitor_domain` werkt.
# batch-analysis met mode subdomains: rijen onder `targets`, met `index` en `url` zonder
#   protocol ("ahrefs.com/"); 14 units per rij (org_traffic is het dure veld).
# metrics-history: rijen onder `metrics`, oplopend op datum ("2026-10-01T00:00:00Z"),
#   11 units per rij.
# organic-keywords met alleen keyword + best_position en ZONDER order_by: 2 units per rij;
#   de standaardvolgorde is dan op verkeer aflopend. Elke order_by (ook op een niet
#   geselecteerd veld als volume of sum_traffic) maakt het 12 per rij. Een `where` met een
#   or-lijst van zoekwoorden werkt; wat niet rankt komt gewoon niet terug. Het testdomein
#   geeft hoogstens 100 rijen terug, ook bij een hogere limit.
COMPETITOR_FIELDS = (
    "competitor_domain", "domain_rating", "keywords_common",
    "keywords_competitor", "keywords_target", "share",
)
DOMAIN_METRICS_FIELDS = (
    "index", "url", "domain_rating", "org_keywords",
    "org_keywords_1_3", "org_keywords_4_10", "org_traffic",
)
HISTORY_FIELDS = ("date", "org_traffic")
TOP10_KEYWORD_FIELDS = ("keyword", "best_position")
# Zoekwoordonderzoek: de positie van de klant mét de rankende pagina. `best_position_url` kost
# volgens de metingen bij Zoekwoordkansen circa 1 unit per rij extra (zes velden = 24 units,
# waarvan volume en keyword_difficulty 10 elk), dus ±3 per rij.
TOP10_KEYWORD_URL_FIELDS = ("keyword", "best_position", "best_position_url")
# Themakaart: per domein de zoekwoorden met het meeste verkeer, met pagina, verkeer en merkvlag.
# Gemeten op het testdomein ahrefs.com (country nl, 2026-11-30), zonder order_by (de
# standaardvolgorde is dan verkeer aflopend): keyword + best_position + best_position_url +
# sum_traffic kost 13 units per rij, met is_branded erbij 14 per rij; minimaal 50 per aanvraag.
# Bij ahrefs.com was ±49% van het verkeer het merkzoekwoord; daarom selecteren we is_branded en
# sluiten we merkzoekwoorden uit van de themakaart.
THEME_KEYWORD_FIELDS = ("keyword", "best_position", "best_position_url", "sum_traffic", "is_branded")

# keywords-explorer/matching-terms (Zoekwoordonderzoek: ideeën op basis van de diensten): rijen
# onder `keywords`. Params: select, country, keywords (komma-gescheiden), limit, match_mode
# ("terms" = alle woorden in willekeurige volgorde, "phrase" = als woordgroep) en terms ("all"
# of "questions"). De spec noemt geen kosten per rij; zie UNITS_PER_MATCHING_TERM_ROW in
# features/keywords/research_schemas.py (voorzichtig geschat op 32, nog te meten). Zonder
# order_by: de standaardvolgorde van Ahrefs (in de interface op volume aflopend; bij de eerste
# echte run controleren).
MATCHING_TERMS_FIELDS = ("keyword", "volume", "difficulty", "intents", "parent_topic")


class AhrefsServiceError(Exception):
    def __init__(self, message: str, code: str = "ahrefs_error"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AhrefsResult:
    """Antwoord van één request: `rows` voor lijsten, `data` voor één object."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    units: int = 0
    cached: bool = False


def is_configured() -> bool:
    return bool(settings.ahrefs_api_key.strip())


def _retry_wait(response: httpx.Response | None, attempt: int) -> float:
    header = response.headers.get("Retry-After") if response is not None else None
    try:
        wait = float(header) if header else float(2 ** attempt)
    except ValueError:
        wait = float(2 ** attempt)
    return max(0.0, min(wait, MAX_RETRY_WAIT_SECONDS))


def _units(response: httpx.Response) -> int:
    for header in ("x-api-units-cost-total-actual", "x-api-units-cost-total"):
        try:
            return max(0, int(float(response.headers.get(header, ""))))
        except ValueError:
            continue
    return 0


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(payload, dict) and payload.get("error"):
        return str(payload["error"])[:300]
    return f"HTTP {response.status_code}"


def _request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any], httpx.Response]:
    """Voer één request uit en geef de JSON-payload plus de response terug.

    `client` is alleen bedoeld voor tests (httpx.MockTransport).
    """
    token = settings.ahrefs_api_key.strip()
    if not token:
        raise AhrefsServiceError(
            "Ahrefs is niet gekoppeld: AHREFS_API_KEY ontbreekt in de backend-configuratie.",
            code="not_configured",
        )
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    owns_client = client is None
    http = client or httpx.Client(timeout=settings.ahrefs_request_timeout_seconds)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            last_attempt = attempt == MAX_ATTEMPTS
            try:
                response = http.request(
                    method, f"{API_URL}{path}", headers=headers, params=params, json=json
                )
            except httpx.TimeoutException as exc:
                raise AhrefsServiceError("Timeout bij verbinden met Ahrefs.", code="timeout") from exc
            except httpx.HTTPError as exc:
                raise AhrefsServiceError(
                    "Kon geen verbinding maken met Ahrefs.", code="connection_error"
                ) from exc

            if response.status_code == 401:
                raise AhrefsServiceError("Ahrefs weigert de API-key (ongeldig of verlopen).", code="unauthorized")
            if response.status_code == 403:
                # Onvoldoende units, geen API-toegang op dit abonnement of meer rijen dan toegestaan.
                raise AhrefsServiceError(
                    f"Ahrefs staat deze aanvraag niet toe: {_error_message(response)}", code="forbidden"
                )
            if response.status_code == 429 or response.status_code >= 500:
                if last_attempt:
                    code = "rate_limited" if response.status_code == 429 else "ahrefs_error"
                    raise AhrefsServiceError(
                        f"Ahrefs is tijdelijk niet beschikbaar (HTTP {response.status_code}).", code=code
                    )
                time.sleep(_retry_wait(response, attempt))
                continue
            if response.status_code >= 400:
                raise AhrefsServiceError(f"Ahrefs-fout: {_error_message(response)}", code="ahrefs_error")

            try:
                payload = response.json()
            except ValueError as exc:
                raise AhrefsServiceError("Onleesbaar antwoord van Ahrefs.", code="ahrefs_error") from exc
            if not isinstance(payload, dict):
                raise AhrefsServiceError("Onleesbaar antwoord van Ahrefs.", code="ahrefs_error")
            return payload, response
        raise AhrefsServiceError("Ahrefs-request mislukt.", code="ahrefs_error")
    finally:
        if owns_client:
            http.close()


def _rows(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [row for row in (payload.get(key) or []) if isinstance(row, dict)]


def _result(payload: dict[str, Any], response: httpx.Response, key: str) -> AhrefsResult:
    return AhrefsResult(
        rows=_rows(payload, key),
        units=_units(response),
        cached=response.headers.get("x-api-cache") == "hit",
    )


def _site_explorer(
    report: str, key: str, params: dict[str, Any], client: httpx.Client | None
) -> AhrefsResult:
    payload, response = _request("GET", f"/site-explorer/{report}", params=params, client=client)
    return _result(payload, response, key)


def domain_overview(
    target: str, *, country: str | None = None, client: httpx.Client | None = None
) -> AhrefsResult:
    """Kerncijfers van het domein: DR, verwijzende domeinen, organisch verkeer."""
    body: dict[str, Any] = {
        "select": list(DOMAIN_FIELDS),
        "targets": [{"url": target, "mode": "subdomains", "protocol": "both"}],
    }
    if country:
        body["country"] = country
    payload, response = _request("POST", "/batch-analysis/batch-analysis", json=body, client=client)
    rows = _rows(payload, "targets")
    return AhrefsResult(
        rows=rows,
        data={k: rows[0].get(k) for k in DOMAIN_FIELDS} if rows else {},
        units=_units(response),
        cached=response.headers.get("x-api-cache") == "hit",
    )


def top_pages(
    target: str,
    *,
    country: str | None = None,
    limit: int = 200,
    on_date: date | None = None,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Pagina's met het meeste organische verkeer, met hun topzoekwoord."""
    params: dict[str, Any] = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "date": (on_date or date.today()).isoformat(),
        "select": ",".join(TOP_PAGES_FIELDS),
        "order_by": "sum_traffic:desc",
        "limit": limit,
    }
    if country:
        params["country"] = country
    return _site_explorer("top-pages", "pages", params, client)


def organic_keywords(
    target: str,
    *,
    country: str | None = None,
    position_min: int = 4,
    position_max: int = 20,
    limit: int = 50,
    compare_days: int = 30,
    on_date: date | None = None,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Zoekwoorden waarop het domein rankt binnen `position_min`–`position_max`, hoogste volume eerst.

    Met `date_compared` (`compare_days` terug) komt `best_position_diff` mee: huidige positie
    min de positie toen, dus negatief bij een stijging en `None` als het zoekwoord toen niet rankte.
    """
    today = on_date or date.today()
    where = {
        "and": [
            {"field": "best_position", "is": ["gte", position_min]},
            {"field": "best_position", "is": ["lte", position_max]},
        ]
    }
    params: dict[str, Any] = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "date": today.isoformat(),
        "date_compared": (today - timedelta(days=compare_days)).isoformat(),
        "select": ",".join(ORGANIC_KEYWORDS_FIELDS),
        "where": json.dumps(where, separators=(",", ":")),
        "order_by": "volume:desc",
        "limit": limit,
    }
    if country:
        params["country"] = country
    return _site_explorer("organic-keywords", "keywords", params, client)


def pages_by_backlinks(
    target: str, *, limit: int = 200, client: httpx.Client | None = None
) -> AhrefsResult:
    """Pagina's met de meeste verwijzende domeinen (alleen live backlinks)."""
    params = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "history": "live",
        "select": ",".join(BACKLINK_PAGES_FIELDS),
        "order_by": "refdomains_target:desc",
        "limit": limit,
    }
    return _site_explorer("pages-by-backlinks", "pages", params, client)


def broken_backlinks(
    target: str, *, limit: int = 100, client: httpx.Client | None = None
) -> AhrefsResult:
    """Backlinks die volgens Ahrefs op een kapotte pagina uitkomen, sterkste domeinen eerst."""
    params = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "aggregation": "1_per_domain",
        "select": ",".join(BROKEN_BACKLINKS_FIELDS),
        "order_by": "domain_rating_source:desc",
        "limit": limit,
    }
    return _site_explorer("broken-backlinks", "backlinks", params, client)


def serp_overview(
    keyword: str,
    *,
    country: str | None = None,
    top_positions: int = 10,
    fields: tuple[str, ...] | None = None,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """De laatst bekende Google-SERP van een zoekwoord, inclusief SERP-features.

    `top_positions` telt SERP-blokken, geen organische resultaten (zie het commentaar
    bovenin). Voor de top N organische pagina's: vraag `N + SERP_EXTRA_POSITIONS` op en
    filter met `organic_rows()`. `fields` (standaard `SERP_FIELDS`) maakt een smallere en
    dus goedkopere selectie mogelijk; `organic_rows()` heeft `position`, `url` en `type` nodig.
    """
    params: dict[str, Any] = {
        "select": ",".join(fields or SERP_FIELDS),
        "keyword": keyword.strip(),
        "country": country or settings.ahrefs_country,
        "top_positions": top_positions,
    }
    payload, response = _request("GET", "/serp-overview/serp-overview", params=params, client=client)
    return _result(payload, response, "positions")


def keywords_overview(
    keywords: list[str],
    *,
    country: str | None = None,
    fields: tuple[str, ...] | list[str] | None = None,
    volume_monthly_date_from: date | None = None,
    volume_monthly_date_to: date | None = None,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Volume, moeilijkheid (`difficulty`) en zoekintentie voor een lijst zoekwoorden.

    Eén aanroep voor alle zoekwoorden; de API scheidt op komma's, dus zoekwoorden met een
    komma vallen af. De rijen komen niet in de volgorde van de invoer terug. `fields`
    (standaard `KEYWORDS_OVERVIEW_FIELDS`) maakt een andere selectie mogelijk, bijv.
    `OPPORTUNITY_OVERVIEW_FIELDS` voor Zoekwoordkansen. `volume_monthly_date_from`/`_to`
    zijn nodig voor het veld `volume_monthly_history` (2 units per maand per rij).
    """
    cleaned = list(dict.fromkeys(k.strip() for k in keywords if k and k.strip() and "," not in k))
    if not cleaned:
        return AhrefsResult()
    params: dict[str, Any] = {
        "select": ",".join(fields or KEYWORDS_OVERVIEW_FIELDS),
        "country": country or settings.ahrefs_country,
        "keywords": ",".join(cleaned),
    }
    if volume_monthly_date_from is not None:
        params["volume_monthly_date_from"] = volume_monthly_date_from.isoformat()
    if volume_monthly_date_to is not None:
        params["volume_monthly_date_to"] = volume_monthly_date_to.isoformat()
    payload, response = _request("GET", "/keywords-explorer/overview", params=params, client=client)
    return _result(payload, response, "keywords")


def url_metrics(urls: list[str], *, client: httpx.Client | None = None) -> AhrefsResult:
    """DR, UR en verwijzende domeinen van losse pagina's (batch-analysis, `mode: exact`).

    Per request maximaal `BATCH_MAX_TARGETS` URL's; meer wordt in delen opgehaald. Ahrefs
    geeft `url` zonder protocol terug, dus elke rij krijgt `target` met de URL zoals
    opgegeven (gekoppeld via `index`).
    """
    targets = [u.strip() for u in urls if u and u.strip()]
    rows: list[dict[str, Any]] = []
    units = 0
    cached = bool(targets)
    for start in range(0, len(targets), BATCH_MAX_TARGETS):
        chunk = targets[start:start + BATCH_MAX_TARGETS]
        body = {
            "select": list(URL_METRICS_FIELDS),
            "targets": [{"url": url, "mode": "exact", "protocol": "both"} for url in chunk],
        }
        payload, response = _request("POST", "/batch-analysis/batch-analysis", json=body, client=client)
        for row in _rows(payload, "targets"):
            index = row.get("index")
            target = chunk[index] if isinstance(index, int) and 0 <= index < len(chunk) else None
            rows.append({**row, "target": target})
        units += _units(response)
        cached = cached and response.headers.get("x-api-cache") == "hit"
    return AhrefsResult(rows=rows, units=units, cached=cached)


def _json(where: dict[str, Any]) -> str:
    return json.dumps(where, separators=(",", ":"), ensure_ascii=False)


def organic_competitors(
    target: str,
    *,
    country: str | None = None,
    limit: int = 20,
    domains: list[str] | None = None,
    on_date: date | None = None,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Organische concurrenten van het domein: domeinen die op dezelfde zoekwoorden ranken.

    Zonder `domains` de `limit` domeinen met de meeste gedeelde zoekwoorden. Met `domains`
    alleen die domeinen (een `where` op `competitor_domain`, `limit` = aantal domeinen);
    een domein zonder gedeelde zoekwoorden komt dan niet terug.
    """
    params: dict[str, Any] = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "date": (on_date or date.today()).isoformat(),
        "select": ",".join(COMPETITOR_FIELDS),
    }
    wanted = [d.strip() for d in (domains or []) if d and d.strip()]
    if wanted:
        params["where"] = _json(
            {"or": [{"field": "competitor_domain", "is": ["eq", d]} for d in wanted]}
        )
        params["limit"] = len(wanted)
    else:
        params["order_by"] = "keywords_common:desc"
        params["limit"] = limit
    if country:
        params["country"] = country
    return _site_explorer("organic-competitors", "competitors", params, client)


def domains_metrics(
    domains: list[str], *, country: str | None = None, client: httpx.Client | None = None
) -> AhrefsResult:
    """DR, organische zoekwoorden (totaal, 1–3, 4–10) en verkeer voor meerdere domeinen.

    Batch-analysis met `mode: subdomains`, per request maximaal `BATCH_MAX_TARGETS` domeinen.
    Elke rij krijgt `target` met het domein zoals opgegeven (gekoppeld via `index`).
    """
    targets = [d.strip() for d in domains if d and d.strip()]
    rows: list[dict[str, Any]] = []
    units = 0
    cached = bool(targets)
    for start in range(0, len(targets), BATCH_MAX_TARGETS):
        chunk = targets[start:start + BATCH_MAX_TARGETS]
        body: dict[str, Any] = {
            "select": list(DOMAIN_METRICS_FIELDS),
            "targets": [{"url": d, "mode": "subdomains", "protocol": "both"} for d in chunk],
        }
        if country:
            body["country"] = country
        payload, response = _request("POST", "/batch-analysis/batch-analysis", json=body, client=client)
        for row in _rows(payload, "targets"):
            index = row.get("index")
            target = chunk[index] if isinstance(index, int) and 0 <= index < len(chunk) else None
            rows.append({**row, "target": target})
        units += _units(response)
        cached = cached and response.headers.get("x-api-cache") == "hit"
    return AhrefsResult(rows=rows, units=units, cached=cached)


def metrics_history(
    target: str,
    *,
    country: str | None = None,
    date_from: date,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Organisch verkeer per maand vanaf `date_from`, oplopend op datum."""
    params: dict[str, Any] = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "date_from": date_from.isoformat(),
        "history_grouping": "monthly",
        "select": ",".join(HISTORY_FIELDS),
    }
    if country:
        params["country"] = country
    return _site_explorer("metrics-history", "metrics", params, client)


def top10_keywords(
    target: str,
    *,
    country: str | None = None,
    limit: int,
    keywords: list[str] | None = None,
    max_position: int | None = 10,
    fields: tuple[str, ...] | list[str] | None = None,
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Zoekwoorden waarop het domein in de top 10 staat (`keyword`, `best_position`).

    Zonder `keywords` de eerste `limit` zoekwoorden in de standaardvolgorde van Ahrefs (op
    verkeer aflopend). Met `keywords` alleen die zoekwoorden (een or-lijst in de `where`);
    wat niet in de top 10 staat komt niet terug. Haalt de lijst `limit` rijen, dan is hij
    vermoedelijk afgekapt. `max_position` (standaard 10) is de positiegrens; `None` laat die
    weg, zodat ook een positie buiten de top 10 terugkomt (bijv. #14 voor de content gap).
    `fields` (standaard `TOP10_KEYWORD_FIELDS`) maakt een andere selectie mogelijk, bijv.
    `TOP10_KEYWORD_URL_FIELDS` voor de rankende pagina.
    """
    conditions: list[dict[str, Any]] = []
    if max_position is not None:
        conditions.append({"field": "best_position", "is": ["lte", max_position]})
    wanted = [k.strip() for k in (keywords or []) if k and k.strip()]
    if wanted:
        conditions.append({"or": [{"field": "keyword", "is": ["eq", k]} for k in wanted]})
    params: dict[str, Any] = {
        "target": target,
        "mode": "subdomains",
        "protocol": "both",
        "date": date.today().isoformat(),
        "select": ",".join(fields or TOP10_KEYWORD_FIELDS),
        # Bewust geen order_by: die maakt een rij 12 units in plaats van 2 (zie bovenin).
        "limit": limit,
    }
    if conditions:
        params["where"] = _json({"and": conditions})
    if country:
        params["country"] = country
    return _site_explorer("organic-keywords", "keywords", params, client)


def matching_terms(
    keywords: list[str],
    *,
    country: str | None = None,
    limit: int,
    fields: tuple[str, ...] | list[str] | None = None,
    match_mode: str = "terms",
    terms: str = "all",
    client: httpx.Client | None = None,
) -> AhrefsResult:
    """Zoekwoordideeën die de woorden van `keywords` bevatten (keywords-explorer/matching-terms).

    `fields` (standaard `MATCHING_TERMS_FIELDS`: keyword, volume, difficulty, intents,
    parent_topic). De API scheidt op komma's, dus zoekwoorden met een komma vallen af; zonder
    zoekwoorden geen aanvraag. Hoogstens `limit` rijen.
    """
    cleaned = list(dict.fromkeys(k.strip() for k in keywords if k and k.strip() and "," not in k))
    if not cleaned:
        return AhrefsResult()
    params: dict[str, Any] = {
        "select": ",".join(fields or MATCHING_TERMS_FIELDS),
        "country": country or settings.ahrefs_country,
        "keywords": ",".join(cleaned),
        "limit": max(1, int(limit)),
        "match_mode": match_mode,
        "terms": terms,
    }
    payload, response = _request("GET", "/keywords-explorer/matching-terms", params=params, client=client)
    return _result(payload, response, "keywords")


def _types(row: dict[str, Any]) -> list[str]:
    value = row.get("type")
    if isinstance(value, str):
        return [value]
    return [t for t in (value or []) if isinstance(t, str)]


def _position(row: dict[str, Any]) -> float:
    value = row.get("position")
    return float(value) if isinstance(value, (int, float)) else float("inf")


def organic_rows(result: AhrefsResult, top_n: int) -> list[dict[str, Any]]:
    """De top N organische resultaten uit `serp_overview`, op positie en zonder dubbele URL's.

    Elke rij krijgt `organic_position` (1..N): de rang onder de organische resultaten.
    `position` blijft de SERP-positie van Ahrefs, waarin features meetellen.
    """
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for row in sorted(result.rows, key=_position):
        url = (row.get("url") or "").strip()
        if "organic" not in _types(row) or not url or url in seen:
            continue
        seen.add(url)
        rows.append({**row, "organic_position": len(rows) + 1})
        if len(rows) >= top_n:
            break
    return rows


def serp_features(result: AhrefsResult) -> list[str]:
    """Gesorteerde lijst van de feature-types in de SERP, alles behalve `organic`."""
    return sorted({t for row in result.rows for t in _types(row)} - {"organic"})


def ai_overview_sources(result: AhrefsResult) -> list[dict[str, Any]]:
    """Bronnen die Google in de AI Overview citeert: `url` en `title`, op volgorde, zonder dubbelen."""
    seen: set[str] = set()
    sources: list[dict[str, Any]] = []
    for row in sorted(result.rows, key=_position):
        url = (row.get("url") or "").strip()
        if "ai_overview_sitelink" not in _types(row) or not url or url in seen:
            continue
        seen.add(url)
        sources.append({"url": url, "title": row.get("title")})
    return sources


def people_also_ask(result: AhrefsResult) -> list[str]:
    """Vragen uit "Mensen vragen ook" (rijen van type `question`, vraag in `title`)."""
    seen: set[str] = set()
    questions: list[str] = []
    for row in sorted(result.rows, key=_position):
        title = (row.get("title") or "").strip()
        if "question" not in _types(row) or not title or title in seen:
            continue
        seen.add(title)
        questions.append(title)
    return questions


def ads_and_local_pack(result: AhrefsResult) -> tuple[int, bool]:
    """Aantal advertenties bovenaan (`paid_top`, zonder dubbele URL's en zonder sitelinks van een
    advertentie) en of er een local pack in de SERP staat."""
    seen: set[str] = set()
    ads = 0
    local_pack = False
    for row in sorted(result.rows, key=_position):
        types = _types(row)
        if LOCAL_PACK_TYPES & set(types):
            local_pack = True
        if PAID_TOP_TYPE not in types or "paid_sitelink" in types:
            continue
        url = (row.get("url") or "").strip()
        key = url or f"#{row.get('position')}"
        if key in seen:
            continue
        seen.add(key)
        ads += 1
    return ads, local_pack


def limits_and_usage(*, client: httpx.Client | None = None) -> dict[str, Any]:
    """Abonnement, maandlimiet en verbruik. Dit endpoint kost geen units."""
    payload, _ = _request("GET", "/subscription-info/limits-and-usage", client=client)
    data = payload.get("limits_and_usage")
    return data if isinstance(data, dict) else {}

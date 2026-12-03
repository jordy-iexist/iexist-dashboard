"""De rekenregels van Zoekwoorden › Omzetpotentieel.

Puur: geen database, geen netwerk en geen instellingen.

**Samenvoegen** (`merge_sources`), per `keyword_key`:

- PRT (gevolgde zoekwoorden, met de URL uit `matchedurl`) komt altijd mee, ook boven positie 50;
- Search Console (per zoekterm al samengevat in `potential_collect`): positie = het gewogen
  gemiddelde, afgerond, alleen 1–50; pagina = de pagina met de meeste vertoningen; volume ≈
  vertoningen ÷ 3 (90 dagen → per maand), gemarkeerd als benadering (`volume_estimated`);
- Ahrefs (bewaarde ophaling, positie 1–50);
- merkzoektermen uit Search Console en Ahrefs vallen af (`is_brand`); PRT niet;
- voorrang per veld (de eerste bron met een waarde): positie PRT → Search Console → Ahrefs,
  volume PRT → Ahrefs → Search Console (≈), pagina PRT → Search Console → Ahrefs;
- afkappen: alle PRT-zoekwoorden, aangevuld tot `KEYWORD_LIMIT` op volume (aflopend);
- daarna de nieuwe-paginakansen die nog niet voorkomen (niet in het plafond): geen positie,
  doel 5, standaard `NEW_PAGE_HOURS` uur, bron "opportunity", `kind = "new_page"`.

**Rekenen**, per zoekwoord:

- **nu**: de PRT-positie (1–100); zonder positie of boven 20 is de CTR 0;
- **doel** (regel): 3 als het zoekwoord nu in de top 10 staat, anders 5;
- **extra bezoek** = volume × max(0, CTR(doel) − CTR(nu)), afgerond op een geheel getal;
- **aanvragen** = extra bezoek × bezoek→aanvraag;
- **waarde/mnd** = aanvragen × aanvraag→klant × waarde nieuwe klant (None zonder waarde); bij een
  webshop telt aanvraag→klant als 100% (bestellingen × gemiddelde orderwaarde);
- **uren** (regel) = 4 + (start − doel), begrensd op 4–24; start = nu, zonder positie 30; bij
  een nieuwe pagina `NEW_PAGE_HOURS`;
- **€ per uur** = waarde ÷ uren.

Volgorde: € per uur aflopend (gelijk aan extra bezoek ÷ uren, want de waarde is evenredig met het
bezoek; zo is de volgorde ook zonder waarde dezelfde). Rijen zonder winst staan onderaan. De
eerste drie rijen met winst krijgen `rank` 1, 2 en 3.

Het extra bezoek wordt eerst afgerond; aanvragen en waarde rekenen met dat afgeronde getal,
zodat de uitgeschreven som op het scherm klopt (290 × 1,5% = 4,35).

**Per pagina** (`pages`): zie `PotentialPage` in `potential_schemas.py`.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.parse import unquote, urlsplit

from app.features.customers.rankings import keyword_key, position
from app.features.keywords.potential_schemas import (
    HOURS_MAX,
    HOURS_MIN,
    TARGET_MAX,
    TARGET_MIN,
    Assumptions,
    Example,
    Kpis,
    PotentialPage,
    PotentialRow,
    Totals,
)

CURVE_POSITIONS = 20
TOP10 = 10
TARGET_TOP10 = 3
TARGET_OTHER = 5
HOURS_BASE = 4
HOURS_CAP = 24
START_WITHOUT_POSITION = 30
TOP_N = 3
KEYWORD_LIMIT = 200
MAX_SOURCE_POSITION = 50  # Search Console en Ahrefs: alleen positie 1–50
GSC_MONTHS = 3  # 90 dagen Search Console → volume per maand ≈ vertoningen ÷ 3
NEW_PAGE_HOURS = 16.0
SOURCE_ORDER = ("prt", "gsc", "ahrefs", "opportunity")


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


# --- regels ----------------------------------------------------------------------------------


def ctr_at(pos: int | None, curve: Sequence[float]) -> float:
    """CTR op een positie uit de curve (positie 1 = `curve[0]`); None of boven 20 → 0."""
    if pos is None or pos < 1 or pos > min(CURVE_POSITIONS, len(curve)):
        return 0.0
    return float(curve[pos - 1])


def default_target(now: int | None) -> int:
    """3 als het zoekwoord nu in de top 10 staat, anders 5."""
    return TARGET_TOP10 if now is not None and now <= TOP10 else TARGET_OTHER


def default_hours(now: int | None, target: int) -> float:
    """4 + het aantal posities dat het zoekwoord moet stijgen (start 30 zonder positie), 4–24."""
    start = now if now is not None else START_WITHOUT_POSITION
    return float(min(HOURS_CAP, max(HOURS_BASE, HOURS_BASE + (start - target))))


# --- PRT-rijen -------------------------------------------------------------------------------


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return None if not text or text == "None" else text


def _item(key: str, keyword: Any, *, position_: int | None = None, volume: int | None = None,
          url: str | None = None, source: str = "prt", kind: str = "ranking",
          volume_estimated: bool = False) -> dict[str, Any]:
    return {"key": key, "keyword": " ".join(str(keyword).split()), "position": position_, "volume": volume,
            "volume_estimated": volume_estimated, "url": url, "sources": [source], "kind": kind}


def merge_prt(prt_rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Eén regel per zoekwoord (`keyword_key`) uit de PRT-rijen.

    Wordt een zoekwoord meerdere keren gevolgd (andere zoekmachine of locatie), dan geldt de
    beste positie en het hoogste volume; de naam komt van de eerste rij. De URL (`matchedurl`)
    komt van de rij met de beste positie, anders van de eerste rij met een URL.
    """
    merged: dict[str, dict[str, Any]] = {}
    for row in prt_rows:
        key = keyword_key(row.get("name"))
        if not key:
            continue
        rank = position(row.get("rank"))
        volume = _int(row.get("localmonthlysearches"))
        if volume is not None and volume < 0:
            volume = None
        url = _text(row.get("matchedurl"))
        item = merged.get(key)
        if item is None:
            merged[key] = _item(key, row.get("name"), position_=rank, volume=volume, url=url)
            continue
        if rank is not None and (item["position"] is None or rank < item["position"]):
            item["position"] = rank
            item["url"] = url or item["url"]
        elif item["url"] is None:
            item["url"] = url
        if volume is not None and (item["volume"] is None or volume > item["volume"]):
            item["volume"] = volume
    return list(merged.values())


def _round_position(value: Any) -> int | None:
    """Afgeronde positie (half naar boven), alleen 1–50."""
    number = _float(value)
    if number is None:
        return None
    rounded = int(number + 0.5)
    return rounded if 1 <= rounded <= MAX_SOURCE_POSITION else None


def gsc_items(queries: Iterable[Mapping[str, Any]], is_brand: Callable[[str], bool]) -> dict[str, dict[str, Any]]:
    """Search Console-zoektermen (`{query, position, impressions, url}`, per zoekterm al
    samengevat) → items; merk en posities buiten 1–50 vallen af. Volume ≈ vertoningen ÷ 3."""
    out: dict[str, dict[str, Any]] = {}
    for raw in queries:
        query = _text(raw.get("query"))
        key = keyword_key(query)
        rank = _round_position(raw.get("position"))
        if not key or rank is None or is_brand(query) or key in out:
            continue
        impressions = max(0.0, _float(raw.get("impressions")) or 0.0)
        out[key] = _item(key, query, position_=rank, volume=int(impressions / GSC_MONTHS + 0.5),
                         url=_text(raw.get("url")), source="gsc", volume_estimated=True)
    return out


def ahrefs_items(rows_: Iterable[Mapping[str, Any]], is_brand: Callable[[str], bool]) -> dict[str, dict[str, Any]]:
    """Bewaarde Ahrefs-rijen (`{keyword, position, volume, url}`) → items; merk en posities
    buiten 1–50 vallen af. Komt een zoekwoord dubbel voor, dan telt de eerste (hoogste volume)."""
    out: dict[str, dict[str, Any]] = {}
    for raw in rows_:
        keyword = _text(raw.get("keyword"))
        key = keyword_key(keyword)
        rank = _int(raw.get("position"))
        if not key or rank is None or not 1 <= rank <= MAX_SOURCE_POSITION or is_brand(keyword) or key in out:
            continue
        volume = _int(raw.get("volume"))
        out[key] = _item(key, keyword, position_=rank, volume=volume if volume is not None and volume >= 0 else None,
                         url=_text(raw.get("url")), source="ahrefs")
    return out


def _first(field: str, *candidates: Mapping[str, Any] | None) -> tuple[Any, Mapping[str, Any] | None]:
    for item in candidates:
        if item is not None and item.get(field) is not None:
            return item[field], item
    return None, None


def _volume_key(item: Mapping[str, Any]) -> tuple:
    volume = item.get("volume")
    rank = item.get("position")
    return (volume is None, -(volume or 0), rank if rank is not None else 999, item["key"])


def merge_sources(
    prt_rows: Iterable[Mapping[str, Any]],
    gsc_queries: Iterable[Mapping[str, Any]] = (),
    ahrefs_rows: Iterable[Mapping[str, Any]] = (),
    new_pages: Iterable[Mapping[str, Any]] = (),
    *,
    is_brand: Callable[[str], bool] | None = None,
    limit: int = KEYWORD_LIMIT,
) -> list[dict[str, Any]]:
    """Alle bronnen samengevoegd tot items (zie de docstring van de module).

    `new_pages`: kansen `{key?, keyword, volume}` van het type `new_page`; alleen die nog niet
    in de samengevoegde lijst (vóór het afkappen) voorkomen.
    """
    brand = is_brand or (lambda _query: False)
    prt = {item["key"]: item for item in merge_prt(prt_rows)}
    gsc = gsc_items(gsc_queries, brand)
    ahrefs = ahrefs_items(ahrefs_rows, brand)

    merged: dict[str, dict[str, Any]] = {}
    for key in [*prt, *(k for k in gsc if k not in prt), *(k for k in ahrefs if k not in prt and k not in gsc)]:
        p, g, a = prt.get(key), gsc.get(key), ahrefs.get(key)
        base = p or a or g
        rank, _ = _first("position", p, g, a)
        volume, volume_from = _first("volume", p, a, g)
        url, _ = _first("url", p, g, a)
        merged[key] = {
            "key": key, "keyword": base["keyword"], "position": rank, "volume": volume,
            "volume_estimated": volume_from is g and g is not None, "url": url,
            "sources": [name for name, item in (("prt", p), ("gsc", g), ("ahrefs", a)) if item is not None],
            "kind": "ranking",
        }

    tracked = [item for item in merged.values() if "prt" in item["sources"]]
    others = sorted((item for item in merged.values() if "prt" not in item["sources"]), key=_volume_key)
    result = tracked + others[: max(0, limit - len(tracked))]

    for raw in new_pages:
        key = keyword_key(raw.get("key") or raw.get("keyword"))
        keyword = _text(raw.get("keyword")) or key
        if not key or key in merged:
            continue
        volume = _int(raw.get("volume"))
        merged[key] = _item(key, keyword, volume=volume if volume is not None and volume >= 0 else None,
                            source="opportunity", kind="new_page")
        result.append(merged[key])
    return result


def clean_override(value: Any) -> dict[str, Any]:
    """`{target, hours}` uit de opgeslagen JSON; ongeldige of lege waarden vallen weg."""
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, Any] = {}
    target = _int(value.get("target"))
    if target is not None and TARGET_MIN <= target <= TARGET_MAX:
        out["target"] = target
    hours = _float(value.get("hours"))
    if hours is not None and HOURS_MIN <= hours <= HOURS_MAX:
        out["hours"] = hours
    return out


# --- berekening ------------------------------------------------------------------------------


def _row(item: Mapping[str, Any], curve: Sequence[float], assumptions: Assumptions,
         override: Mapping[str, Any]) -> PotentialRow:
    now = item.get("position")
    volume = item.get("volume")
    kind = item.get("kind") or "ranking"
    target_default = default_target(now)
    target = override.get("target", target_default)
    hours_default = NEW_PAGE_HOURS if kind == "new_page" else default_hours(now, target)
    hours = float(override.get("hours", hours_default))

    ctr_now = ctr_at(now, curve)
    ctr_target = ctr_at(target, curve)
    visits = int(round((volume or 0) * max(0.0, ctr_target - ctr_now)))
    leads_raw = visits * assumptions.visit_to_lead
    value = None
    per_hour = None
    if assumptions.client_value_eur is not None:
        value_raw = leads_raw * assumptions.effective_lead_to_client * assumptions.client_value_eur
        value = round(value_raw, 2)
        if value_raw > 0 and hours > 0:
            per_hour = round(value_raw / hours, 2)
    return PotentialRow(
        key=item["key"], keyword=item["keyword"], volume=volume, position=now,
        target=target, target_default=target_default, target_custom="target" in override,
        hours=hours, hours_default=hours_default, hours_custom="hours" in override,
        ctr_now=round(ctr_now, 6), ctr_target=round(ctr_target, 6),
        visits=visits, leads=round(leads_raw, 2), value_eur=value, per_hour_eur=per_hour,
        url=item.get("url"), sources=list(item.get("sources") or ["prt"]),
        volume_estimated=bool(item.get("volume_estimated")), kind=kind,
    )


def _order_key(row: PotentialRow) -> tuple:
    if row.visits > 0:
        return (0, -(row.visits / row.hours if row.hours > 0 else 0.0), -(row.volume or 0), row.key)
    return (1, 0.0, -(row.volume or 0), row.key)


def calculate(items: Iterable[Mapping[str, Any]], curve: Sequence[float], assumptions: Assumptions,
              overrides: Mapping[str, Any] | None = None) -> list[PotentialRow]:
    """Rijen uit samengevoegde items, gesorteerd op € per uur (aflopend), `rank` 1–3 voor de top 3."""
    overrides = overrides or {}
    result = [_row(item, curve, assumptions, clean_override(overrides.get(item["key"]))) for item in items]
    result.sort(key=_order_key)
    for index, row in enumerate(top3(result)):
        row.rank = index + 1
    return result


def rows(prt_rows: Iterable[Mapping[str, Any]], curve: Sequence[float], assumptions: Assumptions,
         overrides: Mapping[str, Any] | None = None) -> list[PotentialRow]:
    """Alleen PRT-rijen: `calculate(merge_prt(prt_rows), …)`."""
    return calculate(merge_prt(prt_rows), curve, assumptions, overrides)


def top3(items: Sequence[PotentialRow]) -> list[PotentialRow]:
    """De eerste drie rijen met winst (de lijst is al gesorteerd)."""
    return [row for row in items if row.visits > 0][:TOP_N]


def totals(items: Sequence[PotentialRow]) -> Totals:
    """Som over de rijen met winst; gemiddelde € per uur = totale waarde ÷ totale uren."""
    gaining = [row for row in items if row.visits > 0]
    hours = sum(row.hours for row in gaining)
    values = [row.value_eur for row in gaining if row.value_eur is not None]
    has_value = bool(gaining) and len(values) == len(gaining)
    value = round(sum(values), 2) if has_value else None
    return Totals(
        keywords=len(gaining),
        visits=sum(row.visits for row in gaining),
        leads=round(sum(row.leads for row in gaining), 2),
        value_eur=value,
        hours=round(hours, 2),
        avg_per_hour_eur=round(value / hours, 2) if value is not None and hours > 0 else None,
    )


def kpis(items: Sequence[PotentialRow]) -> Kpis:
    """De vier tegels: totaal potentieel, extra bezoek, extra aanvragen en de beste € per uur."""
    total = totals(items)
    best = next(iter(top3(items)), None)
    return Kpis(
        total_value_eur=total.value_eur,
        extra_visits=total.visits,
        extra_leads=total.leads,
        best_per_hour_eur=best.per_hour_eur if best is not None else None,
        best_keyword=best.keyword if best is not None else None,
    )


def example(items: Sequence[PotentialRow], assumptions: Assumptions) -> Example | None:
    """De som voor de bovenste rij met winst, met de CTR's die echt gebruikt zijn."""
    best = next(iter(top3(items)), None)
    if best is None:
        return None
    return Example(
        keyword=best.keyword, volume=best.volume or 0, position=best.position, target=best.target,
        ctr_now=best.ctr_now, ctr_target=best.ctr_target, visits=best.visits,
        visit_to_lead=assumptions.visit_to_lead, leads=best.leads,
        lead_to_client=assumptions.effective_lead_to_client, client_value_eur=assumptions.client_value_eur,
        value_eur=best.value_eur, hours=best.hours, per_hour_eur=best.per_hour_eur,
        business_model=assumptions.business_model,
    )


# --- per pagina ------------------------------------------------------------------------------


def page_key(url: str) -> tuple[str, str]:
    """(genormaliseerde sleutel, pad) van een URL: host zonder www en in kleine letters, pad zonder
    query, fragment en slash aan het eind. "https://www.Klant.nl/seo/?a=1" → ("klant.nl/seo", "/seo/")."""
    text = url.strip()
    split = urlsplit(text if "://" in text else f"http://{text}")
    host = (split.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = split.path or "/"
    normal = unquote(path).rstrip("/") or "/"
    return f"{host}{normal}", path


def pages(items: Sequence[PotentialRow]) -> list[PotentialPage]:
    """De groepen voor de weergave "Per pagina" uit de (gesorteerde) rijen."""
    groups: dict[str, PotentialPage] = {}
    members: dict[str, list[PotentialRow]] = {}
    for row in items:
        if row.kind == "new_page":
            key, page = f"new:{row.key}", PotentialPage(key=f"new:{row.key}", kind="new_page",
                                                         label=f"Nieuwe pagina · {row.keyword}")
        elif not row.url:
            key, page = f"none:{row.key}", PotentialPage(key=f"none:{row.key}", kind="no_page",
                                                         label=f"Geen pagina · {row.keyword}")
        else:
            key, path = page_key(row.url)
            page = PotentialPage(key=key, kind="page", url=row.url, path=path, label=path)
        groups.setdefault(key, page)
        members.setdefault(key, []).append(row)

    result: list[PotentialPage] = []
    for key, page in groups.items():
        group = members[key]
        gaining = [row for row in group if row.visits > 0]
        values = [row.value_eur for row in group]
        has_value = all(value is not None for value in values)
        value = round(sum(values), 2) if has_value else None
        hours = max(row.hours for row in (gaining or group))
        page.keys = [row.key for row in group]
        page.keyword_count = len(group)
        page.visits = sum(row.visits for row in group)
        page.leads = round(sum(row.leads for row in group), 2)
        page.value_eur = value
        page.hours = hours
        page.per_hour_eur = round(value / hours, 2) if value is not None and value > 0 and hours > 0 else None
        result.append(page)

    def order(page: PotentialPage) -> tuple:
        if page.visits > 0:
            return (0, -(page.visits / page.hours if page.hours > 0 else 0.0), -page.visits, page.key)
        return (1, 0.0, 0, page.key)

    result.sort(key=order)
    for index, page in enumerate(top3_pages(result)):
        page.rank = index + 1
    return result


def top3_pages(items: Sequence[PotentialPage]) -> list[PotentialPage]:
    """De eerste drie groepen met winst (de lijst is al gesorteerd)."""
    return [page for page in items if page.visits > 0][:TOP_N]

"""Rekenregels van het scherm Clusters (puur: geen database, geen netwerk).

Stappen, in de volgorde van de worker:
- `merge_keywords`: de gevolgde zoekwoorden (ProRankTracker) en de zoektermen uit Search Console
  (niet-merk, gewogen positie ≤ `GSC_MAX_POSITION`, de `GSC_LIMIT` met de meeste vertoningen)
  samengevoegd op `keyword_key`. Bij beide wint de PRT-positie/-URL; vertoningen en klikken
  komen uit Search Console.
- `own_pages`: de eigen pagina's (Search Console + PRT-URL's), hoogstens `MAX_PAGES` voor Claude.
- `cannibalization_candidates`: zoektermen waarop ≥ 2 eigen pagina's elk ≥
  `CANDIDATE_MIN_IMPRESSIONS` vertoningen hebben en de tweede ≥ `CANDIDATE_MIN_SHARE` van de
  eerste (hoogstens `MAX_CANDIDATES`, meeste vertoningen eerst).
- `build_raw`: van de zoekwoorden en de indeling op onderwerp (`ClusterGrouping`, van Claude of
  de terugval in `cluster_ai`) naar de ruwe run-uitkomst in `CustomerKeywordClusters.data`.
- `build_view`: van die ruwe data plus de keuzes van de specialist (`resolved`, `tasks`) naar de
  velden weeks/gsc_state/gsc_message/summary/clusters/issues van het API-contract. Opgeloste
  problemen tellen niet mee in statussen, tellingen en scores.

Regels:
- Cluster: één onderwerp uit de indeling; zoekwoorden zonder (geldig) cluster gaan naar "Overig"
  (altijd onderaan). `pages` = de doelpagina's van de zoekwoorden (meeste zoekwoorden eerst),
  `target_url` = de eerste daarvan; None = er is nog geen geschikte pagina.
- Kannibalisatie (kandidaten): met de weekdata per week de pagina met de meeste vertoningen; ≥ 2
  verschillende pagina's bovenaan = wisselen. Laat de weekdata één winnaar zien, dan blijft het
  een probleem op basis van de 90 dagen (de weken als context).
- Verkeerde pagina: het zoekwoord rankt met een eigen pagina ≠ zijn doelpagina (niet in Overig,
  niet zonder doelpagina en niet als het al kannibalisatie is).
- Score: punten per zoekwoord gewogen op volume, anders vertoningen, anders 1; min
  `ISSUE_PENALTY` per open probleem, 0–100.
"""
from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from app.features.customers.rankings import keyword_key as make_key
from app.features.customers.search_console_insights import brand_matcher
from app.features.keywords.services.theme_compute import normalize_url

REST_ID = "overig"
REST_NAME = "Overig"
# Search Console-zoektermen die meedoen naast de gevolgde zoekwoorden.
GSC_MAX_POSITION = 50
GSC_LIMIT = 150
# Pagina's die Claude als mogelijke doelpagina krijgt.
MAX_PAGES = 80
# Kannibalisatiekandidaten uit de 90 dagen.
CANDIDATE_MIN_IMPRESSIONS = 10
CANDIDATE_MIN_SHARE = 0.2
MAX_CANDIDATES = 30
# Een week telt pas als "bovenaan" voor een pagina vanaf zoveel vertoningen van die pagina
# (een enkele losse vertoning is ruis).
MIN_WEEK_IMPRESSIONS = 3
ISSUE_PENALTY = 10
# (hoogste positie, punten); geen positie = 0.
POSITION_POINTS: tuple[tuple[int, int], ...] = ((3, 100), (10, 70), (20, 40), (100, 15))
RAW_VERSION = 2

CANNIBALIZATION = "cannibalization"
WRONG_PAGE = "wrong_page"


# --- kleine hulpfuncties ----------------------------------------------------------------------


def slugify(text: str) -> str:
    """Kleine letters, alleen a-z/0-9, rest een streepje: "SEO bureau Utrecht" → "seo-bureau-utrecht"."""
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def short_url(url: str | None) -> str:
    """Het pad van een URL voor in een zin ("/seo"; de homepage is "/")."""
    text = (url or "").strip()
    if not text:
        return ""
    parts = urlsplit(text if "://" in text else f"https://{text}")
    path = parts.path.rstrip("/") or "/"
    return path + (f"?{parts.query}" if parts.query else "")


def issue_key(issue_type: str, keyword_key: str, urls: list[str | None]) -> str:
    """16 hex: sha1 van "type|keyword_key|" + de gesorteerde genormaliseerde URL's met "|"."""
    normalized = sorted({n for n in (normalize_url(u) for u in urls) if n})
    text = f"{issue_type}|{keyword_key}|" + "|".join(normalized)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def position_points(position: int | None) -> int:
    if position is None:
        return 0
    for limit, points in POSITION_POINTS:
        if position <= limit:
            return points
    return 0


def _volume(value: Any) -> int:
    return value if isinstance(value, int) and value > 0 else 0


def _weight(item: dict[str, Any]) -> int:
    """Gewicht van een zoekwoord: volume, anders vertoningen (90 dagen), anders 1."""
    return _volume(item.get("volume")) or _volume(item.get("impressions")) or 1


def _ordered(keywords: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Volume aflopend (onbekend achteraan), daarna vertoningen aflopend."""
    return sorted(keywords, key=lambda k: (k.get("volume") is None, -_volume(k.get("volume")),
                                           -_volume(k.get("impressions")), k["keyword_key"]))


# --- zoekwoorden: ProRankTracker + Search Console ---------------------------------------------


@dataclass
class _Query:
    keyword: str
    impressions: float = 0.0
    clicks: float = 0.0
    weighted: float = 0.0
    best: float | None = None
    page: str | None = None
    page_impressions: float = -1.0

    @property
    def position(self) -> float | None:
        if self.impressions > 0:
            return self.weighted / self.impressions
        return self.best


def aggregate_queries(rows: list[dict[str, Any]]) -> dict[str, _Query]:
    """query+page-rijen → per `keyword_key` de vertoningen, klikken, gewogen positie en de
    pagina met de meeste vertoningen."""
    out: dict[str, _Query] = {}
    for row in rows:
        keyword = " ".join(str(row.get("query") or "").split())
        key = make_key(keyword)
        if not key:
            continue
        impressions = float(row.get("impressions") or 0)
        position = float(row.get("position") or 0)
        entry = out.setdefault(key, _Query(keyword=keyword))
        entry.impressions += impressions
        entry.clicks += float(row.get("clicks") or 0)
        entry.weighted += position * impressions
        if position > 0 and (entry.best is None or position < entry.best):
            entry.best = position
        page = str(row.get("page") or "").strip()
        if page and impressions > entry.page_impressions:
            entry.page, entry.page_impressions = page, impressions
    return out


def _int(value: float) -> int:
    return int(round(value))


def merge_keywords(
    tracked: list[dict[str, Any]], gsc_rows: list[dict[str, Any]], *, name: Any, domain: Any
) -> list[dict[str, Any]]:
    """De zoekwoordenlijst: alle gevolgde zoekwoorden plus de niet-merkzoektermen uit Search
    Console (gewogen positie ≤ `GSC_MAX_POSITION`, de `GSC_LIMIT` met de meeste vertoningen).

    Elk zoekwoord: `{"keyword", "keyword_key", "volume", "impressions", "clicks", "position",
    "ranking_url", "tracked"}`. Gevolgd: zoekwoord, volume, positie en URL uit PRT, vertoningen
    en klikken uit Search Console (als die er zijn). Alleen Search Console: geen volume, positie
    afgerond en de pagina met de meeste vertoningen. Volume aflopend, daarna vertoningen.
    """
    queries = aggregate_queries(gsc_rows)
    out: dict[str, dict[str, Any]] = {}
    for item in tracked:
        key = item["keyword_key"]
        if key in out:
            continue
        query = queries.get(key)
        out[key] = {
            "keyword": item["keyword"], "keyword_key": key, "volume": item.get("volume"),
            "impressions": _int(query.impressions) if query else None,
            "clicks": _int(query.clicks) if query else None,
            "position": item.get("position"), "ranking_url": item.get("ranking_url"), "tracked": True,
        }

    query_rows = [{"keys": [q.keyword], "impressions": q.impressions} for q in queries.values()]
    is_brand, _strict = brand_matcher(name, domain, query_rows)
    plain: list[tuple[str, _Query, float]] = []
    for key, query in queries.items():
        position = query.position
        if key in out or position is None or position <= 0 or position > GSC_MAX_POSITION:
            continue
        if is_brand(query.keyword):
            continue
        plain.append((key, query, position))
    plain.sort(key=lambda entry: (-entry[1].impressions, entry[2], entry[0]))
    for key, query, position in plain[:GSC_LIMIT]:
        out[key] = {
            "keyword": query.keyword, "keyword_key": key, "volume": None,
            "impressions": _int(query.impressions), "clicks": _int(query.clicks),
            "position": max(1, _int(position)), "ranking_url": query.page, "tracked": False,
        }
    return _ordered(list(out.values()))


def own_pages(keywords: list[dict[str, Any]], gsc_rows: list[dict[str, Any]], limit: int = MAX_PAGES) -> list[str]:
    """De eigen pagina's (genormaliseerd ontdubbeld, in de schrijfwijze van de eerste bron):
    eerst de pagina's waarmee een zoekwoord uit de lijst nu rankt, daarna de rest; binnen elke
    groep de meeste vertoningen eerst. Hoogstens `limit`."""
    impressions: dict[str, float] = defaultdict(float)
    first: dict[str, str] = {}
    for row in gsc_rows:
        page = str(row.get("page") or "").strip()
        normalized = normalize_url(page)
        if not normalized:
            continue
        first.setdefault(normalized, page)
        impressions[normalized] += float(row.get("impressions") or 0)
    ranking: set[str] = set()
    for item in keywords:
        url = item.get("ranking_url")
        normalized = normalize_url(url)
        if not normalized:
            continue
        first.setdefault(normalized, str(url).strip())
        impressions.setdefault(normalized, 0.0)
        ranking.add(normalized)
    order = sorted(first, key=lambda n: (n not in ranking, -impressions[n], n))
    return [first[n] for n in order[:max(0, limit)]]


def cannibalization_candidates(
    gsc_rows: list[dict[str, Any]], keywords: list[dict[str, Any]], limit: int = MAX_CANDIDATES
) -> list[dict[str, Any]]:
    """Zoekwoorden uit de lijst waarop over de 90 dagen ≥ 2 eigen pagina's elk ≥
    `CANDIDATE_MIN_IMPRESSIONS` vertoningen hebben en de tweede ≥ `CANDIDATE_MIN_SHARE` van de
    eerste. Per kandidaat `{"keyword", "keyword_key", "impressions", "pages"}` met `pages` de
    pagina's die aan die drempels voldoen (`{"url", "impressions", "position"}`, meeste
    vertoningen eerst). Meeste vertoningen eerst, hoogstens `limit`."""
    names = {k["keyword_key"]: k["keyword"] for k in keywords}
    per_key: dict[str, dict[str, list]] = defaultdict(dict)
    totals: dict[str, float] = defaultdict(float)
    for row in gsc_rows:
        key = make_key(row.get("query"))
        if key not in names:
            continue
        page = str(row.get("page") or "").strip()
        normalized = normalize_url(page)
        if not normalized:
            continue
        impressions = float(row.get("impressions") or 0)
        position = float(row.get("position") or 0)
        entry = per_key[key].setdefault(normalized, [page, 0.0, 0.0])
        entry[1] += impressions
        entry[2] += position * impressions
        totals[key] += impressions
    out: list[dict[str, Any]] = []
    for key, pages in per_key.items():
        ranked = sorted(pages.values(), key=lambda p: (-p[1], p[0]))
        if not ranked:
            continue
        top = ranked[0][1]
        floor = max(CANDIDATE_MIN_IMPRESSIONS, CANDIDATE_MIN_SHARE * top)
        kept = [p for p in ranked if p[1] >= floor]
        if len(kept) < 2:
            continue
        out.append({"keyword": names[key], "keyword_key": key, "impressions": _int(totals[key]),
                    "pages": [{"url": url, "impressions": _int(imp),
                               "position": round(weighted / imp, 1) if imp > 0 else None}
                              for url, imp, weighted in kept]})
    out.sort(key=lambda c: (-c["impressions"], c["keyword_key"]))
    return out[:max(0, limit)]


# --- indeling op onderwerp --------------------------------------------------------------------


@dataclass
class ClusterDef:
    """Een cluster uit de indeling (Claude of de terugval)."""

    id: str  # intern nummer ("c1", "s1"); het cluster-id in de data is de slug van de naam
    name: str
    service: str | None = None  # dienstnaam uit het profiel, None = geen


@dataclass
class ClusterGrouping:
    """`assignment`: keyword_key → `ClusterDef.id` (ontbreekt = Overig). `targets`: keyword_key →
    doelpagina (URL); ontbreekt of None = er is nog geen geschikte pagina."""

    clusters: list[ClusterDef] = field(default_factory=list)
    assignment: dict[str, str] = field(default_factory=dict)
    targets: dict[str, str | None] = field(default_factory=dict)


def _unique_id(base: str, used: set[str]) -> str:
    base = base or "cluster"
    candidate, number = base, 2
    while candidate in used:
        candidate = f"{base}-{number}"
        number += 1
    used.add(candidate)
    return candidate


def _keyword_row(item: dict[str, Any], target: str | None) -> dict[str, Any]:
    return {"keyword": item["keyword"], "keyword_key": item["keyword_key"], "volume": item.get("volume"),
            "impressions": item.get("impressions"), "clicks": item.get("clicks"), "position": item.get("position"),
            "ranking_url": item.get("ranking_url"), "target_page": target, "tracked": bool(item.get("tracked"))}


def cluster_pages(rows: list[dict[str, Any]]) -> list[str]:
    """De doelpagina's van de zoekwoorden, ontdubbeld; meeste zoekwoorden eerst (gelijk: de
    volgorde van de zoekwoorden)."""
    counts: dict[str, int] = defaultdict(int)
    first: dict[str, str] = {}
    for row in rows:
        normalized = normalize_url(row.get("target_page"))
        if not normalized:
            continue
        first.setdefault(normalized, row["target_page"])
        counts[normalized] += 1
    order = list(first)
    return [first[n] for n in sorted(order, key=lambda n: (-counts[n], order.index(n)))]


def build_clusters(keywords: list[dict[str, Any]], grouping: ClusterGrouping) -> list[dict[str, Any]]:
    """Clusters (volume, daarna vertoningen aflopend) met "Overig" onderaan (alleen als het niet
    leeg is). Elk cluster: `{"id", "name", "service", "is_rest", "target_url", "pages",
    "keywords"}`; clusters zonder zoekwoorden vallen weg."""
    defs = {c.id: c for c in grouping.clusters}
    members: dict[str, list[dict[str, Any]]] = {c.id: [] for c in grouping.clusters}
    rest: list[dict[str, Any]] = []
    for item in _ordered(keywords):
        row = _keyword_row(item, grouping.targets.get(item["keyword_key"]))
        cluster_id = grouping.assignment.get(item["keyword_key"])
        (members[cluster_id] if cluster_id in members else rest).append(row)

    filled = [(defs[cid], rows) for cid, rows in members.items() if rows]
    filled.sort(key=lambda entry: (-sum(_volume(r["volume"]) for r in entry[1]),
                                   -sum(_volume(r["impressions"]) for r in entry[1]), entry[0].name.casefold()))
    used = {REST_ID}
    clusters: list[dict[str, Any]] = []
    for definition, rows in filled:
        pages = cluster_pages(rows)
        clusters.append({"id": _unique_id(slugify(definition.name), used), "name": definition.name,
                         "service": definition.service, "is_rest": False,
                         "target_url": pages[0] if pages else None, "pages": pages, "keywords": rows})
    if rest:
        pages = cluster_pages(rest)
        clusters.append({"id": REST_ID, "name": REST_NAME, "service": None, "is_rest": True,
                         "target_url": pages[0] if pages else None, "pages": pages, "keywords": rest})
    return clusters


# --- kannibalisatie ---------------------------------------------------------------------------


def _week_index(weeks: list[dict[str, Any]], day: str) -> int | None:
    try:
        value = date.fromisoformat(str(day)[:10])
    except ValueError:
        return None
    for index, week in enumerate(weeks):
        start = date.fromisoformat(week["start"])
        if start <= value <= start + timedelta(days=6):
            return index
    return None


def _weighted(parts: list[tuple[float, float]]) -> float | None:
    known = [(p, i) for p, i in parts if p > 0 and i > 0]
    total = sum(i for _, i in known)
    return sum(p * i for p, i in known) / total if total else None


def weekly_pages(rows: list[dict[str, Any]], weeks: list[dict[str, Any]]) -> tuple[
        list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """(per week de bovenste pagina, per pagina de totalen over de hele periode).

    Week: `{"week_key", "label", "url", "position", "impressions"}` (zonder data: url/position
    None, impressions 0). Pagina (genormaliseerd): `{"url", "impressions", "position"}`.
    """
    per_week: list[dict[str, list]] = [defaultdict(list) for _ in weeks]
    pages: dict[str, list[tuple[float, float]]] = defaultdict(list)
    first: dict[str, str] = {}
    for row in rows:
        normalized = normalize_url(row.get("page"))
        index = _week_index(weeks, row.get("date"))
        if not normalized or index is None:
            continue
        first.setdefault(normalized, str(row["page"]))
        part = (float(row.get("position") or 0), float(row.get("impressions") or 0))
        per_week[index][normalized].append(part)
        pages[normalized].append(part)
    out: list[dict[str, Any]] = []
    for week, cells in zip(weeks, per_week):
        top, top_impressions, top_position = None, 0.0, None
        for normalized, parts in cells.items():
            impressions = sum(i for _, i in parts)
            position = _weighted(parts)
            better = impressions > top_impressions or (
                impressions == top_impressions and impressions > 0 and position is not None
                and (top_position is None or position < top_position))
            if better:
                top, top_impressions, top_position = normalized, impressions, position
        out.append({"week_key": week["key"], "label": week["label"], "url": first[top] if top else None,
                    "position": round(top_position, 1) if top_position is not None else None,
                    "impressions": int(round(top_impressions))})
    totals = {n: {"url": first[n], "impressions": sum(i for _, i in parts), "position": _weighted(parts)}
              for n, parts in pages.items()}
    return out, totals


def cannibalization(rows: list[dict[str, Any]], weeks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """`{"weeks", "urls", "positions", "pages"}` als ≥ 2 verschillende pagina's minstens één week
    bovenaan stonden (met ≥ `MIN_WEEK_IMPRESSIONS`), anders None. `urls`/`positions`: de twee
    belangrijkste van die pagina's (meeste vertoningen over de periode eerst); `pages`: alle."""
    if not rows or not weeks:
        return None
    week_rows, totals = weekly_pages(rows, weeks)
    winners: list[str] = []
    for week in week_rows:
        normalized = normalize_url(week["url"])
        if normalized and week["impressions"] >= MIN_WEEK_IMPRESSIONS and normalized not in winners:
            winners.append(normalized)
    if len(winners) < 2:
        return None
    winners.sort(key=lambda n: (-totals[n]["impressions"], totals[n]["position"] or 999.0, n))
    top = winners[:2]
    return {
        "weeks": week_rows,
        "urls": [totals[n]["url"] for n in top],
        "positions": [int(round(totals[n]["position"])) if totals[n]["position"] is not None else None
                      for n in top],
        "pages": [totals[n]["url"] for n in winners],
    }


def candidate_cannibalization(candidate: dict[str, Any], rows: list[dict[str, Any]] | None,
                              weeks: list[dict[str, Any]]) -> dict[str, Any]:
    """Kannibalisatie van een kandidaat: wisselen de pagina's per week (`cannibalization`), dan
    dat (`alternating` True); anders op basis van de 90 dagen met de weken als context."""
    found = cannibalization(rows or [], weeks)
    if found is not None:
        return {**found, "alternating": True}
    pages = candidate.get("pages") or []
    return {
        "weeks": weekly_pages(rows or [], weeks)[0] if weeks else [],
        "urls": [p["url"] for p in pages[:2]],
        "positions": [int(round(p["position"])) if p.get("position") is not None else None for p in pages[:2]],
        "pages": [p["url"] for p in pages],
        "alternating": False,
    }


# --- vaste teksten ----------------------------------------------------------------------------


def _paths(urls: list[str]) -> str:
    names = [short_url(u) for u in urls]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " en " + names[-1]


def fallback_cannibalization(keyword: str, pages: list[str], *, alternating: bool = True) -> tuple[str, str]:
    title = f"{len(pages)} pagina’s concurreren om “{keyword}”"
    both = "beide" if len(pages) == 2 else "deze"
    if alternating:
        explanation = (f"Google wisselt tussen {_paths(pages)}. Daardoor bouwt geen van {both} pagina’s een "
                       f"stabiele positie op.")
    else:
        explanation = (f"Google toont voor dit zoekwoord meerdere eigen pagina’s: {_paths(pages)}. Daardoor "
                       f"bouwt geen van {both} pagina’s een stabiele positie op.")
    return title, explanation


def fallback_wrong_page(keyword: str, ranking: str, target: str, position: int | None) -> tuple[str, str]:
    title = f"Verkeerde pagina rankt op “{keyword}”"
    where = f" op positie {position}" if position is not None else ""
    explanation = (f"Google toont {short_url(ranking)}{where}, terwijl {short_url(target)} de doelpagina voor dit "
                   f"zoekwoord is. Daardoor versnippert de relevantie over twee pagina’s.")
    return title, explanation


# --- ruwe run-data ----------------------------------------------------------------------------


def build_issues(clusters: list[dict[str, Any]], candidates: dict[str, dict[str, Any]],
                 gsc_rows: dict[str, list[dict[str, Any]]], weeks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Problemen in de volgorde van de clusters en hun zoekwoorden; hoogstens één per zoekwoord
    (kannibalisatie gaat vóór verkeerde pagina)."""
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cluster in clusters:
        for item in cluster["keywords"]:
            key = item["keyword_key"]
            target, ranking = item.get("target_page"), item.get("ranking_url")
            candidate = candidates.get(key)
            if candidate is not None:
                found = candidate_cannibalization(candidate, gsc_rows.get(key), weeks)
                title, explanation = fallback_cannibalization(item["keyword"], found["pages"],
                                                              alternating=found["alternating"])
                issue = {"type": CANNIBALIZATION, "urls": found["urls"], "positions": found["positions"],
                         "pages": found["pages"], "weeks": found["weeks"], "alternating": found["alternating"]}
            else:
                if (cluster["is_rest"] or not target or not ranking or item.get("position") is None
                        or normalize_url(ranking) == normalize_url(target)):
                    continue
                title, explanation = fallback_wrong_page(item["keyword"], ranking, target, item.get("position"))
                issue = {"type": WRONG_PAGE, "urls": [ranking, target], "positions": None, "pages": [],
                         "weeks": [], "alternating": False}
            issue_id = issue_key(issue["type"], key, issue["urls"])
            if issue_id in seen:
                continue
            seen.add(issue_id)
            issues.append({"key": issue_id, "type": issue["type"], "cluster_id": cluster["id"],
                           "keyword": item["keyword"], "keyword_key": key, "title": title,
                           "explanation": explanation, "advice": None, "urls": issue["urls"],
                           "positions": issue["positions"], "pages": issue["pages"], "weeks": issue["weeks"],
                           "alternating": issue["alternating"], "target_page": target})
    return issues


def build_raw(
    keywords: list[dict[str, Any]],
    grouping: ClusterGrouping,
    *,
    weeks: list[dict[str, Any]],
    gsc_state: str,
    gsc_message: str | None = None,
    candidates: list[dict[str, Any]] | None = None,
    gsc_rows: dict[str, list[dict[str, Any]]] | None = None,
    ai_grouping: bool = False,
    prt_message: str | None = None,
) -> dict[str, Any]:
    """De ruwe run-uitkomst (kolom `data`).

    `keywords`: uit `merge_keywords`; `grouping`: de indeling (Claude of terugval); `weeks`:
    `cluster_collect.gsc_weeks()`; `candidates`: uit `cannibalization_candidates`; `gsc_rows`:
    de weekdata van die kandidaten (`GscResult.rows`). Bij `gsc_state != "ok"` zijn `weeks`,
    de kandidaten en de weekdata leeg (geen kannibalisatie).
    """
    gsc_ok = gsc_state == "ok"
    week_list = [{"key": w["key"], "label": w["label"], "start": w["start"]} for w in weeks] if gsc_ok else []
    clusters = build_clusters(keywords, grouping)
    by_key = {c["keyword_key"]: c for c in (candidates or [])} if gsc_ok else {}
    issues = build_issues(clusters, by_key, (gsc_rows or {}) if gsc_ok else {}, week_list)
    return {
        "version": RAW_VERSION,
        "keyword_count": len(keywords),
        "tracked_count": sum(1 for k in keywords if k.get("tracked")),
        "weeks": week_list,
        "gsc_state": gsc_state,
        "gsc_message": None if gsc_ok else gsc_message,
        "prt_message": prt_message,
        "clusters": clusters,
        "issues": issues,
        "ai_grouping": bool(ai_grouping),
        "ai_used": False,
    }


# --- weergave (API) ---------------------------------------------------------------------------


def cluster_score(keywords: list[dict[str, Any]], open_issues: int) -> int:
    """Punten gewogen op volume (anders vertoningen, anders 1), min `ISSUE_PENALTY` per open
    probleem, 0–100."""
    total_weight = 0
    total_points = 0
    for item in keywords:
        weight = _weight(item)
        total_weight += weight
        total_points += weight * position_points(item.get("position"))
    base = total_points / total_weight if total_weight else 0.0
    return max(0, min(100, int(round(base - ISSUE_PENALTY * open_issues))))


def empty_view() -> dict[str, Any]:
    return {"weeks": [], "gsc_state": None, "gsc_message": None,
            "summary": {"keyword_count": 0, "tracked_count": 0, "cluster_count": 0, "page_count": 0,
                        "cannibalization_count": 0, "wrong_page_count": 0, "skipped_keywords": []},
            "clusters": [], "issues": []}


def build_view(data: Any, resolved: list[str] | None, tasks: dict[str, str] | None) -> dict[str, Any]:
    """weeks/gsc_state/gsc_message/summary/clusters/issues van het API-contract.

    Data van een andere `RAW_VERSION` (een run van vóór de indeling op onderwerp) geeft een
    lege weergave: het scherm vraagt dan om opnieuw te berekenen. Opgeloste problemen
    (`resolved`) tellen niet mee: de status van het zoekwoord valt terug op no_ranking/ok,
    `issue_key` en `competing` zijn None, en ze tellen niet in de score en de tellingen.
    `tasks`: issue_key → id van de WorkItem-kaart.
    """
    if (not isinstance(data, dict) or data.get("version") != RAW_VERSION
            or not isinstance(data.get("clusters"), list)):
        return empty_view()
    done = {str(k) for k in (resolved or [])}
    task_ids = {str(k): str(v) for k, v in (tasks or {}).items() if v}
    issues = [i for i in data.get("issues") or [] if isinstance(i, dict) and i.get("key")]
    open_by_keyword: dict[tuple[str, str], dict[str, Any]] = {}
    for issue in issues:
        if issue["key"] not in done:
            open_by_keyword.setdefault((issue.get("cluster_id"), issue.get("keyword_key")), issue)

    clusters: list[dict[str, Any]] = []
    pages: set[str] = set()
    for cluster in data["clusters"]:
        rows: list[dict[str, Any]] = []
        open_count = 0
        for item in cluster.get("keywords") or []:
            issue = open_by_keyword.get((cluster.get("id"), item.get("keyword_key")))
            if issue is not None:
                open_count += 1
                status = issue["type"]
            else:
                status = "no_ranking" if item.get("position") is None else "ok"
            competing = None
            if issue is not None and issue["type"] == CANNIBALIZATION:
                competing = {"positions": list(issue.get("positions") or []), "urls": list(issue.get("urls") or [])}
            rows.append({"keyword": item.get("keyword"), "keyword_key": item.get("keyword_key"),
                         "volume": item.get("volume"), "impressions": item.get("impressions"),
                         "clicks": item.get("clicks"), "position": item.get("position"),
                         "ranking_url": item.get("ranking_url"), "target_page": item.get("target_page"),
                         "tracked": bool(item.get("tracked")), "status": status, "competing": competing,
                         "issue_key": issue["key"] if issue is not None else None})
        positions = [r["position"] for r in rows if r["position"] is not None]
        cluster_pages_list = [str(p) for p in cluster.get("pages") or [] if p]
        if not cluster.get("is_rest"):
            pages.update(n for n in (normalize_url(p) for p in cluster_pages_list) if n)
        clusters.append({
            "id": cluster.get("id"),
            "name": cluster.get("name"),
            "is_rest": bool(cluster.get("is_rest")),
            "target_url": cluster.get("target_url"),
            "pages": cluster_pages_list,
            "keyword_count": len(rows),
            "volume_total": sum(_volume(r["volume"]) for r in rows),
            "impressions_total": sum(_volume(r["impressions"]) for r in rows),
            "avg_position": round(sum(positions) / len(positions), 1) if positions else None,
            "score": cluster_score(rows, open_count),
            "open_issue_count": open_count,
            "keywords": rows,
        })

    view_issues = [{
        "key": issue["key"], "type": issue.get("type"), "cluster_id": issue.get("cluster_id"),
        "keyword": issue.get("keyword"), "title": issue.get("title"), "explanation": issue.get("explanation"),
        "advice": issue.get("advice"), "urls": list(issue.get("urls") or []),
        "weeks": copy.deepcopy(issue.get("weeks") or []) if issue.get("type") == CANNIBALIZATION else [],
        "resolved": issue["key"] in done, "task_id": task_ids.get(issue["key"]),
    } for issue in issues]
    open_issues = [i for i in view_issues if not i["resolved"]]
    keyword_count = sum(c["keyword_count"] for c in clusters)
    return {
        "weeks": copy.deepcopy(data.get("weeks") or []),
        "gsc_state": data.get("gsc_state"),
        "gsc_message": data.get("gsc_message"),
        "summary": {
            "keyword_count": int(data.get("keyword_count") or keyword_count),
            "tracked_count": int(data.get("tracked_count") or 0),
            "cluster_count": sum(1 for c in clusters if not c["is_rest"]),
            "page_count": len(pages),
            "cannibalization_count": sum(1 for i in open_issues if i["type"] == CANNIBALIZATION),
            "wrong_page_count": sum(1 for i in open_issues if i["type"] == WRONG_PAGE),
            "skipped_keywords": [],
        },
        "clusters": clusters,
        "issues": view_issues,
    }


__all__ = [
    "CANNIBALIZATION", "ISSUE_PENALTY", "MAX_CANDIDATES", "MAX_PAGES", "MIN_WEEK_IMPRESSIONS", "RAW_VERSION",
    "REST_ID", "REST_NAME", "WRONG_PAGE", "ClusterDef", "ClusterGrouping", "aggregate_queries", "build_clusters",
    "build_issues", "build_raw", "build_view", "candidate_cannibalization", "cannibalization",
    "cannibalization_candidates", "cluster_pages", "cluster_score", "empty_view", "fallback_cannibalization",
    "fallback_wrong_page", "issue_key", "merge_keywords", "own_pages", "position_points", "short_url", "slugify",
    "weekly_pages",
]

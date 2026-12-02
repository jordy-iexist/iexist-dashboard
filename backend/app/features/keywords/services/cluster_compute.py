"""Rekenregels van het scherm Clusters (puur: geen database, geen netwerk).

Twee stappen:
- `build_raw`: van de opgehaalde gegevens (gevolgde zoekwoorden, SERP's, Search Console-weekdata)
  naar de ruwe run-uitkomst die in `CustomerKeywordClusters.data` komt: clusters, problemen met
  vaste teksten (Claude kan ze daarna vervangen, zie `cluster_ai.apply_ai`), de SERP's voor
  hergebruik en de overgeslagen zoekwoorden.
- `build_view`: van die ruwe data plus de keuzes van de specialist (`resolved`, `tasks`) naar de
  velden weeks/gsc_state/gsc_message/summary/clusters/issues van het API-contract. Opgeloste
  problemen tellen niet mee in statussen, tellingen en scores.

Regels:
- Clusteren: zoekwoorden met een SERP, volume aflopend. Het eerste niet-ingedeelde zoekwoord is
  de kern; elk ander niet-ingedeeld zoekwoord met ≥ `SHARED_URL_THRESHOLD` gedeelde
  (genormaliseerde) top 10-URL's met de kern komt erbij. Clusters van één zoekwoord en
  zoekwoorden zonder SERP gaan in het restcluster "Losse zoekwoorden" (altijd onderaan).
- Doelpagina: de eigen URL (PRT) met het meeste volume in het cluster; geen ranking → None.
- Kannibalisatie: per week de pagina met de meeste vertoningen; ≥ 2 verschillende pagina's die
  minstens één week bovenaan stonden.
- Verkeerde pagina: het zoekwoord rankt met een andere eigen URL dan de doelpagina van zijn
  cluster (niet in het restcluster en niet als het al kannibalisatie is).
- Score: volume-gewogen punten per zoekwoord, min `ISSUE_PENALTY` per open probleem, 0–100.
"""
from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from app.features.keywords.services.theme_compute import normalize_url

SHARED_URL_THRESHOLD = 4
REST_ID = "losse-zoekwoorden"
REST_NAME = "Losse zoekwoorden"
# Een week telt pas als "bovenaan" voor een pagina vanaf zoveel vertoningen van die pagina
# (een enkele losse vertoning is ruis).
MIN_WEEK_IMPRESSIONS = 3
ISSUE_PENALTY = 10
# (hoogste positie, punten); geen positie = 0.
POSITION_POINTS: tuple[tuple[int, int], ...] = ((3, 100), (10, 70), (20, 40), (100, 15))
RAW_VERSION = 1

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


# --- clusteren --------------------------------------------------------------------------------


def _url_sets(keywords: list[dict[str, Any]], serps: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
    """keyword_key → genormaliseerde top 10-URL's, alleen voor zoekwoorden met een SERP."""
    out: dict[str, set[str]] = {}
    for item in keywords:
        entry = serps.get(item["keyword_key"])
        if not isinstance(entry, dict) or not isinstance(entry.get("urls"), list):
            continue
        out[item["keyword_key"]] = {n for n in (normalize_url(u) for u in entry["urls"]) if n}
    return out


def _ordered(keywords: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(keywords, key=lambda k: (k.get("volume") is None, -_volume(k.get("volume")), k["keyword_key"]))


def group_keywords(keywords: list[dict[str, Any]], serps: dict[str, dict[str, Any]]) -> tuple[
        list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """(clusters van ≥ 2 zoekwoorden met de kern voorop, losse zoekwoorden); beide volume aflopend."""
    url_sets = _url_sets(keywords, serps)
    ordered = _ordered(keywords)
    assigned: set[str] = set()
    groups: list[list[dict[str, Any]]] = []
    loose: list[dict[str, Any]] = []
    for core in ordered:
        key = core["keyword_key"]
        if key in assigned:
            continue
        assigned.add(key)
        core_urls = url_sets.get(key)
        if core_urls is None:
            loose.append(core)
            continue
        members = [core]
        for other in ordered:
            other_key = other["keyword_key"]
            if other_key in assigned or other_key not in url_sets:
                continue
            if len(core_urls & url_sets[other_key]) >= SHARED_URL_THRESHOLD:
                members.append(other)
                assigned.add(other_key)
        if len(members) >= 2:
            groups.append(members)
        else:
            loose.append(core)
    return groups, _ordered(loose)


def target_url(members: list[dict[str, Any]]) -> str | None:
    """De eigen rankende URL met het meeste volume; gelijk → meer zoekwoorden, dan de eerste."""
    totals: dict[str, list[int]] = {}
    first: dict[str, str] = {}
    for item in members:
        url = item.get("ranking_url")
        normalized = normalize_url(url) if item.get("position") is not None else None
        if not normalized:
            continue
        first.setdefault(normalized, url)
        total = totals.setdefault(normalized, [0, 0])
        total[0] += _volume(item.get("volume"))
        total[1] += 1
    if not totals:
        return None
    order = list(first)
    best = max(order, key=lambda n: (totals[n][0], totals[n][1], -order.index(n)))
    return first[best]


def _unique_id(base: str, used: set[str]) -> str:
    base = base or "cluster"
    candidate, number = base, 2
    while candidate in used:
        candidate = f"{base}-{number}"
        number += 1
    used.add(candidate)
    return candidate


def _keyword_row(item: dict[str, Any]) -> dict[str, Any]:
    return {"keyword": item["keyword"], "keyword_key": item["keyword_key"], "volume": item.get("volume"),
            "position": item.get("position"), "ranking_url": item.get("ranking_url")}


def build_clusters(keywords: list[dict[str, Any]], serps: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Clusters (volume aflopend) met het restcluster onderaan (alleen als het niet leeg is).

    Elk cluster: `{"id", "name", "core", "is_rest", "target_url", "keywords"}`; `name` is het
    kernzoekwoord (Claude kan dat later vervangen)."""
    groups, loose = group_keywords(keywords, serps)
    groups.sort(key=lambda g: (-sum(_volume(k.get("volume")) for k in g), g[0]["keyword_key"]))
    used = {REST_ID}
    clusters = [{
        "id": _unique_id(slugify(members[0]["keyword_key"]), used),
        "name": members[0]["keyword"],
        "core": members[0]["keyword"],
        "is_rest": False,
        "target_url": target_url(members),
        "keywords": [_keyword_row(k) for k in members],
    } for members in groups]
    if loose:
        clusters.append({"id": REST_ID, "name": REST_NAME, "core": None, "is_rest": True, "target_url": None,
                         "keywords": [_keyword_row(k) for k in loose]})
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


# --- vaste teksten ----------------------------------------------------------------------------


def _paths(urls: list[str]) -> str:
    names = [short_url(u) for u in urls]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " en " + names[-1]


def fallback_cannibalization(keyword: str, pages: list[str]) -> tuple[str, str]:
    title = f"{len(pages)} pagina’s concurreren om “{keyword}”"
    explanation = (f"Google wisselt tussen {_paths(pages)}. Daardoor bouwt geen van "
                   f"{'beide' if len(pages) == 2 else 'deze'} pagina’s een stabiele positie op.")
    return title, explanation


def fallback_wrong_page(keyword: str, ranking: str, target: str, position: int | None) -> tuple[str, str]:
    title = f"Verkeerde pagina rankt op “{keyword}”"
    where = f" op positie {position}" if position is not None else ""
    explanation = (f"Google toont {short_url(ranking)}{where}, terwijl {short_url(target)} de doelpagina van dit "
                   f"cluster is. Daardoor versnippert de relevantie over twee pagina’s.")
    return title, explanation


# --- ruwe run-data ----------------------------------------------------------------------------


def build_issues(clusters: list[dict[str, Any]], gsc_rows: dict[str, list[dict[str, Any]]],
                 weeks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Problemen in de volgorde van de clusters en hun zoekwoorden; hoogstens één per zoekwoord."""
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cluster in clusters:
        for item in cluster["keywords"]:
            key = item["keyword_key"]
            found = cannibalization(gsc_rows.get(key) or [], weeks)
            if found is not None:
                title, explanation = fallback_cannibalization(item["keyword"], found["pages"])
                issue = {"type": CANNIBALIZATION, "urls": found["urls"], "positions": found["positions"],
                         "pages": found["pages"], "weeks": found["weeks"]}
            else:
                target, ranking = cluster["target_url"], item.get("ranking_url")
                if (cluster["is_rest"] or not target or not ranking or item.get("position") is None
                        or normalize_url(ranking) == normalize_url(target)):
                    continue
                title, explanation = fallback_wrong_page(item["keyword"], ranking, target, item.get("position"))
                issue = {"type": WRONG_PAGE, "urls": [ranking, target], "positions": None, "pages": [],
                         "weeks": []}
            issue_id = issue_key(issue["type"], key, issue["urls"])
            if issue_id in seen:
                continue
            seen.add(issue_id)
            issues.append({"key": issue_id, "type": issue["type"], "cluster_id": cluster["id"],
                           "keyword": item["keyword"], "keyword_key": key, "title": title,
                           "explanation": explanation, "advice": None, "urls": issue["urls"],
                           "positions": issue["positions"], "pages": issue["pages"], "weeks": issue["weeks"]})
    return issues


def build_raw(
    keywords: list[dict[str, Any]],
    serps: dict[str, dict[str, Any]],
    *,
    weeks: list[dict[str, Any]],
    gsc_state: str,
    gsc_message: str | None = None,
    gsc_rows: dict[str, list[dict[str, Any]]] | None = None,
    skipped_keywords: list[str] | None = None,
) -> dict[str, Any]:
    """De ruwe run-uitkomst (kolom `data`).

    `keywords`: uit `cluster_collect.collect_tracked`; `serps`: `SerpResult.serps`; `weeks`:
    `cluster_collect.gsc_weeks()`; `gsc_rows`: `GscResult.rows`. Bij `gsc_state != "ok"` zijn
    `weeks` en de weekdata leeg (geen kannibalisatie).
    """
    gsc_ok = gsc_state == "ok"
    week_list = [{"key": w["key"], "label": w["label"], "start": w["start"]} for w in weeks] if gsc_ok else []
    clusters = build_clusters(keywords, serps)
    issues = build_issues(clusters, (gsc_rows or {}) if gsc_ok else {}, week_list)
    keys = {k["keyword_key"] for k in keywords}
    return {
        "version": RAW_VERSION,
        "keyword_count": len(keywords),
        "weeks": week_list,
        "gsc_state": gsc_state,
        "gsc_message": None if gsc_ok else gsc_message,
        "clusters": clusters,
        "issues": issues,
        "serps": {key: dict(entry) for key, entry in serps.items() if key in keys},
        "skipped_keywords": list(skipped_keywords or []),
        "ai_used": False,
    }


# --- weergave (API) ---------------------------------------------------------------------------


def cluster_score(keywords: list[dict[str, Any]], open_issues: int) -> int:
    """Volume-gewogen punten (zonder volume gewicht 1), min `ISSUE_PENALTY` per open probleem, 0–100."""
    total_weight = 0
    total_points = 0
    for item in keywords:
        weight = _volume(item.get("volume")) or 1
        total_weight += weight
        total_points += weight * position_points(item.get("position"))
    base = total_points / total_weight if total_weight else 0.0
    return max(0, min(100, int(round(base - ISSUE_PENALTY * open_issues))))


def empty_view() -> dict[str, Any]:
    return {"weeks": [], "gsc_state": None, "gsc_message": None,
            "summary": {"keyword_count": 0, "cluster_count": 0, "cannibalization_count": 0,
                        "wrong_page_count": 0, "skipped_keywords": []},
            "clusters": [], "issues": []}


def build_view(data: Any, resolved: list[str] | None, tasks: dict[str, str] | None) -> dict[str, Any]:
    """weeks/gsc_state/gsc_message/summary/clusters/issues van het API-contract.

    Opgeloste problemen (`resolved`) tellen niet mee: de status van het zoekwoord valt terug op
    no_ranking/ok, `issue_key` en `competing` zijn None, en ze tellen niet in de score en de
    tellingen. `tasks`: issue_key → id van de WorkItem-kaart.
    """
    if not isinstance(data, dict) or not isinstance(data.get("clusters"), list):
        return empty_view()
    done = {str(k) for k in (resolved or [])}
    task_ids = {str(k): str(v) for k, v in (tasks or {}).items() if v}
    issues = [i for i in data.get("issues") or [] if isinstance(i, dict) and i.get("key")]
    open_by_keyword: dict[tuple[str, str], dict[str, Any]] = {}
    for issue in issues:
        if issue["key"] not in done:
            open_by_keyword.setdefault((issue.get("cluster_id"), issue.get("keyword_key")), issue)

    clusters: list[dict[str, Any]] = []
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
                         "volume": item.get("volume"), "position": item.get("position"),
                         "ranking_url": item.get("ranking_url"), "status": status, "competing": competing,
                         "issue_key": issue["key"] if issue is not None else None})
        positions = [r["position"] for r in rows if r["position"] is not None]
        clusters.append({
            "id": cluster.get("id"),
            "name": cluster.get("name"),
            "is_rest": bool(cluster.get("is_rest")),
            "target_url": cluster.get("target_url"),
            "keyword_count": len(rows),
            "volume_total": sum(_volume(r["volume"]) for r in rows),
            "avg_position": round(sum(positions) / len(positions), 1) if positions else None,
            "score": cluster_score(rows, open_count),
            "open_issue_count": open_count,
            "shared_urls": SHARED_URL_THRESHOLD,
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
    return {
        "weeks": copy.deepcopy(data.get("weeks") or []),
        "gsc_state": data.get("gsc_state"),
        "gsc_message": data.get("gsc_message"),
        "summary": {
            "keyword_count": int(data.get("keyword_count") or sum(c["keyword_count"] for c in clusters)),
            "cluster_count": sum(1 for c in clusters if not c["is_rest"]),
            "cannibalization_count": sum(1 for i in open_issues if i["type"] == CANNIBALIZATION),
            "wrong_page_count": sum(1 for i in open_issues if i["type"] == WRONG_PAGE),
            "skipped_keywords": list(data.get("skipped_keywords") or []),
        },
        "clusters": clusters,
        "issues": view_issues,
    }


__all__ = [
    "ISSUE_PENALTY", "MIN_WEEK_IMPRESSIONS", "REST_ID", "REST_NAME", "SHARED_URL_THRESHOLD", "build_clusters",
    "build_issues", "build_raw", "build_view", "cannibalization", "cluster_score", "empty_view",
    "fallback_cannibalization", "fallback_wrong_page", "group_keywords", "issue_key", "position_points",
    "short_url", "slugify", "target_url", "weekly_pages",
]

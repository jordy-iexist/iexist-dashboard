"""Triage van actiepunten meenemen naar een nieuwe scan.

Elke scan maakt nieuwe issue-rijen. Zonder overdracht zou de status
(genegeerd / doorgezet) en de Monday-koppeling bij elke rescan verdwijnen, en
zou hetzelfde punt opnieuw naar Monday gaan.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Callable, Hashable, Iterable

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import LaunchScan, LaunchScanIssue

IssueKey = tuple[str, str]


def issue_key(issue_type: str, url: str | None) -> IssueKey:
    return (issue_type, url or "")


def previous_issue_rows(db: Session, scan: LaunchScan) -> list[LaunchScanIssue]:
    """Rijen met over te nemen triage (niet 'open', of met koppeling) uit de vorige voltooide
    scan van dezelfde klant en fase."""
    previous = (
        db.query(LaunchScan)
        .filter(
            LaunchScan.customer_website_id == scan.customer_website_id,
            LaunchScan.phase == scan.phase,
            LaunchScan.status == "completed",
            LaunchScan.id != scan.id,
        )
        .order_by(LaunchScan.created_at.desc())
        .first()
    )
    if previous is None:
        return []
    return (
        db.query(LaunchScanIssue)
        .filter(
            LaunchScanIssue.scan_id == previous.id,
            or_(LaunchScanIssue.status != "open", LaunchScanIssue.external_item_id.isnot(None)),
        )
        .all()
    )


def previous_issue_state(db: Session, scan: LaunchScan) -> dict[IssueKey, dict[str, Any]]:
    """Over te nemen velden per (issue_type, url) uit de vorige voltooide scan
    van dezelfde klant en fase."""
    return carried_state_from_rows(previous_issue_rows(db, scan))


def carried_state_from_rows(
    rows: Iterable[LaunchScanIssue], key: Callable[[LaunchScanIssue], Hashable] | None = None,
) -> dict[Any, dict[str, Any]]:
    """Over te nemen velden per (issue_type, url) uit bestaande issue-rijen (of per `key(row)`).

    Genegeerd blijft genegeerd; een punt met Monday-koppeling wordt 'doorgezet'
    (met de koppeling); al het andere (open, of opgelost zonder koppeling)
    levert niets op en begint dus weer als 'open'. Bij dubbele sleutels wint
    de eerste rij. Rijen hoeven niet vooraf gefilterd te zijn.
    """
    carried: dict[IssueKey, dict[str, Any]] = {}
    for row in rows:
        linked = bool(row.external_item_id)
        if row.status == "genegeerd":
            status = "genegeerd"
        elif linked:
            # Ook een eerder 'opgelost' punt dat terugkomt: het Monday-item bestaat al.
            status = "doorgezet"
        else:
            # 'opgelost' zonder koppeling maar opnieuw gevonden: weer open.
            continue
        carried.setdefault(key(row) if key else issue_key(row.issue_type, row.url), {
            "status": status,
            "external_provider": row.external_provider,
            "external_item_id": row.external_item_id,
            "external_url": row.external_url,
            "pushed_at": row.pushed_at,
        })
    return carried


def with_carried_state(
    issue: dict[str, Any], carried: dict[IssueKey, dict[str, Any]]
) -> dict[str, Any]:
    """Issue-velden voor een nieuwe rij, aangevuld met overgenomen triage."""
    state = carried.get(issue_key(issue["issue_type"], issue.get("url")))
    return {"status": "open", **issue, **(state or {})}


# Velden van een actiepunt die een regel levert (`issues._issue`); de rest is triage of koppeling.
_CONTENT_FIELDS = ("page_id", "category", "severity", "title", "description", "recommendation", "url", "details")


def replace_key(issue_type: str, url: str | None, title: str | None) -> tuple[str, str, str]:
    """Sleutel bij het vervangen: type + URL; een sitebreed punt (zonder URL) ook op zijn titel.

    Eén regel kan meerdere sitebrede punten van hetzelfde type geven (bijv. één per
    JavaScript-fout); op (type, URL) alleen zouden die samenvallen.
    """
    return (issue_type, url or "", "" if url else (title or ""))


def _row_key(row: LaunchScanIssue) -> tuple[str, str, str]:
    return replace_key(row.issue_type, row.url, row.title)


def _issue_replace_key(issue: dict[str, Any]) -> tuple[str, str, str]:
    return replace_key(issue["issue_type"], issue.get("url"), issue.get("title"))


def is_safe_to_remove(row: LaunchScanIssue) -> bool:
    """Een punt zonder triage: nog 'open' en niet doorgezet (geen koppeling). Zie `carried_state_from_rows`."""
    return row.status == "open" and not row.external_item_id


def replace_issues(
    db: Session,
    scan: LaunchScan,
    issue_types: Iterable[str],
    issues: list[dict[str, Any]],
    now: datetime,
    *,
    page_ids: Iterable[str] | None = None,
) -> dict[str, int]:
    """Vervang in `scan` de actiepunten van `issue_types` door `issues` (niet gecommit).

    Voor een taak die na de scan een deel van de actiepunten opnieuw bepaalt (de browsercontrole).
    Actiepunten van andere types blijven onaangeroerd. Elk punt in `issues` (van die types) wordt
    één rij, ook als er meerdere met dezelfde sleutel zijn.

    - Zelfde sleutel (`replace_key`) als een bestaand punt in deze scan: de rij blijft (id, prompt,
      koppeling) en krijgt de nieuwe inhoud; de status volgt `carried_state_from_rows`
      (genegeerd blijft genegeerd, met Monday-koppeling 'doorgezet', anders weer 'open').
    - Nieuw punt: triage uit de vorige voltooide scan (`previous_issue_rows`), zoals bij een rescan.
    - Verdwenen punt: vervalt; met Monday-koppeling blijft het staan als 'opgelost' (zoals de
      sitemap-monitor), anders raakt de koppeling zoek.

    Punten in `issues` van een type buiten `issue_types` worden overgeslagen. Geeft de tellingen
    {"kept", "added", "removed", "resolved"}.

    `page_ids` (de AI-beoordeling van gekozen pagina's): alleen punten van deze pagina's (`page_id`)
    worden vervangen, zowel de bestaande rijen als de nieuwe punten; punten van andere pagina's en
    sitebrede punten (zonder pagina) blijven onaangeroerd. None = alle punten van die types.
    """
    types = set(issue_types)
    pages = None if page_ids is None else set(page_ids)
    counts = {"kept": 0, "added": 0, "removed": 0, "resolved": 0}
    query = db.query(LaunchScanIssue).filter(LaunchScanIssue.scan_id == scan.id, LaunchScanIssue.issue_type.in_(types))
    if pages is not None:
        query = query.filter(LaunchScanIssue.page_id.in_(pages))
    old_rows = (
        query.order_by(LaunchScanIssue.created_at.asc(), LaunchScanIssue.id.asc()).all()
        if types and (pages is None or pages) else []
    )
    existing: dict[tuple[str, str, str], list[LaunchScanIssue]] = {}
    for row in old_rows:
        existing.setdefault(_row_key(row), []).append(row)
    previous: dict[Any, dict[str, Any]] | None = None

    for issue in issues:
        if issue.get("issue_type") not in types:
            continue
        if pages is not None and issue.get("page_id") not in pages:
            continue
        key = _issue_replace_key(issue)
        rows = existing.get(key)
        if rows:
            row = rows.pop(0)
            state = carried_state_from_rows([row], key=_row_key).get(key)
            values = {"status": "open", **issue, **(state or {})}
            for name in _CONTENT_FIELDS:
                setattr(row, name, values.get(name))
            row.status = values["status"]
            row.updated_at = now
            counts["kept"] += 1
            continue
        if previous is None:
            previous = carried_state_from_rows(
                [r for r in previous_issue_rows(db, scan) if r.issue_type in types], key=_row_key)
        db.add(LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=scan.id, created_at=now, updated_at=now,
            **{"status": "open", **issue, **(previous.get(key) or {})},
        ))
        counts["added"] += 1

    for rows in existing.values():
        for row in rows:
            if row.external_item_id:
                if row.status not in ("genegeerd", "opgelost"):
                    row.status = "opgelost"
                    row.updated_at = now
                counts["resolved"] += 1
            else:
                db.delete(row)
                counts["removed"] += 1
    db.flush()
    return counts


def remove_superseded(db: Session, scan: LaunchScan, pairs: set[tuple[str, str]]) -> int:
    """Haal opgeslagen punten (url, type) uit `pairs` weg die veilig weg kunnen (`is_safe_to_remove`).

    Voor `issues.superseded_pairs`: een specifiekere controle die later draait, laat zo een
    algemener punt van de scan vervallen. Punten met triage blijven staan. Niet gecommit.
    """
    if not pairs:
        return 0
    removed = 0
    for row in db.query(LaunchScanIssue).filter(
        LaunchScanIssue.scan_id == scan.id, LaunchScanIssue.issue_type.in_({t for _, t in pairs})
    ):
        if (row.url, row.issue_type) in pairs and is_safe_to_remove(row):
            db.delete(row)
            removed += 1
    db.flush()
    return removed

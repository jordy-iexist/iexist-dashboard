"""Overzicht "Wijzigingen": wat is er per pagina veranderd sinds de vorige voltooide scan.

Geen actiepunten: het overzicht wordt bij opvragen berekend uit de bewaarde pagina-rijen
van beide scans. Pure functies op pagina's (alles wat `url`, `path`, `title`, ... heeft,
dus ook een SimpleNamespace in tests), plus `previous_scan` en `build_changes` die de
scans uit de database halen. Fase 4 bewaart een samenvatting in `checklist["comparison"]`
(`changes_overview`).

Velden per pagina, met hun code uit de scanlijst (`FIELDS`). Title, meta description, H1,
canonical en woordaantal tellen alleen als de pagina in beide scans een HTML-antwoord 200
gaf; redirect en indexeerbaarheid alleen als beide scans een oordeel hebben (een status,
en geen 401/403/429/503: dan werd de scanner waarschijnlijk tegengehouden).
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from sqlalchemy.orm import Session, load_only

from app.db.models import LaunchScan, LaunchScanPage
from app.features.launch_checklist.services.discovery import DiscoveryResult, clean_url, url_key
from app.features.launch_checklist.services.issues import final_status
from app.features.launch_checklist.services.quarterly_compare import INCONCLUSIVE_STATUSES, is_crawled
from app.features.launch_checklist.services.scan_catalog import ENTRIES

# Vaste volgorde: zo staan ze in `summary.by_field` en in de wijzigingen per pagina.
FIELDS: list[tuple[str, str]] = [
    ("title", "O1.10"),
    ("meta_description", "O2.8"),
    ("h1", "O3.10"),
    ("canonical", "T5.6"),
    ("redirect_target", "T12.5"),
    ("indexable", "T15.4"),
    ("word_count", "C2.2"),
]
FIELD_CODES = dict(FIELDS)
SITE_CODES = {"robots_txt": "T13.4", "sitemap_urls": "S3.4"}
# Filter `field` van het endpoint: een veld, of alleen nieuwe / verdwenen pagina's.
PAGE_KINDS = ("new", "removed")

# Kortere labels waar de tekst uit de catalogus niet als kop werkt.
_LABEL_OVERRIDES = {
    "O3.10": "H1 gewijzigd",
    "T15.4": "Indexeerbaarheid gewijzigd",
}
# Woordaantal: pas een wijziging bij minstens 20% én minstens 50 woorden verschil.
WORD_COUNT_MIN_PCT = 0.20
WORD_COUNT_MIN_WORDS = 50
MAX_ROBOTS_LINES = 40
ROBOTS_MAX_CHARS = 100_000
# robots.txt met deze status (of een HTML-pagina met 200) betekent: er is geen robots.txt.
_ROBOTS_ABSENT_STATUSES = {200, 404, 410}

_KIND_ORDER = {"changed": 0, "new": 1, "removed": 2}
# Kolommen die de vergelijking nodig heeft (de rest van de rij is groot: JSON-LD, links, ...).
_PAGE_COLUMNS = (
    LaunchScanPage.url, LaunchScanPage.path, LaunchScanPage.status_code, LaunchScanPage.final_url,
    LaunchScanPage.redirect_chain, LaunchScanPage.content_type, LaunchScanPage.indexable,
    LaunchScanPage.indexability_reason, LaunchScanPage.title, LaunchScanPage.meta_description,
    LaunchScanPage.h1, LaunchScanPage.canonical, LaunchScanPage.word_count,
    LaunchScanPage.main_word_count, LaunchScanPage.ahrefs,
)


def field_label(code: str) -> str:
    """Label uit de catalogus, zonder "tussen runs" (het overzicht gaat altijd over twee scans)."""
    if code in _LABEL_OVERRIDES:
        return _LABEL_OVERRIDES[code]
    entry = ENTRIES.get(code)
    label = entry.label if entry else code
    return re.sub(r"\s+tussen runs\b", "", label).strip()


# --- velden per pagina -------------------------------------------------------------

def _text(value: Any) -> str | None:
    """Tekst genormaliseerd op witruimte; leeg = None."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def _first_h1(value: Any) -> str | None:
    if isinstance(value, list):
        return next((t for t in (_text(v) for v in value) if t), None)
    return _text(value)


def _is_redirect(page: Any) -> bool:
    return bool(getattr(page, "redirect_chain", None))


def _is_ok_html(page: Any) -> bool:
    return (
        getattr(page, "status_code", None) == 200
        and not _is_redirect(page)
        and "html" in (getattr(page, "content_type", None) or "").lower()
    )


def _has_verdict(page: Any) -> bool:
    """Een status die iets zegt: opgehaald, en niet (waarschijnlijk) tegengehouden."""
    status = final_status(page)
    return getattr(page, "status_code", None) is not None and status not in INCONCLUSIVE_STATUSES


def _canonical_key(page: Any) -> str | None:
    raw = _text(getattr(page, "canonical", None))
    if not raw:
        return None
    absolute = clean_url(raw, getattr(page, "final_url", None) or page.url)
    return url_key(absolute) if absolute else raw


def _redirect_target(page: Any) -> str | None:
    if not _is_redirect(page):
        return None
    return getattr(page, "final_url", None) or None


def _word_counts(old: Any, new: Any) -> tuple[int | None, int | None]:
    """Hoofdinhoud als beide scans die hebben, anders het hele woordaantal."""
    old_main, new_main = getattr(old, "main_word_count", None), getattr(new, "main_word_count", None)
    if old_main is not None and new_main is not None:
        return old_main, new_main
    return getattr(old, "word_count", None), getattr(new, "word_count", None)


def word_count_changed(old: int | None, new: int | None) -> bool:
    if old is None or new is None:
        return False
    diff = abs(new - old)
    return diff >= WORD_COUNT_MIN_WORDS and diff >= WORD_COUNT_MIN_PCT * old


def _change(field: str, old: Any, new: Any, **extra: Any) -> dict[str, Any]:
    code = FIELD_CODES[field]
    return {"field": field, "code": code, "label": field_label(code), "old": old, "new": new, **extra}


def compare_page(old: Any, new: Any) -> list[dict[str, Any]]:
    """Wijzigingen van één pagina die in beide scans staat, in de volgorde van `FIELDS`."""
    changes: list[dict[str, Any]] = []
    if _is_ok_html(old) and _is_ok_html(new):
        for field in ("title", "meta_description"):
            before, after = _text(getattr(old, field, None)), _text(getattr(new, field, None))
            if before != after:
                changes.append(_change(field, before, after))
        before, after = _first_h1(getattr(old, "h1", None)), _first_h1(getattr(new, "h1", None))
        if before != after:
            changes.append(_change("h1", before, after))
        if _canonical_key(old) != _canonical_key(new):
            changes.append(_change(
                "canonical", _text(getattr(old, "canonical", None)), _text(getattr(new, "canonical", None))
            ))

    if _has_verdict(old) and _has_verdict(new):
        before, after = _redirect_target(old), _redirect_target(new)
        if (url_key(before) if before else None) != (url_key(after) if after else None):
            changes.append(_change("redirect_target", before, after))
        before_idx, after_idx = getattr(old, "indexable", None), getattr(new, "indexable", None)
        if before_idx is not None and after_idx is not None and before_idx != after_idx:
            changes.append(_change(
                "indexable", bool(before_idx), bool(after_idx),
                reason=getattr(new, "indexability_reason", None) or None,
            ))

    if _is_ok_html(old) and _is_ok_html(new):
        before_words, after_words = _word_counts(old, new)
        if word_count_changed(before_words, after_words):
            changes.append(_change("word_count", before_words, after_words))
    return changes


def compare_scan_pages(old_pages: Iterable[Any], new_pages: Iterable[Any]) -> list[dict[str, Any]]:
    """Alle pagina's met een wijziging, nieuw of verdwenen (gekoppeld op `url_key`).

    Pagina's die alleen Ahrefs kende (niet gecrawld) tellen niet als nieuw of verdwenen:
    dat hangt af van wat Ahrefs toevallig levert. Volgorde: eerst `changed` (meeste
    wijzigingen eerst), dan `new`, dan `removed`; daarbinnen op pad.
    """
    old = {url_key(p.url): p for p in old_pages}
    new = {url_key(p.url): p for p in new_pages}
    rows: list[dict[str, Any]] = []
    for key, page in new.items():
        before = old.get(key)
        if before is None:
            if is_crawled(page):
                rows.append(_row(page, "new", []))
            continue
        changes = compare_page(before, page)
        if changes:
            rows.append(_row(page, "changed", changes))
    for key, page in old.items():
        if key not in new and is_crawled(page):
            rows.append(_row(page, "removed", []))
    rows.sort(key=lambda r: (_KIND_ORDER[r["kind"]], -len(r["changes"]), r["path"], r["url"]))
    return rows


def _row(page: Any, kind: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
    return {"url": page.url, "path": getattr(page, "path", None) or "/", "kind": kind, "changes": changes}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Tellingen voor de kop: pagina's per soort en per veld (alle velden, ook met 0)."""
    counts = {field: 0 for field, _ in FIELDS}
    for row in rows:
        for change in row["changes"]:
            counts[change["field"]] += 1
    return {
        "pages_changed": len([r for r in rows if r["kind"] == "changed"]),
        "pages_new": len([r for r in rows if r["kind"] == "new"]),
        "pages_removed": len([r for r in rows if r["kind"] == "removed"]),
        "by_field": [
            {"field": field, "code": code, "label": field_label(code), "count": counts[field]}
            for field, code in FIELDS
        ],
    }


def filter_rows(rows: list[dict[str, Any]], field: str | None) -> list[dict[str, Any]]:
    """`field`: een veld uit `FIELDS` (pagina's met die wijziging) of "new" / "removed"."""
    if not field:
        return rows
    if field in PAGE_KINDS:
        return [r for r in rows if r["kind"] == field]
    return [r for r in rows if any(c["field"] == field for c in r["changes"])]


# --- sitebreed ---------------------------------------------------------------------

def _robots_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def compare_robots(old: str | None, new: str | None) -> dict[str, Any] | None:
    """robots.txt (T13.4): gewijzigd, met toegevoegde en verwijderde regels. None als een van beide ontbreekt."""
    if old is None or new is None:
        return None
    before, after = _robots_lines(old), _robots_lines(new)
    before_set, after_set = set(before), set(after)
    added = list(dict.fromkeys(line for line in after if line not in before_set))
    removed = list(dict.fromkeys(line for line in before if line not in after_set))
    code = SITE_CODES["robots_txt"]
    return {
        "field": "robots_txt",
        "code": code,
        "label": field_label(code),
        # Ook alleen een andere volgorde van regels telt als wijziging.
        "changed": before != after,
        "added": added[:MAX_ROBOTS_LINES],
        "removed": removed[:MAX_ROBOTS_LINES],
    }


def compare_sitemap_count(old: int | None, new: int | None) -> dict[str, Any] | None:
    """Aantal sitemap-URL's (S3.4): oud, nieuw en het verschil. None als een van beide ontbreekt."""
    if old is None or new is None:
        return None
    code = SITE_CODES["sitemap_urls"]
    return {
        "field": "sitemap_urls",
        "code": code,
        "label": field_label(code),
        "changed": old != new,
        "old": old,
        "new": new,
        "diff": new - old,
    }


def site_changes(previous: Any, scan: Any) -> list[dict[str, Any]]:
    """Sitebrede punten waarvoor beide scans een waarde hebben."""
    items = [
        compare_robots(getattr(previous, "robots_txt", None), getattr(scan, "robots_txt", None)),
        compare_sitemap_count(getattr(previous, "sitemap_url_count", None), getattr(scan, "sitemap_url_count", None)),
    ]
    return [item for item in items if item is not None]


def discovery_fields(discovery: DiscoveryResult) -> dict[str, Any]:
    """`robots_txt` en `sitemap_url_count` voor de scan-rij, uit het resultaat van de discovery.

    robots.txt: de inhoud (afgekapt), "" als er aantoonbaar geen robots.txt is (404/410, of
    een HTML-pagina), anders None (niet op te halen). Sitemap-URL's: alle unieke URL's op het
    eigen domein, ook boven het maximum van de scan; None als geen sitemap te lezen was maar
    er wel een expliciet aangewezen sitemap mislukte (waarschijnlijk tegengehouden).
    """
    if discovery.robots_txt is not None:
        robots: str | None = discovery.robots_txt[:ROBOTS_MAX_CHARS]
    elif discovery.robots_status in _ROBOTS_ABSENT_STATUSES:
        robots = ""
    else:
        robots = None
    if discovery.sitemaps:
        count: int | None = len(discovery.urls) + discovery.skipped_due_to_limit
    else:
        count = None if discovery.failed_sitemaps else 0
    return {"robots_txt": robots, "sitemap_url_count": count}


# --- database ----------------------------------------------------------------------

def previous_scan(db: Session, scan: LaunchScan) -> LaunchScan | None:
    """De meest recente voltooide scan van dezelfde klant en fase, ouder dan deze scan."""
    return (
        db.query(LaunchScan)
        .filter(
            LaunchScan.customer_website_id == scan.customer_website_id,
            LaunchScan.phase == scan.phase,
            LaunchScan.status == "completed",
            LaunchScan.id != scan.id,
            LaunchScan.created_at < scan.created_at,
        )
        .order_by(LaunchScan.created_at.desc())
        .first()
    )


def load_pages(db: Session, scan_id: str) -> list[LaunchScanPage]:
    return (
        db.query(LaunchScanPage)
        .options(load_only(*_PAGE_COLUMNS))
        .filter(LaunchScanPage.scan_id == scan_id)
        .all()
    )


def changes_overview(previous: Any, scan: Any, old_pages: list[Any], new_pages: list[Any]) -> dict[str, Any]:
    """Samenvatting en sitebrede punten (zonder de lijst per pagina); fase 4 bewaart dit."""
    return {
        "summary": summarize(compare_scan_pages(old_pages, new_pages)),
        "site": site_changes(previous, scan),
    }


def build_changes(
    db: Session, scan: LaunchScan, *, field: str | None = None, limit: int = 100, offset: int = 0
) -> dict[str, Any]:
    """Antwoord van `GET /scans/{id}/changes`; `field` filtert alleen `pages` en `total`."""
    previous = previous_scan(db, scan)
    if previous is None:
        return {"previous_scan": None, "summary": summarize([]), "site": [], "total": 0, "pages": []}
    old_pages = load_pages(db, previous.id)
    rows = compare_scan_pages(old_pages, load_pages(db, scan.id))
    selected = filter_rows(rows, field)
    return {
        "previous_scan": {
            "id": previous.id,
            "completed_at": previous.completed_at,
            "pages": len(old_pages),
        },
        "summary": summarize(rows),
        "site": site_changes(previous, scan),
        "total": len(selected),
        "pages": selected[offset: offset + limit],
    }

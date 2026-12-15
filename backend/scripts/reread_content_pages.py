"""Pagina's van fase 3 (Contentcreatie) opnieuw uitlezen na een wijziging in `extract_content`.

Aanleiding: herhaalde blokken (reviews, cases, sliders) worden sinds kort herkend
(`content_extract.REPEATED_ITEM_CLASSES`). Hun koppen tellen niet meer mee in `headings` en ze
worden in Verbeteren één blok in plaats van tientallen secties. Pagina's die vóór die wijziging
gescand zijn, hebben nog de oude uitlezing; dit script haalt ze opnieuw op en leest ze opnieuw uit.

Per klant de nieuwste voltooide fase 3-scan (of alleen `--customer` / `--page-id`). Elke pagina
wordt opnieuw opgehaald met dezelfde code als de content-scan (`content_scan._fetch_content`:
zelfde client, headers, time-outs en SSRF-controle) en opnieuw uitgelezen met `extract_content`.
Alleen de uitgelezen tekstvelden worden bijgewerkt, en alleen als er iets veranderd is:
`headings`, `body_text`, `first_paragraph` en `word_count`. AI-resultaten, voorstellen,
focuszoekwoorden, actiepunten, checks, links, afbeeldingen en signalen blijven zoals ze zijn.

Let op: secties na een herkend blok krijgen een ander volgnummer in hun sleutel. Een voorstel uit
Verbeteren voor zo'n sectie blijft bestaan (ook in Aanpassingen), maar staat in Verbeteren niet
meer bij een sectie. Het script meldt hoeveel voorstellen dat per pagina zijn.

──────────────────────────────────────────────────────────────────────────────
LOKAAL (vanuit de projectmap, in de draaiende `api`-container)
──────────────────────────────────────────────────────────────────────────────
De code zit in het image: draai dit pas als de `api`-container met de nieuwe `extract_content`
gebouwd is. Zonder rebuild kan het ook in een wegwerpcontainer met de code van schijf (vanuit
backend/):
  docker run --rm --network iexist-dashboard_default -v "$PWD":/app -w /app -e PYTHONPATH=/app \
    --env-file .env --entrypoint python iexist-dashboard-api:latest \
    scripts/reread_content_pages.py --dry-run

  # Droogloop: per pagina koppen en secties voor → na, er wordt niets opgeslagen
  docker compose exec api python scripts/reread_content_pages.py --dry-run

  # Eén pagina of één klant
  docker compose exec api python scripts/reread_content_pages.py --dry-run --page-id <id>
  docker compose exec api python scripts/reread_content_pages.py --customer <klant-id>

  # Alles opnieuw uitlezen
  docker compose exec api python scripts/reread_content_pages.py

Op de server hetzelfde in de `api`-container van de productie-compose (eerst --dry-run).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# Zorg dat het 'app'-package importeerbaar is, ongeacht vanuit welke map het script start.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings  # noqa: E402
from app.db.models import LaunchContentPage, LaunchScan  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.features.launch_checklist.services.checklist_view import latest_completed_scan  # noqa: E402
from app.features.launch_checklist.services.discovery import root_domain_of  # noqa: E402
from app.features.launch_checklist.services.page_rewrite import latest_by_key, section_suggestions  # noqa: E402
from app.features.launch_checklist.services.page_sections import BLOCK_KIND, split_sections  # noqa: E402
from app.features.launch_checklist.worker.content_scan import _fetch_content  # noqa: E402

# De velden die `extract_content` vult en die door het herkennen van herhaalde blokken veranderen.
FIELDS = ("headings", "body_text", "first_paragraph", "word_count")


def _section_counts(body_text: str | None) -> tuple[int, int]:
    """(secties die herschreven kunnen worden, blokken)."""
    sections = split_sections(body_text)
    blocks = sum(1 for s in sections if s.kind == BLOCK_KIND)
    return len(sections) - blocks, blocks


def _scans(db: Any, customer_id: str | None, page_id: str | None) -> list[tuple[LaunchScan, list[LaunchContentPage]]]:
    if page_id:
        page = db.get(LaunchContentPage, page_id)
        scan = db.get(LaunchScan, page.scan_id) if page is not None else None
        if page is None or scan is None or scan.phase != 3:
            raise SystemExit(f"Fase 3-pagina {page_id} niet gevonden.")
        latest = latest_completed_scan(db, scan.customer_website_id, 3)
        if latest is None or latest.id != scan.id:
            print(f"Let op: pagina {page_id} hoort niet bij de nieuwste voltooide fase 3-scan van de klant.")
        return [(scan, [page])]
    if customer_id:
        customer_ids = [customer_id]
    else:
        customer_ids = [
            row[0] for row in db.query(LaunchScan.customer_website_id)
            .filter(LaunchScan.phase == 3, LaunchScan.status == "completed").distinct()
        ]
    out: list[tuple[LaunchScan, list[LaunchContentPage]]] = []
    for cid in customer_ids:
        scan = latest_completed_scan(db, cid, 3)
        if scan is None:
            continue
        pages = (
            db.query(LaunchContentPage).filter(LaunchContentPage.scan_id == scan.id)
            .order_by(LaunchContentPage.path).all()
        )
        out.append((scan, pages))
    return out


def _orphaned_suggestions(db: Any, page: LaunchContentPage, body_text: str | None) -> int:
    """Voorstellen uit Verbeteren waarvan de sectiesleutel met de nieuwe tekst niet meer bestaat."""
    keys = {s.key for s in split_sections(body_text)}
    latest = latest_by_key(section_suggestions(db, page.scan_id, page.id))
    return sum(1 for key in latest if not key.startswith("new-") and key not in keys)


def reread(*, customer_id: str | None, page_id: str | None, dry_run: bool) -> dict[str, int]:
    totals = {"pages": 0, "changed": 0, "unchanged": 0, "failed": 0}
    with SessionLocal() as db:
        for scan, pages in _scans(db, customer_id, page_id):
            if not pages:
                continue
            print(f"\nScan {scan.id} ({scan.base_url}): {len(pages)} pagina's")
            root_domain = root_domain_of(scan.base_url) or urlparse(scan.base_url).netloc
            targets = [{"id": p.id, "url": p.url} for p in pages]
            fetched = asyncio.run(_fetch_content(
                targets, root_domain, settings.launch_scan_http_concurrency, lambda _done: True))
            for page in pages:
                totals["pages"] += 1
                fresh = fetched.get(page.id)
                if fresh is None:
                    totals["failed"] += 1
                    print(f"  {page.path}: niet opgehaald, overgeslagen")
                    continue
                changes = {f: fresh[f] for f in FIELDS if getattr(page, f) != fresh[f]}
                before_sections, before_blocks = _section_counts(page.body_text)
                after_sections, after_blocks = _section_counts(fresh["body_text"])
                line = (
                    f"  {page.path}: koppen {len(page.headings or [])} → {len(fresh['headings'] or [])}, "
                    f"secties {before_sections} → {after_sections}"
                    f" (+{after_blocks} blok{'ken' if after_blocks != 1 else ''} herhaalde items"
                    f"{'' if not before_blocks else f', was {before_blocks}'}), "
                    f"woorden {page.word_count or 0} → {fresh['word_count'] or 0}"
                )
                if not changes:
                    totals["unchanged"] += 1
                    print(line + " · ongewijzigd")
                    continue
                totals["changed"] += 1
                orphaned = _orphaned_suggestions(db, page, fresh["body_text"])
                note = f" · {orphaned} voorstel(len) uit Verbeteren zonder sectie" if orphaned else ""
                print(line + f" · {'zou bijwerken' if dry_run else 'bijgewerkt'}: {', '.join(changes)}{note}")
                if not dry_run:
                    for field, value in changes.items():
                        setattr(page, field, value)
                    db.commit()
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--customer", help="Alleen deze klant (customer_websites.id).")
    parser.add_argument("--page-id", help="Alleen deze pagina (launch_content_pages.id).")
    parser.add_argument("--dry-run", action="store_true", help="Alleen tonen wat er verandert, niets opslaan.")
    args = parser.parse_args()
    totals = reread(customer_id=args.customer, page_id=args.page_id, dry_run=args.dry_run)
    verb = "zou bijwerken" if args.dry_run else "bijgewerkt"
    print(f"\n{totals['pages']} pagina's: {totals['changed']} {verb}, {totals['unchanged']} ongewijzigd, "
          f"{totals['failed']} niet opgehaald.")


if __name__ == "__main__":
    main()

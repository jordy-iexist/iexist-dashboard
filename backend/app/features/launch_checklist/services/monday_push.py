"""Actiepunten en checklistpunten doorzetten naar Monday.

Per klant één bord in de Monday-map (settings.monday_folder_name), met een
groep per fase. Doorzetten is eenrichtingsverkeer en idempotent: een punt dat
al een Monday-item heeft wordt overgeslagen. Een fase-2 checklistpunt en het
bijbehorende `geo_<key>`-actiepunt delen één Monday-item.

Actiepunten per pagina (fase 1, 3 en 4) worden op onderwerp gegroepeerd: per
issue_type één hoofditem (bijv. "Meta description ontbreekt"), met elk
actiepunt als subitem. Een subitem heet naar de volledige URL van de pagina;
de titel van het actiepunt staat bovenaan zijn toelichting. Sitebrede punten
en fase-2 punten blijven losse items, met de titel als naam. Bij fase-3
actiepunten gaan de AI-voorstellen voor die pagina mee in de toelichting.

Fase-4 checklistpunten horen bij een ronde (kwartaal): elke ronde krijgt eigen
items, met de ronde in de naam.

Een checklistpunt van fase 3 of 4 is één Monday-item met de pagina's waar het
speelt in de toelichting (gecapt, met het totaal); de status hoort bij het punt,
niet bij de pagina. De actiepunten per pagina van dat punt krijgen de koppeling
naar dat item (zie _link_page_issues).

De livegangchecklist (oplevering van een nieuwe website, scans met phase = 5)
heeft een eigen groep op hetzelfde bord. Die scan levert geen actiepunten op,
alleen checklistpunten; de bevindingen staan in het automatische resultaat.

De sitemap-monitor (scans met phase = 6) heeft ook een eigen groep. Zijn
actiepunten per pagina worden net als in fase 1 op onderwerp gegroepeerd, met
eigen hoofditems in de monitorgroep. Die groep wordt pas aangemaakt bij het
eerste monitor-actiepunt dat wordt doorgezet, onder de livegangsgroep; klanten
zonder monitorpunten krijgen hem niet op hun bord.
"""
from __future__ import annotations

import html
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import (
    CustomerWebsite,
    LaunchChecklistState,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchMondayTopic,
    LaunchScan,
    LaunchScanIssue,
)
from app.features.launch_checklist.services.checklist_view import (
    latest_completed_geo,
    latest_completed_scan,
    latest_content_scan,
    latest_golive_scan,
    latest_quarterly_scan,
    merged_checklist,
    merged_content_checklist,
    merged_golive_checklist,
    merged_quarterly_checklist,
)
from app.features.launch_checklist.services.content_rebuild import effective_value
from app.features.launch_checklist.services.geo_checklist import ITEMS
from app.features.launch_checklist.services.golive_checklist import MONITOR_PHASE
from app.features.launch_checklist.services.golive_checklist import PHASE as GOLIVE_PHASE
from app.features.launch_checklist.services.quarterly_checklist import period_label
from app.features.launch_checklist.services.issues import ISSUE_TYPES
from app.services.monday import client as monday
from app.services.monday.client import MondayBoard, MondayServiceError

PROVIDER = "monday"
MAX_BATCH = 25
GROUP_TITLES = {
    1: "Fase 1 – Nulmeting",
    2: "Fase 2 – GEO/SEO-checklist",
    3: "Fase 3 – Content & onpage",
    4: "Fase 4 – Kwartaal GEO-werkzaamheden",
    GOLIVE_PHASE: "Livegang – Oplevering nieuwe website",
    MONITOR_PHASE: "Monitor – Nieuwe & gewijzigde pagina's",
}
PHASES = tuple(sorted(GROUP_TITLES))
# Fases waarvan de groep vooraf (bij koppelen of aanmaken van het bord) wordt aangemaakt.
# De monitorgroep pas bij het eerste monitor-actiepunt, zie _ensure_monitor_group.
BOARD_PHASES = tuple(p for p in PHASES if p != MONITOR_PHASE)
CHECKLIST_SOURCE = {
    2: "Livegang fase 2 – GEO/SEO-checklist",
    3: "Livegang fase 3 – Contentcreatie & onpage optimalisatie",
    4: "Livegang fase 4 – Kwartaal GEO-werkzaamheden",
    GOLIVE_PHASE: "Livegangchecklist – oplevering nieuwe website",
}
# Fases met actiepunten (LaunchScanIssue); de livegangscan maakt die niet aan.
ISSUE_PHASES = frozenset(PHASES) - {GOLIVE_PHASE}
# Fases waarvan actiepunten per pagina onder een onderwerp (hoofditem) hangen.
GROUPED_PHASES = {1, 3, 4, MONITOR_PHASE}
# Hoofditems van de sitemap-monitor staan in de monitorgroep, los van die van fase 1-4
# (anders zou een monitorpunt onder een bestaand fase-1-onderwerp belanden).
MONITOR_TOPIC_PREFIX = "monitor:"
MAX_SUGGESTIONS_IN_BODY = 10
GEO_ISSUE_PREFIX = "geo_"
MAX_ITEM_NAME = 250
MAX_EVIDENCE = 15
# Fouten waarbij doorgaan met de rest van de batch geen zin heeft.
_FATAL_CODES = {"not_configured", "unauthorized", "rate_limited", "timeout", "connection_error"}

PushStatus = Literal["pushed", "skipped", "failed"]


@dataclass
class PushOutcome:
    ref: str
    status: PushStatus
    message: str | None = None
    external_url: str | None = None


@dataclass
class PushResult:
    board_url: str | None
    outcomes: list[PushOutcome]

    def count(self, status: PushStatus) -> int:
        return sum(1 for o in self.outcomes if o.status == status)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def board_name_for(customer: CustomerWebsite) -> str:
    return f"Website checklist – {customer.name}"


# --- bord ------------------------------------------------------------------

def _folder():
    if settings.monday_folder_id.strip():
        return monday.get_folder(settings.monday_folder_id.strip())
    return monday.find_folder(settings.monday_folder_name)


def _existing_group(customer: CustomerWebsite, board: MondayBoard, phase: int) -> str | None:
    """Id van de fasegroep op het bord: het opgeslagen id als dat nog bestaat, anders op titel."""
    current = _group_id(customer, phase)
    if current and any(g.id == current for g in board.groups):
        return current
    title = GROUP_TITLES[phase].casefold()
    return next((g.id for g in board.groups if g.title.strip().casefold() == title), None)


def _ensure_groups(db: Session, customer: CustomerWebsite, board: MondayBoard) -> None:
    """Zorg dat de fasegroepen bestaan en hun id's bij de klant staan.

    De monitorgroep wordt hier niet aangemaakt, alleen herkend: staat hij al op
    het bord dan wordt zijn id vastgelegd, anders wordt een verouderd id gewist.
    """
    # Laatste fase eerst: Monday zet een nieuwe groep bovenaan, zo komt fase 1 bovenaan.
    for phase in reversed(BOARD_PHASES):
        resolved = _existing_group(customer, board, phase)
        if resolved is None:
            resolved = monday.create_group(board.id, GROUP_TITLES[phase]).id
        setattr(customer, _group_attr(phase), resolved)
    setattr(customer, _group_attr(MONITOR_PHASE), _existing_group(customer, board, MONITOR_PHASE))


def _ensure_monitor_group(db: Session, customer: CustomerWebsite, board: MondayBoard) -> str:
    """De monitorgroep; bij het eerste monitor-actiepunt aangemaakt onder de laatste fasegroep.

    Verwacht dat _ensure_groups al gedraaid heeft (via ensure_customer_board), zodat een
    bestaande monitorgroep al herkend is en een verouderd id gewist.
    """
    current = _group_id(customer, MONITOR_PHASE)
    if current:
        return current
    after = next((gid for p in reversed(BOARD_PHASES) if (gid := _group_id(customer, p))), None)
    group = monday.create_group(board.id, GROUP_TITLES[MONITOR_PHASE], after_group_id=after)
    setattr(customer, _group_attr(MONITOR_PHASE), group.id)
    # Meteen vastleggen: een rollback na een mislukt punt zou anders een tweede groep opleveren.
    db.commit()
    return group.id


def _group_attr(phase: int) -> str:
    return f"monday_group_fase{phase if phase in GROUP_TITLES else 1}_id"


def _group_id(customer: CustomerWebsite, phase: int) -> str | None:
    return getattr(customer, _group_attr(phase))


def _clear_groups(customer: CustomerWebsite) -> None:
    for phase in PHASES:
        setattr(customer, _group_attr(phase), None)


def _forget_topics(db: Session, customer: CustomerWebsite) -> None:
    """Hoofditems horen bij één bord; bij een ander bord beginnen we opnieuw."""
    db.query(LaunchMondayTopic).filter(
        LaunchMondayTopic.customer_website_id == customer.id
    ).delete(synchronize_session=False)


def link_board(db: Session, customer: CustomerWebsite, board: MondayBoard) -> None:
    if customer.monday_board_id != board.id:
        _forget_topics(db, customer)
    customer.monday_board_id = board.id
    customer.monday_board_url = board.url
    _clear_groups(customer)
    # Meteen vastleggen: zonder dit zou een fout bij de groepen een tweede bord opleveren.
    db.commit()
    _ensure_groups(db, customer, board)
    db.commit()


def unlink_board(db: Session, customer: CustomerWebsite) -> None:
    _forget_topics(db, customer)
    customer.monday_board_id = None
    customer.monday_board_url = None
    _clear_groups(customer)
    db.commit()


def ensure_customer_board(db: Session, customer: CustomerWebsite) -> MondayBoard:
    """Het Monday-bord van de klant; maakt het in de map aan als het er nog niet is.

    Een gekoppeld bord dat in Monday verdwenen is levert een fout op: er wordt
    niet stilzwijgend een nieuw bord gemaakt.
    """
    if customer.monday_board_id:
        try:
            board = monday.get_board(customer.monday_board_id)
        except MondayServiceError as exc:
            if exc.code == "board_not_found":
                raise MondayServiceError(
                    "Het gekoppelde Monday-bord bestaat niet meer of is niet toegankelijk. "
                    "Ontkoppel het bord bij deze klant en maak een nieuw bord aan.",
                    code="board_not_found",
                ) from exc
            raise
        _ensure_groups(db, customer, board)
        customer.monday_board_url = board.url or customer.monday_board_url
        db.commit()
        return board

    folder = _folder()
    board = monday.create_board(
        board_name_for(customer), folder_id=folder.id, workspace_id=folder.workspace_id
    )
    link_board(db, customer, board)
    return board


# --- inhoud ----------------------------------------------------------------

def _p(label: str, value: Any) -> str:
    return f"<p><b>{html.escape(label)}:</b> {html.escape(str(value))}</p>"


def _link(url: str) -> str:
    safe = html.escape(url, quote=True)
    return f'<a href="{safe}">{html.escape(url)}</a>'


def _evidence_html(evidence: list[Any]) -> str:
    if not evidence:
        return ""
    rows = "".join(f"<li>{html.escape(str(e))}</li>" for e in evidence[:MAX_EVIDENCE])
    more = len(evidence) - MAX_EVIDENCE
    if more > 0:
        rows += f"<li>… en nog {more}</li>"
    return f"<p><b>Bevindingen:</b></p><ul>{rows}</ul>"


def _dashboard_link(customer: CustomerWebsite, phase: int) -> str:
    """Link terug naar de klant in het dashboard: livegangchecklist of SEO/GEO-scan."""
    base = settings.dashboard_public_url.strip().rstrip("/")
    if not base:
        return ""
    section = "oplevering" if phase == GOLIVE_PHASE else "seo-geo"
    return f"<p>{_link(f'{base}/dashboard/livegang/{section}/{customer.id}')}</p>"


def issue_item_name(issue: LaunchScanIssue) -> str:
    return (issue.title or issue.issue_type)[:MAX_ITEM_NAME]


def subitem_name(issue: LaunchScanIssue) -> str:
    """Naam van een subitem onder een onderwerp: de volledige URL van de pagina."""
    if not issue.url:
        return issue_item_name(issue)
    return issue.url[:MAX_ITEM_NAME]


def issue_suggestions(db: Session, issue: LaunchScanIssue) -> list[LaunchContentSuggestion]:
    """AI-voorstellen (fase 3) voor de pagina en het checklistpunt van dit actiepunt.

    Niet-afgewezen voorstellen uit dezelfde scan, oudste eerst, hooguit
    MAX_SUGGESTIONS_IN_BODY. Leeg als het punt geen pagina heeft.
    """
    if not issue.url:
        return []
    return (
        db.query(LaunchContentSuggestion)
        .join(LaunchContentPage, LaunchContentPage.id == LaunchContentSuggestion.content_page_id)
        .filter(
            LaunchContentSuggestion.scan_id == issue.scan_id,
            LaunchContentSuggestion.item_key == issue.issue_type,
            LaunchContentSuggestion.status != "afgewezen",
            LaunchContentPage.url == issue.url,
        )
        .order_by(LaunchContentSuggestion.created_at)
        .limit(MAX_SUGGESTIONS_IN_BODY)
        .all()
    )


def suggestions_html(db: Session, issue: LaunchScanIssue) -> str:
    """AI-voorstellen (fase 3) voor de pagina en het checklistpunt van dit actiepunt."""
    rows = issue_suggestions(db, issue)
    if not rows:
        return ""
    parts = ["<p><b>AI-voorstellen:</b></p>"]
    for row in rows:
        if row.title:
            parts.append(f"<p><u>{html.escape(row.title)}</u></p>")
        if row.current_value:
            parts.append(_p("Huidig", row.current_value))
        parts.append(_p("Voorstel", effective_value(row)))
        if row.rationale:
            parts.append(_p("Waarom", row.rationale))
    return "".join(parts)


def source_label(phase: int) -> str:
    """Herkomst van een actiepunt in de Monday-toelichting."""
    if phase == MONITOR_PHASE:
        return "Sitemap-monitor"
    return f"Livegang-scan fase {phase}"


def issue_body(
    issue: LaunchScanIssue, customer: CustomerWebsite, phase: int, *, extra_html: str = "",
    with_title: bool = False,
) -> str:
    """Toelichting bij een actiepunt.

    `with_title` zet de titel bovenaan: voor subitems, die naar de URL heten en
    anders de extra informatie uit de titel ("Title te lang (72 tekens)") missen.
    """
    label = ISSUE_TYPES.get(issue.issue_type, {}).get("label", issue.issue_type)
    parts = [_p("Actiepunt", issue.title)] if with_title and issue.title else []
    parts.append(f"<p>{html.escape(issue.description or '')}</p>")
    if issue.recommendation:
        parts.append(_p("Aanpak", issue.recommendation))
    if issue.url:
        parts.append(f"<p><b>Pagina:</b> {_link(issue.url)}</p>")
    parts.append(_p("Ernst", issue.severity))
    parts.append(_p("Categorie", issue.category))
    parts.append(_p("Type", label))
    details = issue.details if isinstance(issue.details, dict) else {}
    evidence = details.get("evidence")
    if isinstance(evidence, list):
        parts.append(_evidence_html(evidence))
    parts.append(extra_html)
    parts.append(_p("Bron", source_label(phase)))
    parts.append(_dashboard_link(customer, phase))
    return "".join(p for p in parts if p)


def is_grouped(issue: LaunchScanIssue, phase: int) -> bool:
    """Punten per pagina (fase 1, 3, 4 en de monitor) gaan als subitem onder een onderwerp."""
    return phase in GROUPED_PHASES and bool(issue.url)


def topic_key(issue_type: str, phase: int) -> str:
    """Sleutel van het hoofditem in LaunchMondayTopic.issue_type.

    De monitor krijgt eigen hoofditems (in zijn eigen groep); fase 1, 3 en 4
    delen per issue_type één hoofditem, zoals voorheen.
    """
    return f"{MONITOR_TOPIC_PREFIX}{issue_type}" if phase == MONITOR_PHASE else issue_type


def topic_name(issue_type: str) -> str:
    return ISSUE_TYPES.get(issue_type, {}).get("label", issue_type)[:MAX_ITEM_NAME]


def topic_body(issue: LaunchScanIssue, customer: CustomerWebsite, phase: int = 1) -> str:
    """Toelichting bij het hoofditem: wat er per pagina moet gebeuren."""
    parts = ["<p>De pagina's waar dit speelt staan als subitems onder dit item.</p>"]
    if issue.recommendation:
        parts.append(_p("Aanpak", issue.recommendation))
    parts.append(_p("Categorie", issue.category))
    parts.append(_p("Bron", source_label(phase)))
    parts.append(_dashboard_link(customer, phase))
    return "".join(p for p in parts if p)


def checklist_item_name(item: dict[str, Any]) -> str:
    return str(item["label"])[:MAX_ITEM_NAME]


def _list_html(title: str, rows: list[str], total: int | None = None) -> str:
    """Opsomming met kop, gecapt op MAX_EVIDENCE; `total` is het echte aantal als `rows` al gecapt is."""
    if not rows:
        return ""
    items = "".join(f"<li>{html.escape(r)}</li>" for r in rows[:MAX_EVIDENCE])
    more = max(total or 0, len(rows)) - min(len(rows), MAX_EVIDENCE)
    if more > 0:
        items += f"<li>… en nog {more}</li>"
    return f"<p><b>{html.escape(title)}:</b></p><ul>{items}</ul>"


def _chain_line(row: dict[str, Any]) -> str:
    """Eén redirectketen als tekst: start (301) → … → eind-URL (200)."""
    steps = [f"{hop.get('url')} ({hop.get('status')})" for hop in row.get("chain") or [] if isinstance(hop, dict)]
    if row.get("error"):
        steps.append(str(row["error"]))
    elif row.get("final_url"):
        steps.append(f"{row['final_url']} ({row.get('final_status')})")
    return " → ".join(steps) or str(row.get("start") or row.get("url") or "")


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def golive_details_html(key: str, auto: dict[str, Any]) -> str:
    """Aanvulling uit `details` voor livegangpunten waar de bevindingen alleen een oordeel geven.

    Alleen platte tekst, gecapt; de volledige lijsten staan in het dashboard. Niets
    bij 'ok', 'nvt' en 'unknown' (dan is er niets te doen of is het niet te beoordelen).
    """
    details = auto.get("details") if isinstance(auto.get("details"), dict) else {}
    if not details or auto.get("status") in ("ok", "nvt", "unknown"):
        return ""
    if key in ("gl_http_redirect", "gl_host_variants", "gl_404"):
        # De bevindingen geven per adres het oordeel; hier de redirectketen zelf.
        rows = _dicts(details.get("probes" if key == "gl_404" else "variants"))
        if any(r.get("chain") or r.get("error") for r in rows):
            return _list_html("Redirectketens", [_chain_line(r) for r in rows])
        return ""
    if key == "gl_staging_refs":
        # De bevindingen tonen de hosts; hier waar de verwijzingen staan.
        refs = _dicts(details.get("refs"))
        total = details.get("total") if isinstance(details.get("total"), int) else None
        return _list_html("Waar", [f"{r.get('page')}: {r.get('type')} {r.get('url')}" for r in refs], total)
    if key == "gl_sitemap" and not auto.get("evidence"):
        return _list_html("Gevonden sitemaps", [str(u) for u in details.get("sitemaps") or []])
    return ""


_BAD_CHECK = ("error", "warning")


def _pages_list(title: str, rows: list[str], total: int | None = None) -> str:
    """Paginalijst met het aantal in de kop; gecapt zoals `_list_html`."""
    if not rows:
        return ""
    count = max(total or 0, len(rows))
    return _list_html(f"{title} ({count})", rows, count)


def content_pages_html(db: Session, scan: LaunchScan | None, key: str) -> str:
    """Fase 3: de pagina's waar dit checklistpunt speelt, voor het Monday-item van het punt.

    Uit de regelcontrole per pagina (`LaunchContentPage.checks`, fout eerst) plus pagina's
    met open AI-voorstellen voor dit punt; samen hetzelfde aantal als 'met verbeterpunten'
    in de checklist. Pad met de melding van de controle, gecapt op MAX_EVIDENCE, met totaal.
    Leeg voor sitebrede punten (geen controle per pagina).
    """
    if scan is None:
        return ""
    pages = (
        db.query(LaunchContentPage.id, LaunchContentPage.path, LaunchContentPage.url, LaunchContentPage.checks)
        .filter(LaunchContentPage.scan_id == scan.id)
        .all()
    )
    with_suggestions = {
        row[0]
        for row in db.query(LaunchContentSuggestion.content_page_id)
        .filter(
            LaunchContentSuggestion.scan_id == scan.id,
            LaunchContentSuggestion.item_key == key,
            LaunchContentSuggestion.status == "open",
            LaunchContentSuggestion.content_page_id.isnot(None),
        )
        .distinct()
    }
    found: list[tuple[int, str, str]] = []
    for page in pages:
        check = (page.checks or {}).get(key) if isinstance(page.checks, dict) else None
        status = check.get("status") if isinstance(check, dict) else None
        path = page.path or page.url
        if status in _BAD_CHECK:
            message = check.get("message")
            found.append((_BAD_CHECK.index(status), path, f"{path}: {message}" if message else path))
        elif page.id in with_suggestions:
            found.append((2, path, f"{path}: open AI-voorstellen"))
    found.sort(key=lambda r: (r[0], r[1]))
    return _pages_list("Pagina's met verbeterpunten", [line for _rank, _path, line in found])


def _count(value: Any) -> int:
    return value if isinstance(value, int) else 0


def quarterly_pages_html(key: str, auto: dict[str, Any]) -> str:
    """Fase 4: de pagina's (en sitemaps) uit de details van het punt, zoals de actiepunten ze maken.

    Zie `issues.generate_quarterly_issues`: nieuwe pagina's met problemen, schemafouten,
    Search Console (niet geïndexeerd, rich results, sitemaps) en Bing (crawlfouten,
    sitemaps). Platte tekst, gecapt op MAX_EVIDENCE, met het aantal in de kop.
    """
    details = auto.get("details") if isinstance(auto.get("details"), dict) else {}
    if not details or auto.get("status") in ("ok", "nvt", "unknown"):
        return ""
    if key == "c4_new_pages":
        new = [r for r in _dicts(details.get("new")) if r.get("result") in _BAD_CHECK]
        broken = _dicts(details.get("broken"))
        return _pages_list(
            "Nieuwe pagina's met problemen",
            [f"{r.get('path') or r.get('url')}: {', '.join(r.get('problems') or []) or 'controleren'}" for r in new],
        ) + _pages_list(
            "Pagina's die eerder werkten en nu een fout geven",
            [f"{r.get('path') or r.get('url')}: geeft {r.get('status_code') or 'fout'} (was {r.get('before')})"
             for r in broken],
            _count(details.get("broken_total")),
        )
    if key == "c4_schema_validation":
        from app.features.launch_checklist.services.schema_validate import describe_problem

        lines = []
        for row in _dicts(details.get("pages")):
            parts = [describe_problem(p) for p in _dicts(row.get("problems"))]
            if row.get("invalid_blocks"):
                parts.insert(0, f"{row['invalid_blocks']}× ongeldige JSON-LD")
            if row.get("lost_types"):
                parts.append("schema-types verdwenen: " + ", ".join(str(t) for t in row["lost_types"]))
            lines.append(f"{row.get('path') or row.get('url')}: {'; '.join(parts) or 'controleren'}")
        return _pages_list(
            "Pagina's met schemaproblemen", lines,
            _count(details.get("error_pages")) + _count(details.get("warning_pages")),
        )
    if key == "c4_search_console":
        not_indexed = sorted(_dicts(details.get("not_indexed")), key=lambda r: r.get("state") != "blocked")
        rich = [r for r in _dicts(details.get("rich_results")) if r.get("errors")]
        sitemaps = _dicts(details.get("sitemaps"))
        return "".join((
            _pages_list("Niet geïndexeerd door Google",
                        [f"{r.get('url')}: {r.get('reason') or 'onbekende reden'}" for r in not_indexed]),
            _pages_list("Rich-results-fouten volgens Google", [
                f"{r.get('url')}: {_count(r.get('errors'))} {'fout' if r.get('errors') == 1 else 'fouten'}"
                + (f" ({', '.join(str(t) for t in r['types'])})" if r.get("types") else "")
                for r in rich
            ]),
            _pages_list("Sitemaps met meldingen in Search Console", [
                f"{r.get('path')}: {_count(r.get('errors'))} fout(en), {_count(r.get('warnings'))} waarschuwing(en)"
                for r in sitemaps
            ]),
        ))
    if key == "c4_bing_webmaster":
        # Zonder koppeling of zonder site in het Bing-account zijn er geen lijsten.
        if details.get("state") != "ok":
            return ""
        crawl = _dicts(details.get("crawl_issues"))
        return _pages_list(
            "URL's met een crawlfout in Bing",
            [f"{r.get('url')}: {', '.join(str(i.get('label') or '') for i in _dicts(r.get('issues'))) or 'crawlfout'}"
             for r in crawl],
            _count(details.get("crawl_issues_total")),
        ) + _pages_list(
            "Sitemaps met fouten in Bing",
            [f"{r.get('url')}: status {r.get('status') or 'onbekend'}" for r in _dicts(details.get("sitemaps"))],
        )
    return ""


def _page_free_evidence(evidence: list[Any], phase: int) -> list[Any]:
    """Bevindingen zonder de regels die de paginalijst al toont.

    Fase 3: de bevindingen zijn alleen URL's. Fase 4: een regel per pagina of sitemap
    eindigt op ' · <url>'; regels zonder pagina (bijv. een daling in klikken) blijven.
    """
    if phase == 3:
        return []
    return [e for e in evidence if " · " not in str(e)]


def checklist_body(
    item: dict[str, Any], section_label: str, customer: CustomerWebsite, phase: int = 2,
    period: str = "", *, pages_html: str = "",
) -> str:
    """Toelichting bij een checklistpunt: één Monday-item per punt.

    Fase 3 en 4 zetten de pagina's waar het punt speelt in de toelichting: fase 3 via
    `pages_html` (uit de database, zie `content_pages_html`), fase 4 uit de details van het
    punt (`quarterly_pages_html`).
    """
    parts: list[str] = []
    if item.get("description"):
        parts.append(f"<p>{html.escape(item['description'])}</p>")
    auto = item.get("auto") if isinstance(item.get("auto"), dict) else {}
    if auto.get("message"):
        parts.append(_p("Scanresultaat", auto["message"]))
    if phase == 4 and not pages_html:
        pages_html = quarterly_pages_html(item["key"], auto)
    if isinstance(auto.get("evidence"), list):
        evidence = _page_free_evidence(auto["evidence"], phase) if pages_html else auto["evidence"]
        parts.append(_evidence_html(evidence))
    parts.append(pages_html)
    if phase == GOLIVE_PHASE:
        parts.append(golive_details_html(item["key"], auto))
    if item.get("note"):
        parts.append(_p("Notitie", item["note"]))
    parts.append(_p("Prioriteit", item.get("priority") or "normaal"))
    parts.append(_p("Sectie", section_label))
    if period:
        parts.append(_p("Ronde", period_label(period)))
    parts.append(_p("Bron", CHECKLIST_SOURCE.get(phase, f"Livegang fase {phase}")))
    parts.append(_dashboard_link(customer, phase))
    return "".join(p for p in parts if p)


def _create(board: MondayBoard, group_id: str | None, name: str, body: str) -> tuple[Any, str | None]:
    """Maak item + toelichting. Geeft (item, waarschuwing) terug."""
    item = monday.create_item(board.id, name, group_id=group_id)
    try:
        monday.create_update(item.id, body)
    except MondayServiceError as exc:
        # Het item bestaat al; alleen de toelichting ontbreekt. Wel koppelen,
        # anders levert opnieuw doorzetten een dubbel item op.
        return item, f"Item aangemaakt, maar de toelichting is niet geplaatst: {exc}"
    return item, None


def _topic(db: Session, customer_id: str, issue_type: str) -> LaunchMondayTopic | None:
    return (
        db.query(LaunchMondayTopic)
        .filter(
            LaunchMondayTopic.customer_website_id == customer_id,
            LaunchMondayTopic.issue_type == issue_type,
        )
        .first()
    )


def topic_urls(db: Session, customer_id: str, phase: int) -> dict[str, str | None]:
    """Monday-link van het hoofditem per issue_type, voor de onderwerpen van deze fase.

    De monitor heeft eigen hoofditems (sleutel met MONITOR_TOPIC_PREFIX); fase 1, 3
    en 4 delen die zonder prefix. Leeg voor fases zonder hoofditems.
    """
    if phase not in GROUPED_PHASES:
        return {}
    monitor = phase == MONITOR_PHASE
    rows = (
        db.query(LaunchMondayTopic.issue_type, LaunchMondayTopic.item_url)
        .filter(LaunchMondayTopic.customer_website_id == customer_id)
        .all()
    )
    return {
        key.removeprefix(MONITOR_TOPIC_PREFIX): url
        for key, url in rows
        if key.startswith(MONITOR_TOPIC_PREFIX) == monitor
    }


def _create_topic(
    db: Session, board: MondayBoard, customer: CustomerWebsite, issue: LaunchScanIssue,
    existing: LaunchMondayTopic | None, phase: int = 1,
) -> LaunchMondayTopic:
    parent = monday.create_item(
        board.id, topic_name(issue.issue_type), group_id=_group_id(customer, phase)
    )
    topic = existing or LaunchMondayTopic(
        id=str(uuid.uuid4()), customer_website_id=customer.id,
        issue_type=topic_key(issue.issue_type, phase),
    )
    topic.item_id = parent.id
    topic.item_url = parent.url
    if existing is None:
        db.add(topic)
    # Meteen vastleggen: anders krijgt het volgende punt een tweede hoofditem.
    db.commit()
    try:
        monday.create_update(parent.id, topic_body(issue, customer, phase))
    except MondayServiceError:
        pass  # hoofditem bestaat; de toelichting is niet essentieel
    return topic


def _create_grouped(
    db: Session, board: MondayBoard, customer: CustomerWebsite, issue: LaunchScanIssue,
    fresh_topics: set[str], phase: int = 1,
) -> tuple[Any, str | None]:
    """Maak het actiepunt als subitem onder het hoofditem van zijn onderwerp."""
    key = topic_key(issue.issue_type, phase)
    topic = _topic(db, customer.id, key)
    if topic is None:
        topic = _create_topic(db, board, customer, issue, None, phase)
        fresh_topics.add(key)
    name = subitem_name(issue)
    try:
        sub = monday.create_subitem(topic.item_id, name)
    except MondayServiceError as exc:
        if exc.code != "monday_error" or key in fresh_topics:
            raise
        # Een eerder hoofditem kan in Monday verwijderd zijn: één keer opnieuw aanmaken.
        topic = _create_topic(db, board, customer, issue, topic, phase)
        fresh_topics.add(key)
        sub = monday.create_subitem(topic.item_id, name)
    if sub.url is None:
        sub = monday.MondayItem(id=sub.id, url=topic.item_url)
    try:
        extra = suggestions_html(db, issue) if phase == 3 else ""
        monday.create_update(sub.id, issue_body(issue, customer, phase, extra_html=extra, with_title=True))
    except MondayServiceError as exc:
        return sub, f"Subitem aangemaakt, maar de toelichting is niet geplaatst: {exc}"
    return sub, None


# --- koppeling vastleggen --------------------------------------------------

def _state_for(db: Session, customer_id: str, key: str, period: str = "") -> LaunchChecklistState | None:
    return (
        db.query(LaunchChecklistState)
        .filter(
            LaunchChecklistState.customer_website_id == customer_id,
            LaunchChecklistState.item_key == key,
            LaunchChecklistState.period == period,
        )
        .first()
    )


def _link_state(
    db: Session, customer_id: str, key: str, *, item_id: str, url: str | None,
    pushed_at: datetime, user_id: str | None, period: str = "",
) -> None:
    state = _state_for(db, customer_id, key, period)
    if state is None:
        state = LaunchChecklistState(
            id=str(uuid.uuid4()), customer_website_id=customer_id, item_key=key, period=period,
            updated_by=user_id, updated_at=pushed_at,
        )
        db.add(state)
    state.external_provider = PROVIDER
    state.external_item_id = item_id
    state.external_url = url
    state.pushed_at = pushed_at


def _link_issue(issue: LaunchScanIssue, *, item_id: str, url: str | None, pushed_at: datetime) -> None:
    issue.external_provider = PROVIDER
    issue.external_item_id = item_id
    issue.external_url = url
    issue.pushed_at = pushed_at
    if issue.status == "open":
        issue.status = "doorgezet"
    issue.updated_at = _now()


def _geo_issue(db: Session, scan: LaunchScan | None, key: str) -> LaunchScanIssue | None:
    if scan is None:
        return None
    return (
        db.query(LaunchScanIssue)
        .filter(
            LaunchScanIssue.scan_id == scan.id,
            LaunchScanIssue.issue_type == f"{GEO_ISSUE_PREFIX}{key}",
        )
        .first()
    )


def _link_page_issues(
    db: Session, scans: list[LaunchScan | None], key: str, *, item_id: str, url: str | None,
    pushed_at: datetime,
) -> int:
    """Fase 3 en 4: koppel de actiepunten per pagina van een checklistpunt aan zijn Monday-item.

    Eén Monday-item per checklistpunt, met de pagina's erin; zo tellen de paginakaarten in
    de werkvoorraad als doorgezet. Zelfde scans en issue_type (= sleutel van het punt) als
    de statussync in de router. Opgeloste en genegeerde punten en punten die al een eigen
    Monday-item hebben (eerder als subitem doorgezet) blijven zoals ze zijn.
    """
    scan_ids = sorted({scan.id for scan in scans if scan is not None})
    if not scan_ids:
        return 0
    rows = (
        db.query(LaunchScanIssue)
        .filter(
            LaunchScanIssue.scan_id.in_(scan_ids),
            LaunchScanIssue.issue_type == key,
            LaunchScanIssue.status.notin_(("opgelost", "genegeerd")),
            LaunchScanIssue.external_item_id.is_(None),
        )
        .all()
    )
    for row in rows:
        _link_issue(row, item_id=item_id, url=url, pushed_at=pushed_at)
    return len(rows)


def _fail_rest(outcomes: list[PushOutcome], refs: list[str], message: str) -> None:
    done = {o.ref for o in outcomes}
    outcomes.extend(PushOutcome(ref, "failed", message) for ref in refs if ref not in done)


# --- koppelingen controleren -----------------------------------------------

def sync_links(db: Session, customer: CustomerWebsite) -> int:
    """Ruim koppelingen op naar Monday-items die daar verwijderd zijn.

    Zonder dit blijft een in Monday verwijderd punt in het dashboard 'doorgezet'
    en kan het niet opnieuw worden doorgezet. Geeft het aantal opgeruimde
    koppelingen terug.
    """
    scan_ids = [
        row.id
        for row in db.query(LaunchScan.id).filter(LaunchScan.customer_website_id == customer.id)
    ]
    issues = (
        db.query(LaunchScanIssue)
        .filter(
            LaunchScanIssue.scan_id.in_(scan_ids),
            LaunchScanIssue.external_provider == PROVIDER,
            LaunchScanIssue.external_item_id.isnot(None),
        )
        .all()
        if scan_ids else []
    )
    states = (
        db.query(LaunchChecklistState)
        .filter(
            LaunchChecklistState.customer_website_id == customer.id,
            LaunchChecklistState.external_item_id.isnot(None),
        )
        .all()
    )
    topics = (
        db.query(LaunchMondayTopic)
        .filter(LaunchMondayTopic.customer_website_id == customer.id)
        .all()
    )
    ids = (
        [i.external_item_id for i in issues]
        + [s.external_item_id for s in states]
        + [t.item_id for t in topics]
    )
    if not ids:
        return 0
    missing = monday.missing_item_ids(ids)
    if not missing:
        return 0

    cleared = 0
    now = _now()
    for issue in issues:
        if issue.external_item_id in missing:
            issue.external_provider = None
            issue.external_item_id = None
            issue.external_url = None
            issue.pushed_at = None
            if issue.status == "doorgezet":
                issue.status = "open"
            issue.updated_at = now
            cleared += 1
    for state in states:
        if state.external_item_id in missing:
            state.external_provider = None
            state.external_item_id = None
            state.external_url = None
            state.pushed_at = None
            cleared += 1
    for topic in topics:
        if topic.item_id in missing:
            db.delete(topic)
    db.commit()
    return cleared


# --- doorzetten ------------------------------------------------------------

def push_issues(db: Session, issue_ids: list[str], user_id: str | None) -> PushResult:
    """Zet actiepunten (fase 1 t/m 4 en de sitemap-monitor) door. Alle punten moeten van één klant zijn."""
    ids = list(dict.fromkeys(issue_ids))
    issues = {i.id: i for i in db.query(LaunchScanIssue).filter(LaunchScanIssue.id.in_(ids)).all()}
    scans = {
        s.id: s
        for s in db.query(LaunchScan)
        .filter(LaunchScan.id.in_({i.scan_id for i in issues.values()}))
        .all()
    }
    customer_ids = {s.customer_website_id for s in scans.values()}
    if not issues:
        raise ValueError("Geen actiepunten gevonden.")
    if len(customer_ids) != 1:
        raise ValueError("Zet actiepunten van één klant tegelijk door.")
    customer = db.get(CustomerWebsite, customer_ids.pop())
    if customer is None:
        raise ValueError("Klant niet gevonden.")

    board = ensure_customer_board(db, customer)
    # Eerst opruimen wat in Monday verwijderd is, zodat dat opnieuw kan.
    sync_links(db, customer)
    outcomes: list[PushOutcome] = []
    fresh_topics: set[str] = set()
    for issue_id in ids:
        issue = issues.get(issue_id)
        if issue is None:
            outcomes.append(PushOutcome(issue_id, "failed", "Actiepunt niet gevonden."))
            continue
        if issue.external_item_id:
            outcomes.append(PushOutcome(issue_id, "skipped", "Al doorgezet.", issue.external_url))
            continue
        phase = scans[issue.scan_id].phase or 1
        if phase not in ISSUE_PHASES:
            # De livegangscan (fase 5) maakt geen actiepunten; zijn punten gaan via de checklist.
            outcomes.append(PushOutcome(issue_id, "failed", "Doorzetten naar Monday kan niet voor deze fase."))
            continue
        geo_key = (
            issue.issue_type[len(GEO_ISSUE_PREFIX):]
            if issue.issue_type.startswith(GEO_ISSUE_PREFIX) else None
        )
        # Het checklistpunt van dit actiepunt staat mogelijk al in Monday.
        state = _state_for(db, customer.id, geo_key) if geo_key else None
        if state is not None and state.external_item_id:
            _link_issue(issue, item_id=state.external_item_id, url=state.external_url,
                        pushed_at=state.pushed_at or _now())
            db.commit()
            outcomes.append(PushOutcome(
                issue_id, "skipped", "Al doorgezet via de checklist.", state.external_url))
            continue
        try:
            if phase == MONITOR_PHASE:
                _ensure_monitor_group(db, customer, board)
            if is_grouped(issue, phase):
                item, warning = _create_grouped(db, board, customer, issue, fresh_topics, phase)
            else:
                item, warning = _create(
                    board, _group_id(customer, phase), issue_item_name(issue),
                    issue_body(issue, customer, phase),
                )
        except MondayServiceError as exc:
            db.rollback()
            outcomes.append(PushOutcome(issue_id, "failed", str(exc)))
            if exc.code in _FATAL_CODES:
                _fail_rest(outcomes, ids, str(exc))
                break
            continue
        pushed_at = _now()
        _link_issue(issue, item_id=item.id, url=item.url, pushed_at=pushed_at)
        if geo_key and geo_key in ITEMS:
            _link_state(db, customer.id, geo_key, item_id=item.id, url=item.url,
                        pushed_at=pushed_at, user_id=user_id)
        db.commit()
        outcomes.append(PushOutcome(issue_id, "pushed", warning, item.url))
    return PushResult(board_url=customer.monday_board_url, outcomes=outcomes)


def push_checklist_items(
    db: Session, customer: CustomerWebsite, item_keys: list[str], user_id: str | None,
    phase: int = 2,
    period: str = "",
) -> PushResult:
    """Zet checklistpunten (fase 2, 3, 4 of de livegangchecklist) door naar de fasegroep van het klantbord.

    Voor fase 4 is `period` de ronde; elke ronde krijgt eigen Monday-items.
    """
    if phase not in CHECKLIST_SOURCE:
        # Anders valt een onbekende fase in de fase-2 tak hieronder.
        raise ValueError(f"Doorzetten naar Monday kan niet voor fase {phase}.")
    keys = list(dict.fromkeys(item_keys))
    if phase != 4:
        period = ""
    content_scan: LaunchScan | None = None
    # Fase 3 en 4: scans waarvan de actiepunten per pagina aan het item van het punt hangen.
    page_scans: list[LaunchScan | None] = []
    if phase == 4:
        geo = None
        quarterly = latest_quarterly_scan(db, customer.id, period)
        page_scans = [quarterly]
        merged = merged_quarterly_checklist(db, customer.id, quarterly, period)
    elif phase == 3:
        # De pagina's staan in de toelichting van het punt (content_pages_html); hun
        # actiepunten krijgen de koppeling naar dat ene item.
        geo = None
        content_scan = latest_content_scan(db, customer.id)
        page_scans = [content_scan, latest_completed_scan(db, customer.id, 3)]
        merged = merged_content_checklist(db, customer.id, content_scan)
    elif phase == GOLIVE_PHASE:
        # Geen actiepunten bij de livegangscan; zonder scan alleen de handmatige status.
        geo = None
        merged = merged_golive_checklist(db, customer.id, latest_golive_scan(db, customer.id))
    else:
        geo = latest_completed_geo(db, customer.id)
        merged = merged_checklist(db, customer, geo)
    items: dict[str, tuple[dict[str, Any], str]] = {
        item["key"]: (item, section["label"])
        for section in merged["sections"]
        for item in section["items"]
    }

    board = ensure_customer_board(db, customer)
    sync_links(db, customer)
    outcomes: list[PushOutcome] = []
    for key in keys:
        entry = items.get(key)
        if entry is None:
            outcomes.append(PushOutcome(key, "failed", "Onbekend checklistpunt."))
            continue
        item, section_label = entry
        state = _state_for(db, customer.id, key, period)
        if state is not None and state.external_item_id:
            # Pagina's die er na het doorzetten bij kwamen (nieuwe scan) alsnog koppelen.
            if _link_page_issues(db, page_scans, key, item_id=state.external_item_id,
                                 url=state.external_url, pushed_at=state.pushed_at or _now()):
                db.commit()
            outcomes.append(PushOutcome(key, "skipped", "Al doorgezet.", state.external_url))
            continue
        issue = _geo_issue(db, geo, key)
        # Het actiepunt van dit checklistpunt staat mogelijk al in Monday.
        if issue is not None and issue.external_item_id:
            _link_state(db, customer.id, key, item_id=issue.external_item_id,
                        url=issue.external_url, pushed_at=issue.pushed_at or _now(),
                        user_id=user_id)
            db.commit()
            outcomes.append(PushOutcome(
                key, "skipped", "Al doorgezet via de actiepunten.", issue.external_url))
            continue
        name = checklist_item_name(item)
        if period:
            name = f"{name} ({period_label(period)})"[:MAX_ITEM_NAME]
        pages_html = content_pages_html(db, content_scan, key) if phase == 3 else ""
        try:
            created, warning = _create(
                board, _group_id(customer, phase), name,
                checklist_body(item, section_label, customer, phase, period, pages_html=pages_html),
            )
        except MondayServiceError as exc:
            db.rollback()
            outcomes.append(PushOutcome(key, "failed", str(exc)))
            if exc.code in _FATAL_CODES:
                _fail_rest(outcomes, keys, str(exc))
                break
            continue
        pushed_at = _now()
        _link_state(db, customer.id, key, item_id=created.id, url=created.url,
                    pushed_at=pushed_at, user_id=user_id, period=period)
        if issue is not None:
            _link_issue(issue, item_id=created.id, url=created.url, pushed_at=pushed_at)
        _link_page_issues(db, page_scans, key, item_id=created.id, url=created.url, pushed_at=pushed_at)
        db.commit()
        outcomes.append(PushOutcome(key, "pushed", warning, created.url))
    return PushResult(board_url=customer.monday_board_url, outcomes=outcomes)

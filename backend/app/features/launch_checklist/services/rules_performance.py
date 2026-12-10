"""Fase 1-regels uit de blokken Performance en AI-vindbaarheid van de scanlijst (P- en A-codes).

Wordt geïmporteerd door `issues.py` (na de helpers daar); importeer de regels via dat bestand.
Controles aanmelden gaat met `TYPES`, `SINCE`, `MODULE_RULES` en `MODULE_PAGE_RULES` (zie `issues.py`).

De regels lezen `page.facts` (via `fact`). Ontbreekt een sleutel (scan van vóór ronde 2, of een
pagina zonder HTML), dan slaat de regel de pagina over.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.issues import (
    Issue,
    _is_indexable_html,
    _is_ok_html,
    _issue,
    fact,
    is_site_wide,
    is_template_share,
)

TYPES: dict[str, dict[str, str]] = {
    "html_too_large": {"label": "HTML-bestand te groot", "category": "performance"},
    "viewport_missing": {"label": "Viewport niet ingesteld", "category": "performance"},
    "article_no_date": {"label": "Artikel zonder machine-leesbare datum", "category": "ai"},
    "article_no_modified": {"label": "Artikel zonder datum van laatste wijziging", "category": "ai"},
    "content_stale": {"label": "Content 12 maanden of langer niet bijgewerkt", "category": "ai"},
}
SINCE: dict[str, int] = {issue_type: 4 for issue_type in TYPES}

# Ronde 3: PageSpeed-audits en structured data.
TYPES_ROUND_3: dict[str, dict[str, str]] = {
    "psi_lcp_discovery": {"label": "LCP-afbeelding wordt te laat gevonden", "category": "performance"},
    "psi_unsized_images": {"label": "Afbeeldingen zonder maten veroorzaken layoutverschuiving", "category": "performance"},
    "psi_image_delivery": {"label": "Afbeeldingen niet geoptimaliseerd voor levering", "category": "performance"},
    "psi_text_compression": {"label": "Tekst niet gecomprimeerd", "category": "performance"},
    "psi_plugins": {"label": "Document gebruikt plugins", "category": "performance"},
    "psi_unminified": {"label": "CSS en JavaScript niet geminificeerd", "category": "performance"},
    "psi_unused_code": {"label": "Ongebruikte CSS of JavaScript", "category": "performance"},
    "psi_render_blocking": {"label": "Render-blokkerende verzoeken", "category": "performance"},
    "psi_cache_ttl": {"label": "Cache-levensduur te kort", "category": "performance"},
    "psi_other": {"label": "Overige PageSpeed-audits", "category": "performance"},
    "psi_font_size": {"label": "Tekst te klein op mobiel", "category": "performance"},
    "psi_tap_targets": {"label": "Tikdoelen te klein of te dicht op elkaar", "category": "performance"},
    "psi_content_width": {"label": "Inhoud past niet op de schermbreedte", "category": "performance"},
    "schema_parse_error": {"label": "Structured data is niet te lezen (parse-fout)", "category": "ai"},
    "schema_invalid": {"label": "Structured data bevat fouten", "category": "ai"},
}
TYPES.update(TYPES_ROUND_3)
SINCE.update({issue_type: 5 for issue_type in TYPES_ROUND_3})

# Eigen keuze: 1 MiB aan HTML (zonder afbeeldingen, CSS en scripts). Een gewone pagina zit ruim
# onder de 100 kB; daarboven zit er meestal ingebakken data, inline SVG/base64 of een paginabouwer
# die alles uitschrijft. Google leest maximaal 15 MB per bestand, dus dit is geen harde grens.
HTML_MAX_BYTES = 1024 * 1024
STALE_DAYS = 365
ARTICLE_SCHEMA_TYPES = frozenset({"Article", "BlogPosting", "NewsArticle"})
MAX_EXAMPLES = 20


def _mb(size: int) -> str:
    return f"{size / (1024 * 1024):.1f}".replace(".", ",")


def rule_html_too_large(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P6.2: HTML-bestand groter dan HTML_MAX_BYTES."""
    for p in pages:
        size = getattr(p, "size_bytes", None)
        if not _is_ok_html(p) or not isinstance(size, int) or size <= HTML_MAX_BYTES:
            continue
        yield _issue(
            "html_too_large", "laag", page=p,
            title=f"HTML-bestand te groot ({_mb(size)} MB) op {p.path}",
            description=(
                f"Alleen de HTML van de pagina is al {_mb(size)} MB (zonder afbeeldingen, CSS en scripts). "
                "Dat vertraagt het laden, vooral op mobiel, en crawlers lezen er minder van."
            ),
            recommendation=(
                "Zoek uit wat de HTML zo groot maakt (ingebakken data, inline SVG of base64-afbeeldingen, "
                "lange lijsten) en laad dat apart of beperk het."
            ),
            details={"bytes": size, "max_bytes": HTML_MAX_BYTES},
        )


def rule_viewport_missing(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P8.1: geen <meta name="viewport">; sjabloonregel (staat in het thema)."""
    checked: list[LaunchScanPage] = []
    missing: list[LaunchScanPage] = []
    for p in pages:
        facts = getattr(p, "facts", None)
        # Alleen als de sleutel bestaat: `fact()` maakt geen verschil tussen None en ontbrekend.
        if not _is_indexable_html(p) or not isinstance(facts, dict) or "viewport" not in facts:
            continue
        checked.append(p)
        if not str(facts.get("viewport") or "").strip():
            missing.append(p)
    if not missing:
        return
    description = (
        "De pagina heeft geen viewport-instelling. Mobiele browsers tonen hem dan als verkleinde "
        "desktoppagina, en Google beoordeelt de site op de mobiele versie."
    )
    recommendation = (
        "Zet <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"> in de <head> van het thema."
    )
    if is_site_wide(len(missing), len(checked)):
        yield _issue(
            "viewport_missing", "middel", page=None,
            title=f"Viewport niet ingesteld op {len(missing)} van de {len(checked)} pagina's",
            description=description,
            recommendation=recommendation,
            details={"page_count": len(missing), "total": len(checked),
                     "pages": [p.url for p in missing[:MAX_EXAMPLES]]},
        )
        return
    for p in missing:
        yield _issue(
            "viewport_missing", "middel", page=p,
            title=f"Viewport niet ingesteld op {p.path}",
            description=description,
            recommendation=recommendation,
        )


# --- datums (AI-vindbaarheid) ---------------------------------------------------

def parse_date(value: Any) -> datetime | None:
    """ISO-datum of -tijd (zoals in JSON-LD en sitemaps) als UTC-tijd; None als onleesbaar."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(text[:10])
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _dates(page: LaunchScanPage) -> dict[str, Any] | None:
    dates = fact(page, "dates")
    return dates if isinstance(dates, dict) else None


def article_source(page: LaunchScanPage) -> str | None:
    """Waarom de pagina een artikel is: "schema" (Article/BlogPosting/NewsArticle), "og:type" of None."""
    if ARTICLE_SCHEMA_TYPES & set(getattr(page, "schema_types", None) or []):
        return "schema"
    og_type = str((getattr(page, "open_graph", None) or {}).get("og:type") or "").strip().lower()
    return "og:type" if og_type == "article" else None


def rule_article_dates(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """A8.2 artikel zonder publicatiedatum en A8.3 artikel zonder wijzigingsdatum.

    Alleen artikelen waarvan de datums gelezen zijn (`facts["dates"]`). Mist de datum op een
    groot deel van de artikelen, dan zet het thema of de plugin hem niet: één sitebreed punt.
    """
    articles: list[tuple[LaunchScanPage, str, dict[str, Any]]] = []
    for p in pages:
        dates = _dates(p) if _is_indexable_html(p) else None
        source = article_source(p) if dates is not None else None
        if source:
            articles.append((p, source, dates))
    if not articles:
        return

    no_date = [(p, s, d) for p, s, d in articles if not str(d.get("published") or "").strip()]
    no_modified = [(p, s, d) for p, s, d in articles
                   if str(d.get("published") or "").strip() and not str(d.get("modified") or "").strip()]

    description = (
        "Het artikel heeft geen machine-leesbare publicatiedatum (datePublished in de structured data). "
        "Zoekmachines en AI-assistenten kunnen dan niet zien hoe actueel de informatie is."
    )
    recommendation = (
        "Laat het SEO-plugin of thema datePublished en dateModified in het Article-schema zetten "
        "(Yoast en Rank Math doen dit standaard bij berichten)."
    )
    if is_site_wide(len(no_date), len(articles)):
        yield _issue(
            "article_no_date", "laag", page=None,
            title=f"{len(no_date)} van de {len(articles)} artikelen zonder machine-leesbare datum",
            description=description,
            recommendation=recommendation,
            details={"page_count": len(no_date), "total": len(articles),
                     "pages": [p.url for p, _, _ in no_date[:MAX_EXAMPLES]]},
        )
    else:
        for p, source, dates in no_date:
            yield _issue(
                "article_no_date", "laag", page=p,
                title=f"Artikel zonder machine-leesbare datum: {p.path}",
                description=description,
                recommendation=recommendation,
                details={"article_by": source, "dates": dates},
            )

    modified_description = (
        "Het artikel heeft wel een publicatiedatum, maar geen datum van de laatste wijziging (dateModified). "
        "Een bijgewerkt artikel lijkt zo even oud als bij publicatie."
    )
    modified_recommendation = "Laat het SEO-plugin of thema dateModified in het Article-schema zetten."
    with_published = len(articles) - len(no_date)
    if is_site_wide(len(no_modified), with_published):
        yield _issue(
            "article_no_modified", "laag", page=None,
            title=f"{len(no_modified)} van de {with_published} artikelen zonder datum van laatste wijziging",
            description=modified_description,
            recommendation=modified_recommendation,
            details={"page_count": len(no_modified), "total": with_published,
                     "pages": [p.url for p, _, _ in no_modified[:MAX_EXAMPLES]]},
        )
        return
    for p, source, dates in no_modified:
        yield _issue(
            "article_no_modified", "laag", page=p,
            title=f"Artikel zonder datum van laatste wijziging: {p.path}",
            description=modified_description,
            recommendation=modified_recommendation,
            details={"article_by": source, "dates": dates},
        )


def newest_date(page: LaunchScanPage) -> tuple[datetime, str] | None:
    """(datum, bron) van de nieuwste bekende datum: dates.modified, anders sitemap-lastmod,
    anders dates.published. None zonder (leesbare) datum."""
    dates = _dates(page) or {}
    for source, value in (("modified", dates.get("modified")), ("lastmod", fact(page, "lastmod")),
                          ("published", dates.get("published"))):
        parsed = parse_date(value)
        if parsed is not None:
            return parsed, source
    return None


def rule_content_stale(pages: list[LaunchScanPage], ctx: dict[str, Any]) -> Iterable[Issue]:
    """A8.4: nieuwste bekende datum STALE_DAYS of meer geleden; pagina's zonder datum overgeslagen.

    Sjabloonregel: is een groot deel van de pagina's met een datum verouderd, dan één sitebreed
    punt met het aantal en voorbeelden. `ctx["now"]` (optioneel) is het peilmoment.
    """
    now = ctx.get("now") if isinstance(ctx.get("now"), datetime) else datetime.now(timezone.utc)
    dated = 0
    stale: list[tuple[LaunchScanPage, datetime, str, int]] = []
    for p in pages:
        if not _is_indexable_html(p):
            continue
        found = newest_date(p)
        if found is None:
            continue
        dated += 1
        date, source = found
        age = (now - date).days
        if age >= STALE_DAYS:
            stale.append((p, date, source, age))
    if not stale:
        return
    recommendation = (
        "Loop de pagina's na: werk cijfers, prijzen en voorbeelden bij en laat de wijzigingsdatum meegaan "
        "(dateModified). Verouderde pagina's zonder waarde kun je samenvoegen of verwijderen."
    )
    if is_site_wide(len(stale), dated):
        stale.sort(key=lambda row: row[1])
        yield _issue(
            "content_stale", "laag", page=None,
            title=f"{len(stale)} van de {dated} pagina's 12 maanden of langer niet bijgewerkt",
            description=(
                f"Van de {dated} pagina's met een bekende datum zijn er {len(stale)} een jaar of langer niet "
                "bijgewerkt. AI-assistenten en zoekmachines geven bij veel vragen de voorkeur aan actuele bronnen."
            ),
            recommendation=recommendation,
            details={"page_count": len(stale), "total": dated,
                     "pages": [{"url": p.url, "date": d.date().isoformat()} for p, d, _, _ in stale[:MAX_EXAMPLES]]},
        )
        return
    for p, date, source, age in stale:
        yield _issue(
            "content_stale", "laag", page=p,
            title=f"Content {age // 30} maanden niet bijgewerkt: {p.path}",
            description=(
                f"De nieuwste bekende datum van de pagina is {date.date().isoformat()} ({source}). AI-assistenten "
                "en zoekmachines geven bij veel vragen de voorkeur aan actuele bronnen."
            ),
            recommendation=recommendation,
            details={"date": date.date().isoformat(), "source": source, "age_days": age},
        )


# --- PageSpeed-audits (ronde 3) -------------------------------------------------
#
# `page.cwv["audits"]` bevat alleen de audits die níet geslaagd zijn, per sleutel (zie
# pagespeed.py); `page.cwv["audits_other"]` de overige niet-geslaagde audits. PageSpeed meet
# maar een deel van de pagina's; scans van vóór ronde 3 hebben geen `audits`.
#
# Ondergrenzen: Lighthouse keurt een audit soms af om een besparing die niemand merkt. Een
# audit met een geschatte besparing telt pas mee vanaf deze grenzen (eigen keuze). Meldt
# PageSpeed geen besparing (audits die geen tijd of bytes schatten, zoals tekstgrootte of
# tikdoelen), dan telt het afkeuren zelf.
#
# Onder 0,1 s merkt een bezoeker geen verschil (grens voor 'direct' in de RAIL-richtlijnen).
PSI_MIN_MS = 100
# Afbeeldingen: 20 kB is minder dan één kleine thumbnail; daaronder weegt het werk niet op.
PSI_IMAGE_MIN_BYTES = 20 * 1024
# Comprimeren en minificeren: één instelling op de server of in een cacheplugin, dus de grens
# mag lager; onder 10 kB is het verschil op mobiel niet te meten.
PSI_TEXT_MIN_BYTES = 10 * 1024
# Ongebruikte code: vrijwel elk thema laadt wat CSS/JS die een pagina niet gebruikt; opruimen
# is pas de moeite waard vanaf 20 kB.
PSI_UNUSED_MIN_BYTES = 20 * 1024
# Cache: helpt alleen bij een volgend bezoek; onder 50 kB is dat verwaarloosbaar.
PSI_CACHE_MIN_BYTES = 50 * 1024
# 'Grote besparing' (prioriteit middel): een volle seconde, of een kwart MB aan afbeeldingen.
PSI_MAJOR_MS = 1000
PSI_IMAGE_MAJOR_BYTES = 250 * 1024
# Render-blokkerende verzoeken vertragen de eerste weergave direct: middel vanaf een halve seconde.
PSI_RENDER_BLOCKING_MAJOR_MS = 500

MAX_PSI_ITEMS = 10      # bestanden in de details
PSI_ITEMS_SHOWN = 5     # bestanden in de beschrijving
MAX_PSI_OTHER = 15      # audits in het punt 'Overige PageSpeed-audits'


def _num(value: Any) -> int | None:
    """Geheel getal ≥ 0 uit een PageSpeed-veld; None bij ontbreken of onzin."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return int(value)


def _ms(value: int) -> str:
    return f"{value / 1000:.1f} s".replace(".", ",") if value >= 1000 else f"{value} ms"


def _kb(size: int) -> str:
    return f"{max(1, round(size / 1024))} kB"


def psi_audits(page: LaunchScanPage) -> dict[str, Any] | None:
    """Niet-geslaagde PageSpeed-audits van de pagina; None = niet gemeten (of scan van vóór ronde 3)."""
    cwv = getattr(page, "cwv", None)
    audits = cwv.get("audits") if isinstance(cwv, dict) else None
    return audits if isinstance(audits, dict) else None


@dataclass(frozen=True)
class PsiCheck:
    """Eén controle op een of meer PageSpeed-audits.

    `make` roept `_issue("psi_…", …)` aan met het type letterlijk in de broncode (de catalogustest
    zoekt de types daar), daarom per type een kleine functie hieronder.
    """

    make: Callable[..., Issue]
    keys: tuple[str, ...]
    label: str
    explain: str
    recommendation: str
    severity: str = "laag"
    min_ms: int | None = None
    min_bytes: int | None = None
    major_ms: int | None = None
    major_bytes: int | None = None

    def counts(self, audit: dict[str, Any]) -> bool:
        """Telt de audit mee? Ja als een geschatte besparing de ondergrens haalt, of als er geen
        besparing is om aan te toetsen."""
        measured = [
            (value, minimum)
            for value, minimum in ((_num(audit.get("savings_ms")), self.min_ms),
                                   (_num(audit.get("savings_bytes")), self.min_bytes))
            if minimum is not None and value is not None
        ]
        return not measured or any(value >= minimum for value, minimum in measured)

    def severity_for(self, ms: int | None, size: int | None) -> str:
        if (self.major_ms is not None and (ms or 0) >= self.major_ms) or (
            self.major_bytes is not None and (size or 0) >= self.major_bytes
        ):
            return "middel"
        return self.severity


@dataclass
class _PsiFinding:
    page: LaunchScanPage
    audits: list[tuple[str, dict[str, Any]]]
    ms: int | None
    size: int | None
    items: list[str]


def _finding(page: LaunchScanPage, hits: list[tuple[str, dict[str, Any]]]) -> _PsiFinding:
    """Besparing van de pagina: de grootste tijdwinst (schattingen van losse audits overlappen,
    want ze gaan over hetzelfde laadpad) en de som van de bytes (verschillende bestanden)."""
    ms_values = [v for _, a in hits if (v := _num(a.get("savings_ms"))) is not None]
    byte_values = [v for _, a in hits if (v := _num(a.get("savings_bytes"))) is not None]
    items: list[str] = []
    for _, audit in hits:
        raw = audit.get("items")
        for item in raw if isinstance(raw, list) else []:
            if isinstance(item, str) and item.strip() and item not in items:
                items.append(item)
    return _PsiFinding(page, hits, max(ms_values) if ms_values else None,
                       sum(byte_values) if byte_values else None, items)


def _savings_text(ms: int | None, size: int | None) -> str:
    parts = [text for text in (_ms(ms) if ms else None, _kb(size) if size else None) if text]
    return " en ".join(f"ca. {p}" if i == 0 else p for i, p in enumerate(parts))


def _items_text(items: list[str]) -> str:
    if not items:
        return ""
    shown = ", ".join(items[:PSI_ITEMS_SHOWN])
    more = len(items) - PSI_ITEMS_SHOWN
    return f" Betrokken bestanden: {shown}" + (f" (en nog {more})." if more > 0 else ".")


def psi_audit_issues(pages: list[LaunchScanPage], check: PsiCheck) -> Iterable[Issue]:
    """Punten voor één PSI-controle.

    Faalt de audit op een groot deel van de gemeten pagina's (`is_site_wide`), dan zit het in het
    thema, een plugin of de server: één sitebreed punt met het aantal pagina's, de grootste
    besparing en voorbeelden. Anders een punt per pagina.
    """
    measured = [(p, audits) for p in pages if (audits := psi_audits(p)) is not None]
    found: list[_PsiFinding] = []
    for p, audits in measured:
        hits = [(key, audits[key]) for key in check.keys
                if isinstance(audits.get(key), dict) and check.counts(audits[key])]
        if hits:
            found.append(_finding(p, hits))
    if not found:
        return

    if is_site_wide(len(found), len(measured)):
        found.sort(key=lambda f: (-(f.size or 0), -(f.ms or 0)))
        ms_values = [f.ms for f in found if f.ms is not None]
        byte_values = [f.size for f in found if f.size is not None]
        max_ms = max(ms_values) if ms_values else None
        max_size = max(byte_values) if byte_values else None
        items: list[str] = []
        for f in found:
            items += [item for item in f.items if item not in items]
        savings = _savings_text(max_ms, max_size)
        yield check.make(
            check.severity_for(max_ms, max_size), page=None,
            title=f"{check.label} op {len(found)} van de {len(measured)} gemeten pagina's",
            description=(
                f"Google PageSpeed (mobiel) meldt dit op {len(found)} van de {len(measured)} gemeten pagina's; "
                "waarschijnlijk zit de oorzaak in het thema, een plugin of de serverinstellingen. "
                + check.explain
                + (f" Grootste mogelijke besparing op één pagina: {savings}." if savings else "")
                + _items_text(items)
            ),
            recommendation=check.recommendation,
            details={
                "audits": sorted({key for f in found for key, _ in f.audits}, key=check.keys.index),
                "page_count": len(found),
                "total": len(measured),
                "max_savings_ms": max_ms,
                "max_savings_bytes": max_size,
                "pages": [f.page.url for f in found[:MAX_EXAMPLES]],
                "items": items[:MAX_PSI_ITEMS],
            },
        )
        return

    for f in found:
        savings = _savings_text(f.ms, f.size)
        yield check.make(
            check.severity_for(f.ms, f.size), page=f.page,
            title=f"{check.label} op {f.page.path}" + (f" ({savings} te winnen)" if savings else ""),
            description=(
                check.explain
                + (f" Mogelijke besparing volgens Google PageSpeed (mobiel): {savings}." if savings else "")
                + _items_text(f.items)
            ),
            recommendation=check.recommendation,
            details={
                "audits": [
                    {"audit": key, "title": audit.get("title"), "display": audit.get("display"),
                     "savings_ms": _num(audit.get("savings_ms")), "savings_bytes": _num(audit.get("savings_bytes"))}
                    for key, audit in f.audits
                ],
                "savings_ms": f.ms,
                "savings_bytes": f.size,
                "items": f.items[:MAX_PSI_ITEMS],
            },
        )


# Per type een kleine functie, zodat het type letterlijk in `_issue("…")` staat.
def _psi_lcp_discovery(severity: str, **kw: Any) -> Issue:
    return _issue("psi_lcp_discovery", severity, **kw)


def _psi_unsized_images(severity: str, **kw: Any) -> Issue:
    return _issue("psi_unsized_images", severity, **kw)


def _psi_image_delivery(severity: str, **kw: Any) -> Issue:
    return _issue("psi_image_delivery", severity, **kw)


def _psi_text_compression(severity: str, **kw: Any) -> Issue:
    return _issue("psi_text_compression", severity, **kw)


def _psi_plugins(severity: str, **kw: Any) -> Issue:
    return _issue("psi_plugins", severity, **kw)


def _psi_unminified(severity: str, **kw: Any) -> Issue:
    return _issue("psi_unminified", severity, **kw)


def _psi_unused_code(severity: str, **kw: Any) -> Issue:
    return _issue("psi_unused_code", severity, **kw)


def _psi_render_blocking(severity: str, **kw: Any) -> Issue:
    return _issue("psi_render_blocking", severity, **kw)


def _psi_cache_ttl(severity: str, **kw: Any) -> Issue:
    return _issue("psi_cache_ttl", severity, **kw)


def _psi_font_size(severity: str, **kw: Any) -> Issue:
    return _issue("psi_font_size", severity, **kw)


def _psi_tap_targets(severity: str, **kw: Any) -> Issue:
    return _issue("psi_tap_targets", severity, **kw)


def _psi_content_width(severity: str, **kw: Any) -> Issue:
    return _issue("psi_content_width", severity, **kw)


PSI_CHECKS: tuple[PsiCheck, ...] = (
    PsiCheck(
        _psi_lcp_discovery, ("lcp_discovery",), "LCP-afbeelding wordt te laat gevonden",
        "De grootste afbeelding boven in beeld (het LCP-element) staat niet direct in de HTML, wordt "
        "lazy geladen of krijgt geen voorrang. De browser begint er dan pas laat aan en de pagina "
        "voelt traag (LCP).",
        "Zet de hero-afbeelding als gewone <img> in de HTML, zonder loading=\"lazy\", met "
        "fetchpriority=\"high\" (of een preload); geen achtergrondafbeelding via CSS of JavaScript.",
        severity="middel",
    ),
    PsiCheck(
        _psi_unsized_images, ("unsized_images",), "Afbeeldingen zonder maten veroorzaken layoutverschuiving",
        "Google PageSpeed ziet afbeeldingen zonder vaste breedte en hoogte; de pagina verspringt tijdens "
        "het laden (CLS). Dit is de meting in de browser, dus ook afbeeldingen die met JavaScript of een "
        "slider worden geplaatst; het punt 'Afbeeldingen zonder breedte en hoogte' (uit de HTML) gaat over "
        "hetzelfde en kan er naast staan.",
        "Geef elke afbeelding width en height (of een CSS aspect-ratio) mee; kijk ook naar sliders, "
        "logo's en afbeeldingen uit de paginabouwer.",
    ),
    PsiCheck(
        _psi_image_delivery, ("image_delivery",), "Afbeeldingen niet geoptimaliseerd voor levering",
        "Afbeeldingen kunnen kleiner worden geleverd: in een modern formaat (WebP/AVIF), beter "
        "gecomprimeerd of op de afmeting waarop ze getoond worden.",
        "Laat een plugin als ShortPixel, Imagify of de CDN afbeeldingen omzetten naar WebP/AVIF en "
        "comprimeren; lever responsive formaten met srcset.",
        min_ms=PSI_MIN_MS, min_bytes=PSI_IMAGE_MIN_BYTES,
        major_ms=PSI_MAJOR_MS, major_bytes=PSI_IMAGE_MAJOR_BYTES,
    ),
    PsiCheck(
        _psi_text_compression, ("text_compression",), "Tekst niet gecomprimeerd",
        "De server stuurt HTML, CSS of JavaScript zonder compressie (gzip of Brotli). Gecomprimeerd "
        "zijn tekstbestanden meestal 60–80% kleiner.",
        "Zet gzip- of Brotli-compressie aan op de server, bij de hosting of in de CDN (Cloudflare doet "
        "het standaard); in WordPress kan het ook met een cacheplugin.",
        severity="middel", min_ms=PSI_MIN_MS, min_bytes=PSI_TEXT_MIN_BYTES,
    ),
    PsiCheck(
        _psi_plugins, ("plugins",), "Document gebruikt plugins",
        "De pagina gebruikt een browserplugin (Flash, Java-applet of een <object>/<embed>). Mobiele "
        "browsers ondersteunen die niet en zoekmachines kunnen de inhoud niet lezen.",
        "Vervang het plugin-element door gewone HTML (video met <video>, documenten als link of PDF).",
    ),
    PsiCheck(
        _psi_unminified, ("unminified_css", "unminified_js"), "CSS en JavaScript niet geminificeerd",
        "CSS- of JavaScript-bestanden bevatten nog spaties, commentaar en lange namen die de browser "
        "niet nodig heeft.",
        "Zet minificatie aan in een cache- of optimalisatieplugin (WP Rocket, Autoptimize, LiteSpeed "
        "Cache) of in de build van de site.",
        min_ms=PSI_MIN_MS, min_bytes=PSI_TEXT_MIN_BYTES,
    ),
    PsiCheck(
        _psi_unused_code, ("unused_css", "unused_js"), "Ongebruikte CSS of JavaScript",
        "De pagina laadt CSS of JavaScript die er niet gebruikt wordt, vaak van plugins of "
        "paginabouwers die hun bestanden op elke pagina laden.",
        "Laad scripts en stijlen alleen op de pagina's die ze nodig hebben (bijv. met Perfmatters of "
        "Asset CleanUp), schakel ongebruikte plugins uit en stel niet-kritieke scripts uit.",
        min_ms=PSI_MIN_MS, min_bytes=PSI_UNUSED_MIN_BYTES,
    ),
    PsiCheck(
        _psi_render_blocking, ("render_blocking",), "Render-blokkerende verzoeken",
        "CSS- en JavaScript-bestanden in de <head> houden de eerste weergave van de pagina tegen: de "
        "browser toont niets tot ze geladen zijn.",
        "Stel JavaScript uit (defer/async), zet de CSS voor het eerste scherm inline en laad de rest "
        "later; een optimalisatieplugin kan dit grotendeels doen.",
        min_ms=PSI_MIN_MS, major_ms=PSI_RENDER_BLOCKING_MAJOR_MS,
    ),
    PsiCheck(
        _psi_cache_ttl, ("cache_ttl",), "Cache-levensduur te kort",
        "Statische bestanden (afbeeldingen, CSS, JavaScript, fonts) hebben geen of een korte "
        "cache-levensduur. Bij een volgend bezoek haalt de browser ze dan opnieuw op.",
        "Stel voor statische bestanden een lange cache in (Cache-Control: max-age van minstens een jaar "
        "voor bestanden met een versie in de naam), via de server, hosting, CDN of een cacheplugin.",
        min_bytes=PSI_CACHE_MIN_BYTES,
    ),
    PsiCheck(
        _psi_font_size, ("font_size",), "Tekst te klein op mobiel",
        "Een groot deel van de tekst is op mobiel kleiner dan 12 pixels; bezoekers moeten inzoomen om "
        "het te lezen.",
        "Gebruik op mobiel minstens 16 pixels voor lopende tekst en 12 pixels voor kleine tekst, en "
        "zorg voor een viewport-instelling.",
        severity="middel",
    ),
    PsiCheck(
        _psi_tap_targets, ("tap_targets",), "Tikdoelen te klein of te dicht op elkaar",
        "Knoppen en links liggen op mobiel te dicht op elkaar of zijn te klein, waardoor bezoekers "
        "er gemakkelijk naast tikken.",
        "Maak knoppen en links minstens 48 × 48 pixels (inclusief ruimte eromheen) en zet er "
        "minstens 8 pixels tussen.",
    ),
    PsiCheck(
        _psi_content_width, ("content_width",), "Inhoud past niet op de schermbreedte",
        "De inhoud is breder dan het scherm van een telefoon; bezoekers moeten horizontaal scrollen.",
        "Zoek het te brede element (tabel, afbeelding, iframe of vaste breedte in de CSS) en maak het "
        "responsive, bijv. met max-width: 100%.",
        severity="middel",
    ),
)


def rule_psi_audits(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P2.2, P3.2, P6.4–P6.6, P7.1–P7.4, P8.2–P8.4: niet-geslaagde PageSpeed-audits."""
    for check in PSI_CHECKS:
        yield from psi_audit_issues(pages, check)


def rule_psi_other(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P7.5: overige niet-geslaagde PageSpeed-audits; altijd één punt voor de hele scan."""
    measured = 0
    counts: Counter[str] = Counter()
    titles: dict[str, str] = {}
    for p in pages:
        cwv = getattr(p, "cwv", None)
        if not isinstance(cwv, dict) or not isinstance(cwv.get("audits"), dict):
            continue
        measured += 1
        other = cwv.get("audits_other")
        seen: set[str] = set()
        for row in other if isinstance(other, list) else []:
            if not isinstance(row, dict):
                continue
            audit_id = str(row.get("id") or row.get("title") or "").strip()
            if not audit_id or audit_id in seen:
                continue
            seen.add(audit_id)
            counts[audit_id] += 1
            titles.setdefault(audit_id, str(row.get("title") or audit_id).strip())
    if not counts:
        return
    top = sorted(counts.items(), key=lambda kv: (-kv[1], titles[kv[0]].lower()))[:MAX_PSI_OTHER]
    listed = "; ".join(f"{titles[a]} ({n}×)" for a, n in top[:5])
    yield _issue(
        "psi_other", "laag", page=None,
        title=f"{len(counts)} overige PageSpeed-audit(s) niet geslaagd",
        description=(
            f"Google PageSpeed (mobiel) keurt op de {measured} gemeten pagina's nog {len(counts)} andere "
            f"audit(s) af, waarvoor de scan geen eigen controle heeft. Het meest: {listed}."
        ),
        recommendation=(
            "Loop de audits na in het PageSpeed-rapport (pagespeed.web.dev) en pak aan wat met weinig "
            "moeite kan; de meeste zijn kleine verbeteringen."
        ),
        details={
            "audits": [{"id": a, "title": titles[a], "page_count": n} for a, n in top],
            "audit_count": len(counts),
            "total": measured,
        },
    )


# --- structured data (ronde 3) -------------------------------------------------
#
# `facts["schema"]` = {"blocks": aantal JSON-LD-blokken, "parse_errors": blokken die geen geldige
# JSON zijn, "problems": leesbare validatiemeldingen (max. 10)}.

SCHEMA_MANY_PROBLEMS = 3


def _schema(page: LaunchScanPage) -> dict[str, Any] | None:
    schema = fact(page, "schema")
    return schema if isinstance(schema, dict) else None


def _schema_problems(schema: dict[str, Any]) -> list[str]:
    raw = schema.get("problems")
    out: list[str] = []
    for problem in raw if isinstance(raw, list) else []:
        if isinstance(problem, str) and problem.strip() and problem.strip() not in out:
            out.append(problem.strip())
    return out


_SCHEMA_PARSE_DESCRIPTION = (
    "Een JSON-LD-blok op de pagina is geen geldige JSON (bijv. een komma te veel, een ontbrekend "
    "aanhalingsteken of HTML in de tekst). Zoekmachines en AI-systemen slaan het hele blok dan over."
)
_SCHEMA_PARSE_RECOMMENDATION = (
    "Zoek het blok op in de broncode (<script type=\"application/ld+json\">) en test het in de Rich Results "
    "Test of de Schema Markup Validator; vaak komt het uit een plugin of zelf geplakte code."
)


def rule_schema_parse_error(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """A5.4: JSON-LD-blokken die geen geldige JSON zijn.

    Eigen keuze: sjabloonregel. Staat de fout op een groot deel van de pagina's, dan komt hij uit het
    thema of een plugin: één sitebreed punt in plaats van een punt per pagina.
    """
    checked = 0
    broken: list[tuple[LaunchScanPage, int, int]] = []
    for p in pages:
        schema = _schema(p) if _is_indexable_html(p) else None
        if schema is None:
            continue
        checked += 1
        errors = _num(schema.get("parse_errors")) or 0
        if errors > 0:
            broken.append((p, errors, _num(schema.get("blocks")) or 0))
    if not broken:
        return
    if is_template_share(len(broken), checked):
        yield _issue(
            "schema_parse_error", "middel", page=None,
            title=f"Structured data niet te lezen op {len(broken)} van de {checked} pagina's",
            description=(
                f"Op {len(broken)} van de {checked} gecontroleerde pagina's staat een JSON-LD-blok dat geen geldige "
                "JSON is; waarschijnlijk komt het uit het thema of een plugin. Zoekmachines en AI-systemen "
                "slaan zo'n blok helemaal over."
            ),
            recommendation=_SCHEMA_PARSE_RECOMMENDATION,
            details={"page_count": len(broken), "total": checked,
                     "pages": [p.url for p, _, _ in broken[:MAX_EXAMPLES]]},
        )
        return
    for p, errors, blocks in broken:
        yield _issue(
            "schema_parse_error", "middel", page=p,
            title=f"Structured data niet te lezen ({errors} van de {blocks} blok(ken)) op {p.path}"
            if blocks else f"Structured data niet te lezen op {p.path}",
            description=_SCHEMA_PARSE_DESCRIPTION,
            recommendation=_SCHEMA_PARSE_RECOMMENDATION,
            details={"parse_errors": errors, "blocks": blocks},
        )


_SCHEMA_INVALID_RECOMMENDATION = (
    "Controleer de structured data in de Rich Results Test of de Schema Markup Validator en vul de "
    "ontbrekende of foute velden aan in het SEO-plugin, het thema of de eigen JSON-LD."
)


def rule_schema_invalid(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """A5.2: validatiemeldingen in de structured data.

    Sjabloonregel per melding: staat precies dezelfde melding op een groot deel van de pagina's (bijv.
    het Organization-blok uit de footer), dan één sitebreed punt voor die melding; per pagina blijven
    alleen de meldingen over die niet sitebreed zijn.
    """
    checked: list[tuple[LaunchScanPage, list[str], int]] = []
    for p in pages:
        schema = _schema(p) if _is_indexable_html(p) else None
        if schema is not None:
            checked.append((p, _schema_problems(schema), _num(schema.get("blocks")) or 0))
    on_pages: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p, problems, _ in checked:
        for problem in problems:
            on_pages[problem].append(p)
    if not on_pages:
        return
    template = {m for m, found in on_pages.items() if is_template_share(len(found), len(checked))}

    for message in sorted(template, key=lambda m: (-len(on_pages[m]), m)):
        found = on_pages[message]
        yield _issue(
            "schema_invalid", "laag", page=None,
            title=f"Structured data bevat fouten op {len(found)} pagina's: {message}",
            description=(
                f"Dezelfde melding staat op {len(found)} van de {len(checked)} gecontroleerde pagina's: \"{message}\". "
                "Waarschijnlijk komt het blok uit het sjabloon (kop, voet of SEO-plugin); één keer aanpassen helpt "
                "de hele site. Met fouten kan Google het blok negeren of geen rich result tonen."
            ),
            recommendation=_SCHEMA_INVALID_RECOMMENDATION,
            details={"problem": message, "page_count": len(found), "total": len(checked),
                     "pages": [p.url for p in found[:MAX_EXAMPLES]]},
        )

    for p, problems, blocks in checked:
        own = [problem for problem in problems if problem not in template]
        if not own:
            continue
        yield _issue(
            "schema_invalid", "middel" if len(own) >= SCHEMA_MANY_PROBLEMS else "laag", page=p,
            title=f"Structured data bevat {len(own)} fout(en) op {p.path}",
            description=(
                "De structured data op de pagina voldoet niet aan schema.org of de eisen van Google: "
                + "; ".join(own[:3]) + ("; …" if len(own) > 3 else "") + ". "
                "Met fouten kan Google het blok negeren of geen rich result tonen."
            ),
            recommendation=_SCHEMA_INVALID_RECOMMENDATION,
            details={"problems": own, "blocks": blocks},
        )


MODULE_RULES: list[Any] = [
    rule_html_too_large,
    rule_viewport_missing,
    rule_article_dates,
    rule_content_stale,
    rule_psi_audits,
    rule_psi_other,
    rule_schema_parse_error,
    rule_schema_invalid,
]
# Met één pagina geven de sjabloonregels vanzelf een punt per pagina. Zonder de PageSpeed-regels:
# de sitemap-monitor meet geen PageSpeed.
MODULE_PAGE_RULES: list[Any] = [
    rule_html_too_large,
    rule_viewport_missing,
    rule_article_dates,
    rule_content_stale,
    rule_schema_parse_error,
    rule_schema_invalid,
]

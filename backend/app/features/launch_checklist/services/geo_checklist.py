"""Definitie van de fase-2 GEO/SEO-checklist + samenvoegen met handmatige status.

Punten staan vast in code. `mode`:
- auto:   de scan bepaalt de status (handmatig overrulen kan altijd).
- manual: alleen handmatig af te vinken; de scan zet hooguit evidence klaar.
- hybrid: de scan geeft een hint, maar een mens moet het bevestigen.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.features.launch_checklist.services.scan_catalog import ENTRIES, code_for

Mode = Literal["auto", "manual", "hybrid"]
AutoStatus = Literal["ok", "warning", "error", "nvt", "unknown", "info"]
ManualStatus = Literal["open", "afgerond", "nvt"]


@dataclass(frozen=True)
class ChecklistItem:
    key: str
    section: str
    label: str
    mode: Mode = "auto"
    applies_to: Literal["all", "webshop"] = "all"
    priority: Literal["hoog", "normaal", "laag"] = "normaal"
    description: str = ""
    # Punten die fase 1 al als (pagina-)actiepunten oplevert: geen dubbele issues.
    f1_issue_types: tuple[str, ...] = ()


# Volgorde en namen volgen de blokken van fase 2 in het document Scanlijst (scan_catalog).
# Sectiesleutels worden niet opgeslagen (handmatige status en scanresultaten hangen aan de
# puntsleutel), dus een andere sleutel of indeling vraagt geen migratie.
SECTIONS: list[tuple[str, str]] = [
    ("sitemaps", "Sitemaps"),
    ("schema", "Schema.org"),
    ("entiteit", "Entiteit & vertrouwen"),
    ("crawl", "Crawlbaarheid & indexatie"),
    ("ai", "AI-bots"),
    ("lokaal", "Lokaal & extern"),
]
SECTION_LABELS = dict(SECTIONS)
# Issue-categorie per sectie (sluit aan op de bestaande categorieën in de UI).
SECTION_ISSUE_CATEGORY = {
    "sitemaps": "techniek",
    "schema": "schema",
    "entiteit": "entiteit",
    "crawl": "techniek",
    "ai": "ai",
    "lokaal": "entiteit",
}

PROFILE_PLATFORMS: list[tuple[str, str]] = [
    ("linkedin", "LinkedIn"),
    ("facebook", "Facebook"),
    ("instagram", "Instagram"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("gmb", "Google Bedrijfsprofiel"),
    ("bing_places", "Bing Places"),
]

_ITEMS: list[ChecklistItem] = [
    # --- Sitemaps -----------------------------------------------------------
    ChecklistItem("sitemap_xml", "sitemaps", "XML-sitemap (sitemap_index.xml) aanwezig en bereikbaar"),
    ChecklistItem("sitemap_syntax", "sitemaps", "Sitemap zonder syntaxfout en in het juiste formaat (XML met urlset of sitemapindex)",
                  description="Een sitemap die niet als XML te lezen is, wordt door zoekmachines genegeerd."),
    ChecklistItem("sitemap_html", "sitemaps", "HTML-sitemap aanwezig en bereikbaar"),
    ChecklistItem("sitemap_size", "sitemaps", "Elke sitemap kleiner dan 50 MB en met hoogstens 50.000 URL's",
                  description="Splits een te grote sitemap op en verwijs ernaar vanuit een sitemapindex."),
    ChecklistItem("sitemap_scope", "sitemaps", "Sitemap bevat alleen URL's van de site zelf (zelfde domein, subdomein en protocol)",
                  description="Zet alleen URL's op het eigen adres (protocol en host) van de site in de sitemap; andere worden genegeerd."),
    ChecklistItem("sitemap_duplicates", "sitemaps", "Elke pagina staat in maar één sitemap",
                  description="Laat elke URL in precies één sitemap staan, zodat het overzicht per sitemap klopt."),
    ChecklistItem("sitemap_missing_pages", "sitemaps", "Indexeerbare pagina's staan in de sitemap",
                  description="Zet indexeerbare pagina's die verkeer moeten krijgen in de sitemap (of maak ze noindex als ze er niet in horen)."),
    # --- Schema -----------------------------------------------------------
    ChecklistItem("schema_organization", "schema", "Organization / LocalBusiness (websitebreed)", priority="hoog"),
    ChecklistItem("schema_org_nap", "schema", "NAP in Organization-markup (naam, adres, telefoon, KvK, openingstijden)", priority="hoog"),
    ChecklistItem("schema_breadcrumb", "schema", "BreadcrumbList (websitebreed)"),
    ChecklistItem("schema_service", "schema", "Service op dienstenpagina's"),
    ChecklistItem("schema_service_local", "schema", "Service met areaServed op landingspagina's"),
    ChecklistItem("schema_product", "schema", "Product op productpagina's"),
    ChecklistItem("schema_article", "schema", "BlogPosting / Article op blogs"),
    ChecklistItem("schema_person", "schema", "Person op blogs en/of over ons"),
    ChecklistItem("schema_faq", "schema", "FAQPage op pagina's met veelgestelde vragen"),
    ChecklistItem("schema_jobposting", "schema", "JobPosting op vacatures"),
    ChecklistItem("schema_brand", "schema", "Brand op merk- en productpagina's", applies_to="webshop"),
    ChecklistItem("schema_itemlist", "schema", "ItemList op categoriepagina's", applies_to="webshop"),
    ChecklistItem("schema_rating", "schema", "AggregateRating op pagina's met beoordelingen", applies_to="webshop",
                  description="'AggregateReview' bestaat niet als schema-type; Google gebruikt AggregateRating."),
    # --- Entiteit & merkvertrouwen -----------------------------------------
    *[
        ChecklistItem(f"sameas_{key}", "entiteit", f"sameAs-link in Organization-markup naar {label}")
        for key, label in PROFILE_PLATFORMS
    ],
    ChecklistItem("sameas_other", "entiteit", "sameAs-links naar overige profielen (wanneer relevant)", mode="hybrid", priority="laag"),
    ChecklistItem("about_page", "entiteit", "Over ons-pagina aanwezig"),
    ChecklistItem("trust_kvk", "entiteit", "Vertrouwenssignaal zichtbaar: KvK-nummer"),
    ChecklistItem("trust_btw", "entiteit", "Vertrouwenssignaal zichtbaar: BTW-nummer"),
    ChecklistItem("trust_terms", "entiteit", "Vertrouwenssignaal zichtbaar: algemene voorwaarden (pagina geeft status 200)"),
    ChecklistItem("trust_privacy", "entiteit", "Vertrouwenssignaal zichtbaar: privacyverklaring (pagina geeft status 200)"),
    ChecklistItem("trust_contact", "entiteit", "Vertrouwenssignaal zichtbaar: contactgegevens (contactpagina bereikbaar)"),
    ChecklistItem("authors_bio", "entiteit", "Auteurs en teamleden met bio en foto op de website", mode="hybrid"),
    # --- Crawlbaarheid & indexatie ------------------------------------------
    ChecklistItem("canonicals", "crawl", "Canonicals gecontroleerd op alle belangrijke pagina's", f1_issue_types=("canonical_mismatch", "canonical_missing", "canonical_multiple", "canonical_protocol",
                                  "canonical_target_broken", "canonical_target_not_canonical")),
    # K2.1–K2.3 hebben geen fase 1-actiepunt en krijgen daarom elk een eigen punt; K2.4 (noindex,
    # redirect, fout, robots.txt) staat al per pagina in fase 1.
    ChecklistItem("sitemap_parameter_urls", "crawl", "Geen parameter-URL's in de sitemap",
                  description="Haal URL's met parameters (?…) uit de sitemap; zet alleen de canonieke URL erin."),
    ChecklistItem("sitemap_archive_urls", "crawl", "Geen tag-, auteurs- of paginatie-URL's in de sitemap",
                  description="Sluit tag- en auteursarchieven en paginatiepagina's (page/2 enz.) uit van de sitemap, bijvoorbeeld in de SEO-plugin."),
    ChecklistItem("sitemap_expired_jobs", "crawl", "Geen verlopen vacatures in de sitemap",
                  description="Haal vacatures waarvan validThrough verstreken is uit de sitemap (en zet ze op noindex of verwijder ze)."),
    ChecklistItem("sitemap_exclusions", "crawl", "Geen noindex-, redirect- of foutpagina's in de sitemap",
                  f1_issue_types=("noindex_in_sitemap", "redirect_in_sitemap", "robots_blocked_in_sitemap")),
    ChecklistItem("redirects_404", "crawl", "Redirectketens en 404's opgelost", priority="hoog",
                  f1_issue_types=("redirect_chain", "status_4xx", "status_5xx", "redirect_to_broken", "redirect_loop")),
    ChecklistItem("internal_404_links", "crawl", "Interne links naar 404's gecorrigeerd", f1_issue_types=("broken_links", "broken_links_5xx", "links_to_redirect")),
    ChecklistItem("core_web_vitals", "crawl", "Paginasnelheid en Core Web Vitals gecontroleerd",
                  f1_issue_types=("cwv_lcp", "cwv_cls", "cwv_inp", "cwv_tbt", "slow_response", "cwv_page_weight")),
    ChecklistItem("click_depth", "crawl", "Elke dienst- of productpagina binnen drie klikken vanaf de homepage"),
    ChecklistItem("pagination", "crawl", "Paginatie (page/2, page/3) gecontroleerd op links, fouten, indexatie en canonicals",
                  description="Zorg dat elke paginatiepagina een gewone <a href>-link naar de volgende pagina heeft, dat elke pagina status 200 geeft en een canonical naar zichzelf heeft."),
    ChecklistItem("orphan_pages", "crawl", "Verweesde pagina's (zonder interne links) gevonden en gekoppeld"),
    ChecklistItem("thin_duplicate", "crawl", "Dunne en dubbele pagina's samengevoegd of verwijderd",
                  f1_issue_types=("thin_content", "title_duplicate", "meta_duplicate", "h1_duplicate",
                                  "duplicate_content", "near_duplicate_content", "raw_html_few_words", "soft_404")),
    ChecklistItem("single_inlink", "crawl", "Pagina's met maar één dofollow interne link"),
    ChecklistItem("nofollow_inlinks", "crawl", "Pagina's met alleen nofollow interne links",
                  description="Zet minstens één gewone (dofollow) interne link naar deze pagina's, bijvoorbeeld vanuit het menu of de lopende tekst."),
    ChecklistItem("nonindexable_inlinks", "crawl", "Pagina's met alleen inlinks van niet-indexeerbare pagina's",
                  description="Link naar deze pagina's vanaf indexeerbare pagina's; links vanaf noindex- of gecanonicaliseerde pagina's tellen minder mee."),
    ChecklistItem("uncrawlable_links", "crawl", "Interne links crawlbaar (gewone <a href>, geen javascript: of onclick)",
                  description="Maak van navigatie via JavaScript (onclick, href=\"javascript:…\", href=\"#\" of <a> zonder href) een gewone <a href=\"/pagina/\">-link."),
    # --- AI-bots & crawlers -------------------------------------------------
    ChecklistItem("robots_txt", "ai", "robots.txt aanwezig en bereikbaar", f1_issue_types=("ai_robots_txt", "ai_robots_unreachable", "ai_robots_syntax", "ai_robots_redirects")),
    ChecklistItem("ai_access_robots", "ai", "AI-bots (GPTBot, ClaudeBot, PerplexityBot, Google-Extended) niet geblokkeerd in robots.txt",
                  priority="hoog", f1_issue_types=("ai_ai_bots_blocked", "ai_bots_inconsistent")),
    ChecklistItem("ai_access_cdn", "ai", "AI-toegang niet geblokkeerd door CDN/hosting (o.a. Cloudflare)", priority="hoog"),
    ChecklistItem("ssr_content", "ai", "Belangrijkste content server-side in de HTML (homepage)",
                  f1_issue_types=("ai_ssr_content",)),
    # B3.1: de subpagina's krijgen een eigen punt; de homepage blijft bij fase 1 (ai_ssr_content).
    ChecklistItem("ssr_subpages", "ai", "Dienst-, product-, blog- en over-ons-pagina's met genoeg tekst in de ruwe HTML (niet achter JavaScript of klik-om-te-openen)",
                  description="Zorg dat de tekst server-side in de HTML staat; veel AI-crawlers voeren geen JavaScript uit."),
    ChecklistItem("llms_txt", "ai", "llms.txt aanwezig en bereikbaar", priority="laag",
                  description="Lage prioriteit: het effect van llms.txt is nog niet bewezen.", f1_issue_types=("ai_llms_txt", "ai_llms_txt_content")),
    # --- Lokaal & extern ----------------------------------------------------
    *[
        ChecklistItem(f"nap_{key}", "lokaal", f"NAP-controle: gegevens gelijk op {label}", mode="manual")
        for key, label in PROFILE_PLATFORMS
    ],
    ChecklistItem("gmb_claimed", "lokaal", "Google Bedrijfsprofiel geclaimd en gecontroleerd", mode="manual", priority="hoog"),
    ChecklistItem("bing_places_claimed", "lokaal", "Bing Places geclaimd en gecontroleerd", mode="manual"),
    ChecklistItem("directories_consistent", "lokaal", "Bedrijvengidsen en branchevermeldingen gecontroleerd op gelijke gegevens", mode="manual"),
    ChecklistItem("bing_webmaster", "lokaal", "Bing Webmaster Tools gekoppeld en sitemap ingediend", mode="manual",
                  description="ChatGPT Search leunt sterk op de Bing-index."),
    ChecklistItem("indexnow", "lokaal", "IndexNow ingesteld", mode="hybrid"),
]

ITEMS: dict[str, ChecklistItem] = {i.key: i for i in _ITEMS}
MANUAL_STATUSES = {"open", "afgerond", "nvt"}


def effective_status(item: ChecklistItem, auto: dict[str, Any] | None, manual_status: str | None,
                     is_webshop: bool) -> str:
    """'done' | 'open' | 'nvt'."""
    if item.applies_to == "webshop" and not is_webshop and manual_status not in {"afgerond", "open"}:
        return "nvt"
    if manual_status == "afgerond":
        return "done"
    if manual_status == "nvt":
        return "nvt"
    if manual_status == "open":
        return "open"
    if item.mode == "manual" or auto is None:
        return "open"
    status = auto.get("status")
    if status == "nvt":
        return "nvt"
    if status == "ok":
        return "done"
    return "open"


def catalog_fields(key: str, f1_issue_types: tuple[str, ...] | list[str] = ()) -> dict[str, Any]:
    """Plek van een checklistpunt in de scanlijst (scan_catalog).

    `code`: code van het punt ("S3.5", of de hoofdregel zelf, "B1"); `group`/`group_label`:
    hoofdregel ("S3", "Inhoud van de sitemap"). Alle drie None als de scanlijst het punt niet
    kent (Livegang). `f1_groups`: fase 1-hoofdregels van `f1_issue_types`, uniek, op volgorde
    van de scanlijst.
    """
    code = code_for(key)
    entry = ENTRIES.get(code) if code else None
    groups: dict[str, int] = {}
    for issue_type in f1_issue_types:
        f1_code = code_for(issue_type)
        f1_entry = ENTRIES.get(f1_code) if f1_code else None
        if f1_entry is not None and f1_entry.group not in groups:
            groups[f1_entry.group] = ENTRIES[f1_entry.group].rank
    return {
        "code": entry.code if entry else None,
        "group": entry.group if entry else None,
        "group_label": entry.group_label if entry else None,
        "f1_groups": sorted(groups, key=groups.__getitem__),
    }


def merge_checklist(
    auto_items: dict[str, Any] | None,
    states: dict[str, Any],
    *,
    is_webshop: bool,
    sections: list[tuple[str, str]] | None = None,
    items: list[ChecklistItem] | None = None,
) -> dict[str, Any]:
    """Combineer auto-resultaten (laatste scan van de fase) met handmatige states.

    `states`: item_key → object met manual_status, note, updated_at, updated_by
    en de Monday-koppeling (external_url, pushed_at).
    `sections`/`items`: catalogus van de fase (standaard fase 2).
    """
    auto_items = auto_items or {}
    catalog_sections = SECTIONS if sections is None else sections
    catalog_items = _ITEMS if items is None else items
    sections: list[dict[str, Any]] = []
    total_done = total_applicable = 0
    for section_key, section_label in catalog_sections:
        items_out: list[dict[str, Any]] = []
        done = applicable = 0
        for item in catalog_items:
            if item.section != section_key:
                continue
            state = states.get(item.key)
            manual_status = getattr(state, "manual_status", None) if state else None
            auto = auto_items.get(item.key)
            eff = effective_status(item, auto, manual_status, is_webshop)
            if eff != "nvt":
                applicable += 1
                if eff == "done":
                    done += 1
            items_out.append({
                "key": item.key,
                "label": item.label,
                "description": item.description or None,
                "mode": item.mode,
                "applies_to": item.applies_to,
                "priority": item.priority,
                "auto": auto,
                "manual_status": manual_status,
                "note": getattr(state, "note", None) if state else None,
                "updated_at": getattr(state, "updated_at", None) if state else None,
                "external_url": getattr(state, "external_url", None) if state else None,
                "pushed_at": getattr(state, "pushed_at", None) if state else None,
                "effective": eff,
                "f1_issue_types": list(item.f1_issue_types),
                **catalog_fields(item.key, item.f1_issue_types),
            })
        total_done += done
        total_applicable += applicable
        sections.append({
            "key": section_key,
            "label": section_label,
            "items": items_out,
            "done": done,
            "total": applicable,
        })
    return {
        "sections": sections,
        "done": total_done,
        "total": total_applicable,
        "percent": round(100 * total_done / total_applicable) if total_applicable else 0,
    }

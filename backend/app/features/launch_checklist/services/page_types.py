"""Paginatype bepalen: handmatige override → URL-regels → body-class/schema → LLM."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal, get_args
from urllib.parse import urlparse

from celery.exceptions import SoftTimeLimitExceeded
from pydantic import BaseModel

from app.core.config import settings
from app.features.launch_checklist.services.geo_extract import all_types
from app.features.launch_checklist.services.places import _slug, detect_place

logger = logging.getLogger(__name__)

PAGE_TYPES: dict[str, str] = {
    "home": "Homepage",
    "dienst": "Dienstpagina",
    "landing": "Landingspagina (dienst + plaats)",
    "product": "Productpagina",
    "categorie": "Categoriepagina",
    "blog": "Blog / artikel",
    "vacature": "Vacature",
    "over_ons": "Over ons / team",
    "contact": "Contact",
    "overzicht": "Overzichtspagina",
    "archief": "Archief (tag/auteur/paginatie)",
    "juridisch": "Juridisch (privacy/voorwaarden)",
    "overig": "Overig",
}

# Verwachte schema-types per paginatype; gelijk aan `EXPECTED_SCHEMA` in
# frontend/src/lib/launch-checklist.ts (wijzig ze samen). "A|B" = één van beide volstaat.
# Paginatypes die hier ontbreken hebben geen verwacht schema.
EXPECTED_SCHEMA: dict[str, list[str]] = {
    "home": ["Organization", "WebSite"],
    "dienst": ["Service", "BreadcrumbList"],
    "landing": ["Service", "BreadcrumbList"],
    "product": ["Product", "Brand", "BreadcrumbList"],
    "categorie": ["ItemList", "BreadcrumbList"],
    "blog": ["BlogPosting|Article", "Person", "BreadcrumbList"],
    "vacature": ["JobPosting", "BreadcrumbList"],
    "over_ons": ["Person", "BreadcrumbList"],
    "contact": ["BreadcrumbList"],
}

# Volgorde telt: eerste match wint.
_SEGMENT_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("archief", ("tag", "tags", "author", "auteur", "category", "categorie-blog")),
    ("juridisch", ("privacy", "privacyverklaring", "privacybeleid", "privacy-policy", "cookies",
                   "cookiebeleid", "cookie-policy", "algemene-voorwaarden", "voorwaarden",
                   "disclaimer", "terms", "terms-and-conditions", "leveringsvoorwaarden")),
    ("categorie", ("product-categorie", "product-category", "productcategorie", "collections",
                   "categorieen", "categories", "assortiment")),
    ("product", ("product", "producten", "products", "artikel-detail")),
    ("vacature", ("vacatures", "vacature", "werken-bij", "werkenbij", "jobs", "job", "careers",
                  "carriere", "carriere-bij", "vacancies")),
    ("blog", ("blog", "blogs", "nieuws", "news", "artikelen", "artikel", "kennisbank", "insights",
              "magazine", "tips", "kennis", "updates", "verhalen", "cases", "case")),
    ("dienst", ("diensten", "dienst", "services", "service", "behandelingen", "behandeling",
                "oplossingen", "wat-we-doen", "expertise", "expertises", "specialisaties",
                "werkzaamheden", "aanbod")),
    ("over_ons", ("over-ons", "over", "about", "about-us", "wie-zijn-wij", "ons-team", "team",
                  "over-mij", "het-team", "medewerkers")),
    ("contact", ("contact", "contact-opnemen", "contactgegevens")),
]
# Typen waarvan de sectie-index (bijv. /blog/) een overzicht is.
_INDEX_IS_OVERVIEW = {"product", "vacature", "blog", "dienst", "categorie"}

_BODY_CLASS_RULES: list[tuple[str, str]] = [
    ("single-product", "product"),
    ("tax-product_cat", "categorie"),
    ("post-type-archive-product", "overzicht"),
    ("template-product", "product"),
    ("template-collection", "categorie"),
    ("single-post", "blog"),
    ("single-vacature", "vacature"),
    ("single-vacatures", "vacature"),
    ("single-job_listing", "vacature"),
    ("tag ", "archief"),
    ("author ", "archief"),
    ("category ", "archief"),
    ("paged", "archief"),
]

_SCHEMA_RULES: list[tuple[set[str], str]] = [
    ({"JobPosting"}, "vacature"),
    ({"Product", "ProductGroup"}, "product"),
    # Geen generiek "Article": Rank Math/Yoast zetten dat op elke pagina.
    ({"BlogPosting", "NewsArticle"}, "blog"),
    ({"AboutPage"}, "over_ons"),
    ({"ContactPage"}, "contact"),
    ({"CollectionPage", "ItemList"}, "categorie"),
]

_PAGINATION_RE = re.compile(r"/page/\d+/?$|[?&](page|paged|p)=\d+", re.IGNORECASE)


def is_pagination(url: str) -> bool:
    return bool(_PAGINATION_RE.search(url))


def classify_by_rules(url: str, *, is_home: bool, signals: dict[str, Any] | None, jsonld: Any) -> str | None:
    if is_home:
        return "home"
    if is_pagination(url):
        return "archief"
    segments = [s for s in urlparse(url).path.lower().split("/") if s]
    for page_type, needles in _SEGMENT_RULES:
        for index, seg in enumerate(segments):
            if seg in needles:
                is_index = index == len(segments) - 1
                if page_type in _INDEX_IS_OVERVIEW and is_index:
                    return "overzicht"
                return page_type

    body = f" {(signals or {}).get('body_classes', '')} ".lower()
    for needle, page_type in _BODY_CLASS_RULES:
        if f" {needle}" in body:
            return page_type

    types = all_types(jsonld or [])
    for needles, page_type in _SCHEMA_RULES:
        if types & needles:
            return page_type
    return None


# Reeksregel: zoveel slugs met dezelfde stam vormen een reeks landingspagina's.
LANDING_SERIES_MIN = 3
_LANDING_SUFFIX_MAX_TOKENS = 4


def _last_segment(url: str) -> tuple[str, str]:
    """(bovenliggend pad, laatste segment) in kleine letters."""
    segments = [s for s in urlparse(url).path.lower().split("/") if s]
    if not segments:
        return "", ""
    return "/".join(segments[:-1]), segments[-1]


def find_landing_series(pages: list[Any]) -> list[Any]:
    """Pagina's die bij een reeks landingspagina's horen (bijv. /website-laten-maken-<plaats>/).

    Een stam telt als reeks wanneer minstens één pagina eindigt op een herkende
    plaatsnaam (`detect_place`) en er minstens `LANDING_SERIES_MIN` pagina's met
    dezelfde stam en hetzelfde bovenliggende pad zijn. Zo worden ook kleine
    plaatsen herkend die niet in de plaatsenlijst staan.
    """
    stems: set[tuple[str, str]] = set()
    for page in pages:
        place = detect_place(page)
        if not place:
            continue
        parent, segment = _last_segment(page.url)
        suffix = f"-{_slug(place)}"
        if segment.endswith(suffix) and len(segment) > len(suffix):
            stems.add((parent, segment[: -len(suffix)]))
    if not stems:
        return []

    members: dict[tuple[str, str], list[Any]] = {stem: [] for stem in stems}
    for page in pages:
        parent, segment = _last_segment(page.url)
        for stem_parent, stem in stems:
            if parent != stem_parent or not segment.startswith(stem + "-"):
                continue
            rest = segment[len(stem) + 1:]
            if rest and len(rest.split("-")) <= _LANDING_SUFFIX_MAX_TOKENS:
                members[(stem_parent, stem)].append(page)
    out: dict[int, Any] = {}
    for group in members.values():
        if len(group) >= LANDING_SERIES_MIN:
            out.update((id(page), page) for page in group)
    return list(out.values())


_LLM_INSTRUCTIONS = """Je classificeert pagina's van een Nederlandse bedrijfswebsite.
Kies per pagina precies één type uit: dienst, landing, product, categorie, blog, vacature, over_ons, contact, overzicht, juridisch, overig.
- dienst: algemene pagina over één dienst/behandeling/oplossing die het bedrijf aanbiedt, niet gericht op één plaats.
- landing: dienst gericht op één plaats, regio of provincie (bijv. /website-laten-maken-almere/, "Schilder in Ede").
- product: pagina over één product dat te koop is.
- categorie: overzicht van producten in een categorie.
- blog: artikel, nieuwsbericht, kennisbankartikel of case.
- vacature: één vacature.
- over_ons: over het bedrijf, team of een teamlid.
- overzicht: overzicht van meerdere diensten/blogs/vacatures.
Geef in `pages` voor elke pagina het `id` uit de invoer en het gekozen `type`."""

LLMPageType = Literal[
    "dienst", "landing", "product", "categorie", "blog", "vacature", "over_ons", "contact", "overzicht",
    "juridisch", "overig",
]
_LLM_ALLOWED = set(get_args(LLMPageType))
LLM_CHUNK_SIZE = 150
# Inclusief thinking (effort "low"): 150 pagina's × ~20 tokens ≈ 3000 tokens antwoord.
LLM_MAX_TOKENS = 8000


class _PageTypeLabel(BaseModel):
    id: str
    type: LLMPageType


class _PageTypeLabels(BaseModel):
    pages: list[_PageTypeLabel]


def classify_with_llm(items: list[dict[str, Any]], *, user_id: str | None = None) -> dict[str, str]:
    """items: [{id, url, title, h1}] → {id: type}. Faalt stil: een mislukt blok levert niets op.

    Claude met de bureausleutel (`resolve_model("page_types")`); `user_id` wordt niet meer
    gebruikt en blijft voor de aanroepers. Per blok van `LLM_CHUNK_SIZE` pagina's één aanroep,
    begrensd door `launch_scan_ai_timeout_seconds` / `launch_scan_ai_max_retries`.
    """
    del user_id
    if not items:
        return {}
    from app.services import anthropic as claude
    from app.services.ai_models import resolve_model

    model = resolve_model("page_types")
    out: dict[str, str] = {}
    for start in range(0, len(items), LLM_CHUNK_SIZE):
        chunk = items[start: start + LLM_CHUNK_SIZE]
        lines = [
            json.dumps({"id": str(i["id"]), "url": i["url"], "title": (i.get("title") or "")[:120],
                        "h1": (i.get("h1") or "")[:120]}, ensure_ascii=False)
            for i in chunk
        ]
        try:
            result = claude.parse_structured(
                system=_LLM_INSTRUCTIONS,
                prompt="\n".join(lines),
                output_model=_PageTypeLabels,
                effort="low",
                max_tokens=LLM_MAX_TOKENS,
                model=model,
                timeout=settings.launch_scan_ai_timeout_seconds,
                max_retries=settings.launch_scan_ai_max_retries,
            )
        except SoftTimeLimitExceeded:  # time-out van de taak: niet inslikken
            raise
        except claude.AnthropicServiceError as exc:  # geen sleutel / API-fout / afgekapt / ongeldig antwoord
            logger.warning("Paginatype-classificatie via Claude mislukt (%s): %s", exc.code, exc.message)
            continue
        except Exception as exc:  # onverwacht: de classificatie is een verrijking, nooit fataal
            logger.warning("Paginatype-classificatie via Claude mislukt: %s", exc)
            continue
        known = {str(i["id"]) for i in chunk}
        for label in result.parsed.pages:
            if label.id in known and label.type in _LLM_ALLOWED:
                out[label.id] = label.type
    return out

"""Modelregister: welk Claude-model elke AI-functie gebruikt.

Eén keuze voor het hele bureau, per functie opgeslagen in `ai_model_settings` en in te
stellen op Instellingen › Bureau › AI-modellen. Zonder opgeslagen waarde (of met een waarde
die niet met `claude-` begint) gebruikt een functie `DEFAULT_MODEL`.

Gebruik in een feature: `model = resolve_model("blog_text")` vlak voor de aanroep, en geef dat
mee aan `parse_structured` / `create_text` / `Agent(model=...)`. Kent Anthropic het model niet
(bv. een tikfout als `claude-foo`), dan probeert de client het één keer opnieuw met
`DEFAULT_MODEL` (zie `services/anthropic/client.py`).

`resolve_model` leest de tabel hooguit eens per `RESOLVE_CACHE_SECONDS` per proces, met een
eigen DB-sessie. Een DB-fout (ook: tabel bestaat nog niet) geeft `DEFAULT_MODEL`, geen crash.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AIModelSetting
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-sonnet-5-5"
MODEL_PREFIX = "claude-"

# Als de lijst van Anthropic niet op te halen is (geen sleutel, netwerkfout).
STATIC_AVAILABLE_MODELS: tuple[str, ...] = (
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-haiku-5-5",
    "claude-fable-5-2",
)

RESOLVE_CACHE_SECONDS = 30.0
AVAILABLE_CACHE_SECONDS = 3600.0
# Na een mislukte opvraging van de modellenlijst niet meteen opnieuw proberen.
AVAILABLE_ERROR_CACHE_SECONDS = 300.0


@dataclass(frozen=True)
class AIFunction:
    key: str
    label: str
    group: str


# Volgorde = volgorde op het scherm. Groepen staan in de volgorde waarin ze voor het eerst voorkomen.
FUNCTIONS: tuple[AIFunction, ...] = (
    # Content
    AIFunction("blog_text", "Blogtekst", "Content"),
    AIFunction("landing_page", "Landingspagina's", "Content"),
    AIFunction("seo_meta", "Metatitels en -omschrijvingen", "Content"),
    AIFunction("content_brief", "Content brief en concepttekst", "Content"),
    # Livegang
    AIFunction("page_types", "Paginatypes indelen", "Livegang (SEO/GEO-scan)"),
    AIFunction("launch_nulmeting", "Nulmetingrapport", "Livegang (SEO/GEO-scan)"),
    AIFunction("launch_geo", "GEO-rapport", "Livegang (SEO/GEO-scan)"),
    AIFunction("launch_quarterly", "Kwartaalrapport", "Livegang (SEO/GEO-scan)"),
    AIFunction("launch_content_analysis", "Contentanalyse", "Livegang (SEO/GEO-scan)"),
    AIFunction("launch_ai_review", "AI-beoordeling per pagina", "Livegang (SEO/GEO-scan)"),
    AIFunction("fix_prompt", "Fixprompt", "Livegang (SEO/GEO-scan)"),
    AIFunction("schema_markup", "Schema-markup", "Livegang (SEO/GEO-scan)"),
    AIFunction("content_page_topics", "Pagina vs top 10: onderwerpen", "Livegang (SEO/GEO-scan)"),
    AIFunction("content_page_rewrite", "Pagina verbeteren: herschrijven", "Livegang (SEO/GEO-scan)"),
    # Zoekwoorden
    AIFunction(
        "keyword_research",
        "Zoekwoordonderzoek, klantversie, clusters, themakaart en content gap",
        "Zoekwoorden",
    ),
    AIFunction("competitor_overview", "Concurrenten (domeinen en zoekwoorden indelen)", "Zoekwoorden"),
    AIFunction("keyword_detail", "Zoekwoorddetail", "Zoekwoorden"),
    AIFunction("keyword_suggestions", "Posities: zoekwoordvoorstellen ordenen", "Zoekwoorden"),
    # Concurrentie en vindbaarheid
    AIFunction("competitor_analysis", "Concurrentieanalyse", "Concurrentie en vindbaarheid"),
    AIFunction("competitor_monitor", "Advies bij wijzigingen (Monitoring)", "Concurrentie en vindbaarheid"),
    AIFunction("ai_visibility", "AI-zichtbaarheid", "Concurrentie en vindbaarheid"),
    AIFunction("google_updates", "Samenvatting Google-updates", "Concurrentie en vindbaarheid"),
    # Klant en rapportage
    AIFunction("customer_profile", "Klantprofiel aanvullen vanuit website", "Klant en rapportage"),
    AIFunction("monthly_report", "Maandrapport", "Klant en rapportage"),
    AIFunction("proposal", "Voorstel voor de klant", "Klant en rapportage"),
)

FUNCTION_KEYS: frozenset[str] = frozenset(f.key for f in FUNCTIONS)

_lock = threading.Lock()
_saved_cache: dict[str, str] | None = None
_saved_cache_at = 0.0
_available_cache: tuple[list[str], bool] | None = None
_available_cache_until = 0.0
_warned: set[tuple[str, str]] = set()


def is_accepted(model: str | None) -> bool:
    """Een opgeslagen waarde telt alleen als hij niet leeg is en met `claude-` begint."""
    value = (model or "").strip()
    return bool(value) and value.startswith(MODEL_PREFIX)


def _check_key(key: str) -> None:
    if key not in FUNCTION_KEYS:
        raise ValueError(f"Onbekende AI-functie: {key!r}")


def invalidate_cache() -> None:
    """Na opslaan: de volgende `resolve_model` leest de tabel opnieuw (alleen in dit proces)."""
    global _saved_cache, _saved_cache_at
    with _lock:
        _saved_cache = None
        _saved_cache_at = 0.0


def _load_saved() -> dict[str, str]:
    global _saved_cache, _saved_cache_at
    now = time.monotonic()
    with _lock:
        if _saved_cache is not None and now - _saved_cache_at < RESOLVE_CACHE_SECONDS:
            return _saved_cache
    try:
        db = SessionLocal()
        try:
            data = load_saved_models(db)
        finally:
            db.close()
    except Exception as exc:  # DB onbereikbaar of tabel ontbreekt: standaardmodel, niet crashen
        logger.warning("AI-modellen niet te lezen uit de database, standaardmodel gebruikt: %s", exc)
        return {}
    with _lock:
        _saved_cache = data
        _saved_cache_at = now
    return data


def resolve_model(key: str) -> str:
    """Het model voor functie `key`: de opgeslagen keuze, of `DEFAULT_MODEL`.

    Onbekende sleutel → ValueError (programmeerfout). Een opgeslagen waarde die niet met
    `claude-` begint (bv. nog een gpt-naam) wordt genegeerd, met een waarschuwing in de log.
    """
    _check_key(key)
    saved = (_load_saved().get(key) or "").strip()
    if not saved:
        return DEFAULT_MODEL
    if not is_accepted(saved):
        if (key, saved) not in _warned:
            _warned.add((key, saved))
            logger.warning(
                "AI-model %r voor %s is geen Claude-model; %s wordt gebruikt.", saved, key, DEFAULT_MODEL
            )
        return DEFAULT_MODEL
    return saved


# ---------------------------------------------------------------------------------------------
# Voor het scherm Instellingen › Bureau › AI-modellen
# ---------------------------------------------------------------------------------------------


def load_saved_models(db: Session) -> dict[str, str]:
    """Alle opgeslagen keuzes `{function_key: model}` (ook onbekende sleutels uit de tabel)."""
    rows = db.execute(select(AIModelSetting.function_key, AIModelSetting.model)).all()
    return {str(key): str(model) for key, model in rows}


def save_models(db: Session, models: dict[str, str | None], *, user_id: str | None) -> None:
    """Sla keuzes op: waarde gestript; leeg of None = rij weg (terug naar het standaardmodel).

    Onbekende sleutel → ValueError, en dan wordt niets opgeslagen. Leegt daarna de cache.
    """
    for key in models:
        _check_key(key)
    for key, raw in models.items():
        value = (raw or "").strip()
        row = db.get(AIModelSetting, key)
        if not value:
            if row is not None:
                db.delete(row)
            continue
        if row is None:
            db.add(AIModelSetting(function_key=key, model=value, updated_by=user_id))
        else:
            row.model = value
            row.updated_by = user_id
            # server_default geldt alleen bij insert; bij een update zelf bijwerken.
            row.updated_at = func.now()
    db.commit()
    invalidate_cache()


def available_models() -> tuple[list[str], bool]:
    """`(model-id's, uit_api)`. Uit de Models API, een uur gecachet; bij een fout de vaste lijst."""
    global _available_cache, _available_cache_until
    now = time.monotonic()
    with _lock:
        if _available_cache is not None and now < _available_cache_until:
            return _available_cache
    # Lazy: de client importeert dit module (DEFAULT_MODEL).
    from app.services.anthropic import client as claude

    try:
        ids = claude.list_model_ids()
        result: tuple[list[str], bool] = (ids, True) if ids else (list(STATIC_AVAILABLE_MODELS), False)
        ttl = AVAILABLE_CACHE_SECONDS if ids else AVAILABLE_ERROR_CACHE_SECONDS
    except Exception as exc:
        logger.warning("Modellenlijst van Anthropic niet op te halen, vaste lijst gebruikt: %s", exc)
        result = (list(STATIC_AVAILABLE_MODELS), False)
        ttl = AVAILABLE_ERROR_CACHE_SECONDS
    with _lock:
        _available_cache = result
        _available_cache_until = now + ttl
    return result


def overview(db: Session) -> dict[str, Any]:
    """Payload van `GET /api/settings/ai-models`.

    Per functie: `model` (opgeslagen, of None), `effective_model` (wat `resolve_model` geeft) en
    `valid` (niets opgeslagen, of een `claude-`-naam die, als de lijst uit de API komt, daarin staat).
    """
    saved = load_saved_models(db)
    available, from_api = available_models()
    available_set = set(available)
    functions: list[dict[str, Any]] = []
    for fn in FUNCTIONS:
        value = (saved.get(fn.key) or "").strip() or None
        accepted = is_accepted(value)
        if value is None:
            valid = True
        else:
            valid = accepted and (not from_api or value in available_set)
        functions.append({
            "key": fn.key,
            "label": fn.label,
            "group": fn.group,
            "model": value,
            "effective_model": value if accepted else DEFAULT_MODEL,
            "valid": valid,
        })
    groups = list(dict.fromkeys(fn.group for fn in FUNCTIONS))
    return {
        "functions": functions,
        "groups": groups,
        "default_model": DEFAULT_MODEL,
        "available_models": available,
        "available_models_source": "api" if from_api else "static",
    }

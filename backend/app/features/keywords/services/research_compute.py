"""Rekenregels van Zoekwoorden › Zoekwoordonderzoek, bij het lezen.

Puur: geen database, geen netwerk en geen instellingen. Werkt op de snapshot
(`ResearchSnapshot`) en de keuzes van de medewerker (`ResearchEdits`), zodat een verplaatsing,
vinkje of prioriteit direct meetelt in de aantallen, de landingspagina en de tegels.

Prioriteit (alleen regels): een score van 0–1 met twee helften.
- Belang: er is een dienst uit het profiel of de groep is lokaal (0,4), de intentie is
  commercieel of lokaal (0,3) en het volume op een log-schaal (0,3; 10.000/mnd = vol).
- Haalbaarheid: de mediaan-KD van de groep tegenover de DR van de klant (0,6) en het deel
  van de zoekwoorden dat al op positie ≤ 30 staat (0,4).
Score ≥ 0,6 = hoog, ≥ 0,4 = middel, anders laag. Een merkgroep krijgt geen prioriteit (None),
een niet-relevante groep altijd laag. Een keuze in `edits` wint altijd.

Landingspagina: merk → geen actie; niet relevant → niet voor klant; informatief → n
blogartikelen (n = verschillende parent topics, minstens 1); rankt de klant al met een pagina
(positie ≤ 50, de pagina met het meeste volume) → verbeteren (beste positie ≤ 20) of
herschrijven; anders een nieuwe pagina.
"""
from __future__ import annotations

import math
from statistics import median
from urllib.parse import urlparse

from app.features.customers.rankings import keyword_key
from app.features.keywords.research_schemas import (
    IMPROVE_MAX_POSITION,
    MAX_POSITION,
    TOP10,
    TOP30,
    Kpis,
    Landing,
    Priority,
    ResearchEdits,
    ResearchGroup,
    ResearchGroupOut,
    ResearchKeyword,
    ResearchKeywordOut,
    ResearchSnapshot,
)

# Gewichten en grenzen van de prioriteit.
IMPORTANCE_SERVICE = 0.4
IMPORTANCE_INTENT = 0.3
IMPORTANCE_VOLUME = 0.3
VOLUME_FULL = 10_000  # zoekvolume per maand waarbij het volumedeel vol is
FEASIBILITY_KD = 0.6
FEASIBILITY_TOP30 = 0.4
KD_DR_RANGE = 50  # KD 25 onder de DR = vol, 25 erboven = leeg
HIGH_FROM = 0.6
MEDIUM_FROM = 0.4
PRIORITY_RANK: dict[str | None, int] = {"hoog": 0, "middel": 1, "laag": 2, None: 3}


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


# --- verplaatsingen ----------------------------------------------------------------------------


def moves_of(snapshot: ResearchSnapshot, edits: ResearchEdits) -> dict[str, str]:
    """De geldige verplaatsingen: bestaand zoekwoord naar een bestaande, andere groep."""
    groups = {group.id for group in snapshot.groups}
    original = {keyword.key: keyword.group_id for keyword in snapshot.keywords}
    return {key: target for key, target in edits.moves.items()
            if key in original and target in groups and target != original[key]}


def members(snapshot: ResearchSnapshot, edits: ResearchEdits) -> dict[str, list[tuple[ResearchKeyword, bool]]]:
    """Per groep de zoekwoorden met `moved`, na de verplaatsingen."""
    moves = moves_of(snapshot, edits)
    out: dict[str, list[tuple[ResearchKeyword, bool]]] = {group.id: [] for group in snapshot.groups}
    for keyword in snapshot.keywords:
        target = moves.get(keyword.key, keyword.group_id)
        if target in out:
            out[target].append((keyword, keyword.key in moves))
    return out


# --- prioriteit --------------------------------------------------------------------------------


def importance(group: ResearchGroup, keywords: list[ResearchKeyword]) -> float:
    service = 1.0 if group.service or group.intent == "lokaal" else 0.0
    intent = 1.0 if group.intent in ("commercieel", "lokaal") else 0.0
    volume = sum(k.volume or 0 for k in keywords)
    volume_part = _clamp(math.log10(volume + 1) / math.log10(VOLUME_FULL + 1)) if volume > 0 else 0.0
    return IMPORTANCE_SERVICE * service + IMPORTANCE_INTENT * intent + IMPORTANCE_VOLUME * volume_part


def feasibility(keywords: list[ResearchKeyword], customer_dr: int | None) -> float:
    kds = [k.kd for k in keywords if k.kd is not None]
    if not kds:
        kd_part = 0.5
    elif customer_dr is None:
        kd_part = _clamp(1 - median(kds) / 100)
    else:
        kd_part = _clamp(0.5 + (customer_dr - median(kds)) / KD_DR_RANGE)
    top30 = sum(1 for k in keywords if k.position is not None and k.position <= TOP30) / len(keywords) \
        if keywords else 0.0
    return FEASIBILITY_KD * kd_part + FEASIBILITY_TOP30 * top30


def priority_auto(group: ResearchGroup, keywords: list[ResearchKeyword], customer_dr: int | None) -> Priority | None:
    if group.intent == "merk":
        return None
    if not group.relevant:
        return "laag"
    score = 0.5 * importance(group, keywords) + 0.5 * feasibility(keywords, customer_dr)
    if score >= HIGH_FROM:
        return "hoog"
    if score >= MEDIUM_FROM:
        return "middel"
    return "laag"


# --- landingspagina ----------------------------------------------------------------------------


def _path(url: str) -> str:
    parsed = urlparse(url if "://" in url else f"https://{url}")
    path = parsed.path or "/"
    return "Homepage" if path == "/" else path


def landing(group: ResearchGroup, keywords: list[ResearchKeyword]) -> Landing:
    if group.intent == "merk":
        return Landing(kind="none", label="Geen actie")
    if not group.relevant:
        return Landing(kind="not_for_customer", label="Niet voor klant")
    if group.intent == "informatief":
        topics = {keyword_key(k.parent_topic) for k in keywords if k.parent_topic}
        count = max(1, len(topics))
        return Landing(kind="blog", label=f"{count} blogartikel" if count == 1 else f"{count} blogartikelen",
                       count=count)
    weights: dict[str, list[int]] = {}  # url → [volume, aantal, beste positie]
    for keyword in keywords:
        if not keyword.url or keyword.position is None or keyword.position > MAX_POSITION:
            continue
        entry = weights.setdefault(keyword.url, [0, 0, keyword.position])
        entry[0] += keyword.volume or 0
        entry[1] += 1
        entry[2] = min(entry[2], keyword.position)
    if weights:
        url, (_volume, _count, best) = sorted(weights.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[1][2], kv[0]))[0]
        if best <= IMPROVE_MAX_POSITION:
            return Landing(kind="improve", url=url, label=f"{_path(url)} verbeteren")
        return Landing(kind="rewrite", url=url, label=f"{_path(url)} herschrijven")
    return Landing(kind="new_page", label="Nieuwe pagina")


# --- groepen en tegels -------------------------------------------------------------------------


def _keyword_out(keyword: ResearchKeyword, moved: bool) -> ResearchKeywordOut:
    return ResearchKeywordOut(key=keyword.key, keyword=keyword.keyword, volume=keyword.volume, kd=keyword.kd,
                              intents=list(keyword.intents), position=keyword.position, url=keyword.url,
                              best_competitor=keyword.best_competitor, sources=list(keyword.sources), moved=moved)


def default_included(group: ResearchGroup) -> bool:
    """Standaard mee naar de klant: relevant en geen merk."""
    return group.relevant and group.intent != "merk"


def sort_groups(groups: list[ResearchGroupOut]) -> list[ResearchGroupOut]:
    """Aangevinkt eerst, dan prioriteit hoog > middel > laag > None, dan volume aflopend."""
    return sorted(groups, key=lambda g: (not g.included, PRIORITY_RANK.get(g.priority, 3), -g.volume, g.name, g.id))


def groups_out(snapshot: ResearchSnapshot, edits: ResearchEdits) -> list[ResearchGroupOut]:
    """Alle groepen met aantallen, prioriteit, landingspagina en zoekwoorden (na de keuzes)."""
    per_group = members(snapshot, edits)
    out: list[ResearchGroupOut] = []
    for group in snapshot.groups:
        pairs = per_group.get(group.id, [])
        keywords = [keyword for keyword, _ in pairs]
        edit = edits.groups.get(group.id)
        auto = priority_auto(group, keywords, snapshot.customer_dr)
        override = edit.priority if edit is not None else None
        included = edit.included if edit is not None and edit.included is not None else default_included(group)
        ordered = sorted(pairs, key=lambda p: (p[0].volume is None, -(p[0].volume or 0), p[0].key))
        out.append(ResearchGroupOut(
            id=group.id,
            name=group.name,
            intent=group.intent,
            relevant=group.relevant,
            service=group.service,
            included=included,
            priority=override if override is not None else auto,
            priority_auto=auto,
            priority_overridden=override is not None,
            count=len(keywords),
            volume=sum(k.volume or 0 for k in keywords),
            top10=sum(1 for k in keywords if k.position is not None and k.position <= TOP10),
            landing=landing(group, keywords),
            keywords=[_keyword_out(keyword, moved) for keyword, moved in ordered],
        ))
    return sort_groups(out)


def kpis(groups: list[ResearchGroupOut]) -> Kpis:
    """De vier tegels: zoekwoorden in g groepen, zoekvolume, top 10 (x / n, %) en mee naar de klant."""
    keywords = sum(g.count for g in groups)
    top10 = sum(g.top10 for g in groups)
    included = [g for g in groups if g.included]
    return Kpis(
        keywords=keywords,
        groups=sum(1 for g in groups if g.count > 0),
        volume=sum(g.volume for g in groups),
        top10=top10,
        top10_pct=int(round(100 * top10 / keywords)) if keywords else 0,
        included_groups=sum(1 for g in included if g.count > 0),
        included_keywords=sum(g.count for g in included),
    )

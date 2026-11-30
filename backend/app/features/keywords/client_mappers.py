"""Klantversie van het zoekwoordonderzoek: de bevroren kopie bouwen, lezen en aanpassen.

Pure functies (geen database, geen netwerk). De kopie (`build_report`) komt uit dezelfde
rekenregels als het interne scherm (`research_compute.groups_out` op de snapshot en de keuzes),
zodat volgorde, prioriteit, aantallen en zoekwoorden gelijk zijn aan wat de medewerker zag:
- alleen aangevinkte groepen met zoekwoorden, in de volgorde van `groups_out`;
- volumes afgerond (`round_volume`): < 10 zoals het is, < 1000 op 10, anders op 100;
- per groep de top 10 zoekwoorden op volume en `more_count` voor de rest;
- per groep de top 3 concurrenten: hoe vaak een domein de beste concurrent is bij de
  zoekwoorden van de groep (klantdomein uitgesloten), dan de gemiddelde positie. De regel is
  feitelijk en wordt hier berekend, niet door Claude.
De teksten (intro, kans, uitleg en voorstel) zijn bij het maken leeg; de worker vult ze met
`apply_ai_texts`, de medewerker past ze aan met `apply_texts`.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.db.models import CustomerKeywordResearch, CustomerKeywordResearchClient, CustomerWebsite
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.customers.rankings import host_of
from app.features.keywords.client_schemas import (
    BLOCKED_NO_GROUPS,
    BLOCKED_NO_RESULT,
    BLOCKED_WRITING,
    CLIENT_TOP_COMPETITORS,
    CLIENT_TOP_KEYWORDS,
    ClientChance,
    ClientCompetitor,
    ClientGroup,
    ClientKeyword,
    ClientKpis,
    ClientReport,
    ClientStatus,
    ClientTextsPatch,
    ClientVersionOut,
)
from app.features.keywords.research_mappers import edits_of, snapshot_of
from app.features.keywords.research_schemas import ResearchGroupOut, ResearchSnapshot
from app.features.keywords.services import research_compute
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.work_queue.mappers import display_name

COMPETITOR_NOTE = "staat bovenaan bij {n} van de {count} zoekwoorden"


class UnknownTarget(ValueError):
    """Een aanpassing noemt een groep of concurrent die niet in de klantversie staat."""


# --- kleine regels ---------------------------------------------------------------------------


def round_volume(value: int | None) -> int | None:
    """< 10 zoals het is; < 1000 op 10; anders op 100 (half naar boven)."""
    if value is None:
        return None
    value = int(value)
    if value < 10:
        return value
    step = 10 if value < 1000 else 100
    return int(math.floor(value / step + 0.5)) * step


def prepared_name(email: str | None) -> str | None:
    """`display_name(email)` met een hoofdletter; None als onbekend."""
    name = display_name(email)
    return name[:1].upper() + name[1:] if name else None


def form_of_address(customer: CustomerWebsite) -> str:
    return customer.form_of_address if customer.form_of_address in ("je", "u") else "je"


def source_edits_of(research: CustomerKeywordResearch | None) -> dict[str, Any]:
    """De keuzes van het onderzoek in vaste vorm, om te vergelijken met de kopie."""
    return edits_of(research).model_dump(mode="json", exclude_none=True)


def report_of(row: CustomerKeywordResearchClient | None) -> ClientReport | None:
    return _model(ClientReport, row.content) if row is not None else None


def included_groups(groups: list[ResearchGroupOut]) -> list[ResearchGroupOut]:
    """Aangevinkte groepen met zoekwoorden, in de volgorde van `groups_out`."""
    return [group for group in groups if group.included and group.count > 0]


def current_groups(research: CustomerKeywordResearch | None) -> tuple[ResearchSnapshot | None, list[ResearchGroupOut]]:
    """De snapshot en de groepen zoals het interne scherm ze nu toont."""
    snapshot = snapshot_of(research)
    if snapshot is None:
        return None, []
    return snapshot, research_compute.groups_out(snapshot, edits_of(research))


# --- de kopie --------------------------------------------------------------------------------


def competitors_of(group: ResearchGroupOut, customer_domain: str) -> list[ClientCompetitor]:
    """Top 3 beste concurrenten van de groep (klantdomein uitgesloten), met een feitelijke regel."""
    own = host_of(customer_domain)
    positions: dict[str, list[int]] = defaultdict(list)
    for keyword in group.keywords:
        best = keyword.best_competitor
        if best is None or not best.domain:
            continue
        domain = host_of(best.domain) or best.domain
        if own and domain == own:
            continue
        positions[domain].append(int(best.position))
    ranked = sorted(positions.items(), key=lambda kv: (-len(kv[1]), sum(kv[1]) / len(kv[1]), kv[0]))
    return [ClientCompetitor(domain=domain, note=COMPETITOR_NOTE.format(n=len(found), count=group.count))
            for domain, found in ranked[:CLIENT_TOP_COMPETITORS]]


def _client_group(group: ResearchGroupOut, number: int, customer_domain: str) -> ClientGroup:
    top = group.keywords[:CLIENT_TOP_KEYWORDS]  # al gesorteerd op volume aflopend, onbekend onderaan
    return ClientGroup(
        id=group.id,
        number=number,
        name=group.name,
        priority=group.priority,
        volume=round_volume(group.volume) or 0,
        count=group.count,
        top10=group.top10,
        keywords=[ClientKeyword(keyword=k.keyword, volume=round_volume(k.volume), position=k.position) for k in top],
        more_count=max(0, group.count - len(top)),
        competitors=competitors_of(group, customer_domain),
    )


def build_report(
    snapshot: ResearchSnapshot,
    groups: list[ResearchGroupOut],
    customer: CustomerWebsite,
    *,
    positions_measured_at: datetime | None,
    prepared_by: str | None,
    prepared_at: datetime,
) -> ClientReport:
    """De bevroren klantversie met lege teksten. `groups`: uitvoer van `groups_out`."""
    chosen = included_groups(groups)
    domain = snapshot.customer_domain
    return ClientReport(
        customer_name=str(customer.name or ""),
        customer_domain=domain,
        prepared_by=prepared_by,
        prepared_at=prepared_at,
        country=snapshot.country or "nl",
        form_of_address=form_of_address(customer),
        positions_measured_at=as_utc(positions_measured_at),
        intro="",
        kpis=ClientKpis(
            volume=round_volume(sum(g.volume for g in chosen)) or 0,
            keywords=sum(g.count for g in chosen),
            top10=sum(g.top10 for g in chosen),
        ),
        chance=ClientChance(),
        groups=[_client_group(group, number, domain) for number, group in enumerate(chosen, start=1)],
    )


# --- teksten ---------------------------------------------------------------------------------


@dataclass
class ClientTexts:
    """De teksten van Claude, al gecontroleerd (`services/client_ai.py`)."""

    intro: str = ""
    chance: ClientChance = field(default_factory=ClientChance)
    groups: dict[str, tuple[str, str]] = field(default_factory=dict)  # group_id → (description, proposal)


def apply_ai_texts(report: ClientReport, texts: ClientTexts) -> ClientReport:
    """Zet de teksten van Claude in de kopie; onbekende groepen vervallen, een kans op een
    onbekende groep krijgt `group_id` None."""
    result = report.model_copy(deep=True)
    ids = {group.id for group in result.groups}
    result.intro = texts.intro
    chance = texts.chance.model_copy()
    if chance.group_id not in ids:
        chance.group_id = None
    result.chance = chance
    for group in result.groups:
        if group.id in texts.groups:
            group.description, group.proposal = texts.groups[group.id]
    return result


def apply_texts(report: ClientReport, patch: ClientTextsPatch) -> ClientReport:
    """De aanpassingen van de medewerker; gooit `UnknownTarget` bij een onbekende groep of
    concurrent. Alleen meegegeven velden wijzigen."""
    result = report.model_copy(deep=True)
    fields = patch.model_fields_set
    if "intro" in fields and patch.intro is not None:
        result.intro = patch.intro
    if "chance_title" in fields and patch.chance_title is not None:
        result.chance.title = patch.chance_title
    if "chance_text" in fields and patch.chance_text is not None:
        result.chance.text = patch.chance_text
    by_id = {group.id: group for group in result.groups}
    for group_id, change in (patch.groups or {}).items():
        group = by_id.get(group_id)
        if group is None:
            raise UnknownTarget(f"Onbekende groep: {group_id}.")
        if change.description is not None:
            group.description = change.description
        if change.proposal is not None:
            group.proposal = change.proposal
        competitors = {competitor.domain: competitor for competitor in group.competitors}
        for domain, note in (change.competitor_notes or {}).items():
            if domain not in competitors:
                raise UnknownTarget(f"Onbekende concurrent in groep {group_id}: {domain}.")
            competitors[domain].note = note
    return result


# --- het interne antwoord --------------------------------------------------------------------


def blocked_reason(
    row: CustomerKeywordResearchClient | None,
    snapshot: ResearchSnapshot | None,
    groups: list[ResearchGroupOut],
) -> str | None:
    """Waarom "Klantversie maken" nu niet kan; None als het kan."""
    if row is not None and row.status == "writing":
        return BLOCKED_WRITING
    if snapshot is None:
        return BLOCKED_NO_RESULT
    if not included_groups(groups):
        return BLOCKED_NO_GROUPS
    return None


def is_outdated(row: CustomerKeywordResearchClient | None, research: CustomerKeywordResearch | None) -> bool:
    """Het onderzoek is na de kopie opnieuw voltooid of de keuzes zijn gewijzigd."""
    if row is None or row.content is None or research is None:
        return False
    if as_utc(research.completed_at) != as_utc(row.source_completed_at):
        return True
    return source_edits_of(research) != (row.source_edits or {})


def to_version_out(
    row: CustomerKeywordResearchClient | None,
    research: CustomerKeywordResearch | None,
    *,
    blocked: str | None,
) -> ClientVersionOut:
    """Het antwoord voor één klant; zonder rij status `idle`."""
    research_completed_at = as_utc(research.completed_at) if research is not None else None
    if row is None:
        return ClientVersionOut(status="idle", research_completed_at=research_completed_at,
                                can_start=blocked is None, blocked_reason=blocked)
    status: ClientStatus = _choice(row.status, ClientStatus) or "failed"
    return ClientVersionOut(
        status=status,
        error=row.error_message,
        warning=row.warning,
        share_token=row.share_token,
        shared_at=as_utc(row.shared_at),
        created_at=as_utc(row.created_at),
        updated_at=as_utc(row.updated_at),
        content=report_of(row),
        research_completed_at=research_completed_at,
        outdated=is_outdated(row, research),
        can_start=blocked is None,
        blocked_reason=blocked,
    )

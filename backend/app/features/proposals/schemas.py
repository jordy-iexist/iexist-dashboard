"""Vormen van de voorstellen (akkoordlijst): intern (`ProposalSummary`, `ProposalDetail`) en
openbaar (`PublicProposal`). De velden volgen het vaste contract met de frontend; de openbare
vorm bevat geen kaart-ids, e-mailadressen, verbruik of andere interne gegevens."""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ProposalStatus = Literal["writing", "concept", "shared", "answered", "failed"]
ProposalChoice = Literal["akkoord", "niet_akkoord", "vraag"]
ProposalResolution = Literal["akkoord", "niet_akkoord"]
WorkKind = Literal["ctr", "techniek", "content", "links", "update", "rapport"]
CardStatus = Literal["kans", "voorstel", "todo", "doing", "review", "done", "removed"]


class ProposalCounts(BaseModel):
    total: int
    # Keuze akkoord.
    akkoord: int
    niet_akkoord: int
    # Keuze vraag, ook als hij al is afgehandeld.
    vraag: int
    # Nog geen keuze.
    pending: int
    # Keuze vraag zonder `resolved_at`.
    open_questions: int


class ProposalSummary(BaseModel):
    id: str
    customer_id: str
    customer_name: str
    status: ProposalStatus
    reply_by: date | None = None
    # Gedeeld en de reactiedatum ligt vóór vandaag (Europe/Amsterdam).
    overdue: bool
    shared_at: datetime | None = None
    submitted_at: datetime | None = None
    created_by_name: str | None = None
    created_at: datetime
    counts: ProposalCounts


class ProposalItemCard(BaseModel):
    status: CardStatus
    title: str
    assignee_name: str | None = None
    resolved_by_source: bool
    # Vingerafdruk van de kaart wijkt af van die bij het aanmaken van het voorstel.
    changed: bool


class ProposalItem(BaseModel):
    id: str
    position: int
    work_item_id: str | None = None
    category: WorkKind
    category_label: str
    title: str
    description: str
    current_text: str
    proposed_text: str
    impact: str
    choice: ProposalChoice | None = None
    comment: str | None = None
    chosen_at: datetime | None = None
    resolution: ProposalResolution | None = None
    resolved_by_name: str | None = None
    resolved_at: datetime | None = None
    # Null als de kaart niet meer bestaat.
    card: ProposalItemCard | None = None


class ProposalDetail(ProposalSummary):
    intro: str
    share_token: str
    submitted_name: str | None = None
    error_message: str | None = None
    warning: str | None = None
    updated_at: datetime
    # Aanspreekvorm van de klant, voor het voorbeeld van de klantpagina.
    form_of_address: Literal["je", "u"] = "je"
    items: list[ProposalItem] = Field(default_factory=list)


class OkResponse(BaseModel):
    ok: bool = True


# --- openbaar -----------------------------------------------------------------------


class PublicProposalItem(BaseModel):
    id: str
    position: int
    category: WorkKind
    category_label: str
    title: str
    description: str
    current_text: str
    proposed_text: str
    impact: str
    choice: ProposalChoice | None = None
    comment: str | None = None


class PublicProposal(BaseModel):
    customer_name: str
    form_of_address: Literal["je", "u"]
    # Deel van het e-mailadres vóór de @, met hoofdletter.
    prepared_by: str | None = None
    created_on: date
    reply_by: date | None = None
    intro: str
    state: Literal["open", "submitted"]
    submitted_at: datetime | None = None
    submitted_name: str | None = None
    items: list[PublicProposalItem] = Field(default_factory=list)


class PublicChoiceOut(BaseModel):
    id: str
    choice: ProposalChoice | None = None
    comment: str | None = None
    chosen_at: datetime | None = None


# --- verzoeken ----------------------------------------------------------------------
# Bewust ruime types: de router controleert alles zelf, zodat een fout een platte Nederlandse
# zin geeft in plaats van de standaard validatielijst. Alleen meegestuurde velden tellen
# (`model_fields_set`).


class ProposalCreate(BaseModel):
    customer_id: Any = None
    card_ids: Any = None


class ProposalUpdate(BaseModel):
    """`intro` alleen bij `concept`; `reply_by` ("YYYY-MM-DD" of null) bij `concept` of `shared`."""

    intro: Any = None
    reply_by: Any = None


class ShareBody(BaseModel):
    shared: Any = None
    reply_by: Any = None


class ItemUpdate(BaseModel):
    """Alleen meegestuurde velden tellen; null bij `title` = niet wijzigen, bij de andere
    velden = leegmaken."""

    title: Any = None
    description: Any = None
    current_text: Any = None
    proposed_text: Any = None
    impact: Any = None


class ResolveBody(BaseModel):
    resolution: Any = None


class PublicChoiceBody(BaseModel):
    choice: Any = None
    comment: Any = None


class PublicSubmitBody(BaseModel):
    name: Any = None

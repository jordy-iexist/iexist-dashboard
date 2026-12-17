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
PointGroup = Literal["scan", "suggestion", "section"]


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
    # Tellers over de onderdelen van de huidige ronde.
    counts: ProposalCounts
    # Huidige ronde: 1 = het eerste voorstel, 2 of hoger = een aanvulling na een akkoord.
    round: int = 1


class ProposalRound(BaseModel):
    """Een afgeronde eerdere ronde (de datums en naam van toen)."""

    round: int
    shared_at: datetime | None = None
    submitted_at: datetime | None = None
    submitted_name: str | None = None


class ProposalItemCard(BaseModel):
    status: CardStatus
    title: str
    assignee_name: str | None = None
    resolved_by_source: bool
    # Vingerafdruk van de kaart wijkt af van die bij het aanmaken van het voorstel.
    changed: bool
    # Alleen bij een paginakaart (bron site_changes); anders null. `content_page_id`: de pagina in
    # de laatste voltooide fase 3-scan (null als die er niet is); `page_url`: de URL van de pagina.
    content_page_id: str | None = None
    page_url: str | None = None


class ProposalPointOption(BaseModel):
    """Eén punt op de paginakaart, om te kiezen (vinkje)."""

    key: str
    label: str
    # scan (actiepunt), suggestion (AI-voorstel) of section (overgenomen sectie).
    group: PointGroup | None = None


class ProposalPointText(BaseModel):
    """De tekst bij één gekozen punt: Nu + Voorstel, of Aanpak."""

    key: str
    label: str
    current_text: str = ""
    proposed_text: str = ""
    approach: str = ""
    # Uit de kaart; null als het punt niet meer op de kaart staat.
    group: PointGroup | None = None
    # c3-sleutel (`issue_type` of `item_key`) uit de kaart, voor `?punt=` op de contentpagina;
    # null als het punt niet meer op de kaart staat of de kaart nog geen `ref.type` heeft.
    type_key: str | None = None
    # Keuze van de klant voor dit punt, en de afhandeling van een vraag (zoals bij een onderdeel).
    choice: ProposalChoice | None = None
    comment: str | None = None
    chosen_at: datetime | None = None
    resolution: ProposalResolution | None = None
    resolved_at: datetime | None = None
    # Ronde van het punt; `locked`: uit een eerdere ronde (vast); `done`: zo'n eerder punt is in
    # Aanpassingen doorgevoerd.
    round: int = 1
    locked: bool = False
    done: bool = False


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
    # Alleen bij een paginakaart (bron site_changes); anders null:
    # - `available_points`: alle punten die nu op de kaart staan (de vinkjes);
    # - `point_keys`: de gekozen punten (zonder eigen keuze de scope van de kaart, anders alle);
    # - `points`: de tekst per punt (null zolang Claude niet geschreven heeft); vervangt dan
    #   `current_text` en `proposed_text`;
    # - `points_changed`: de keuze wijkt af van de punten in `points` ("Je keuze is gewijzigd").
    # Met `points` kiest de klant per punt; `choice`, `comment`, `resolution` en `resolved_at` van
    # het onderdeel zijn dan een samenvatting (een vraag als er een punt met een vraag is, anders
    # akkoord als er een punt akkoord is, anders niet akkoord).
    available_points: list[ProposalPointOption] | None = None
    point_keys: list[str] | None = None
    points: list[ProposalPointText] | None = None
    points_changed: bool = False
    # Ronde waarin het onderdeel voor het laatst iets nieuws kreeg. `locked`: uit een eerdere
    # ronde (niets meer te kiezen of te bewerken); een aangevuld onderdeel is niet locked, maar
    # zijn eerdere punten wel. `done`: eerder onderdeel zonder punten waarvan de kaart op Klaar staat.
    round: int = 1
    locked: bool = False
    done: bool = False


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
    # Afgeronde eerdere rondes, oudste eerst.
    rounds: list[ProposalRound] = Field(default_factory=list)


class OkResponse(BaseModel):
    ok: bool = True


# --- openbaar -----------------------------------------------------------------------


class PublicProposalPoint(BaseModel):
    # Sleutel van het punt, voor het opslaan van de keuze per punt.
    key: str
    label: str
    current_text: str = ""
    proposed_text: str = ""
    approach: str = ""
    choice: ProposalChoice | None = None
    comment: str | None = None
    # Uitkomst na een afgehandelde vraag (anders gelijk aan de keuze akkoord/niet akkoord).
    outcome: ProposalResolution | None = None
    round: int = 1
    # Uit een eerdere ronde: niets meer te kiezen. `done`: in Aanpassingen doorgevoerd.
    locked: bool = False
    done: bool = False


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
    # Wat we op deze pagina aanpassen; gevuld = de klantpagina laat Nu en Voorstel weg en de klant
    # kiest per punt (`choice` en `comment` van het onderdeel zijn dan een samenvatting).
    points: list[PublicProposalPoint] | None = None
    outcome: ProposalResolution | None = None
    round: int = 1
    # Uit een eerdere ronde (niets meer te kiezen); een aangevuld onderdeel is niet locked, maar
    # zijn eerdere punten wel. `done`: eerder onderdeel zonder punten waarvan het werk klaar is.
    locked: bool = False
    done: bool = False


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
    # Huidige ronde en de afgeronde eerdere rondes (oudste eerst). `submitted_*` en `reply_by`
    # horen bij de huidige ronde.
    round: int = 1
    rounds: list[ProposalRound] = Field(default_factory=list)


class PublicPointChoice(BaseModel):
    key: str
    choice: ProposalChoice | None = None
    comment: str | None = None


class PublicChoiceOut(BaseModel):
    id: str
    choice: ProposalChoice | None = None
    comment: str | None = None
    chosen_at: datetime | None = None
    # Alleen bij een onderdeel met punten: de keuze per punt (in de volgorde van de punten).
    points: list[PublicPointChoice] | None = None


# --- verzoeken ----------------------------------------------------------------------
# Bewust ruime types: de router controleert alles zelf, zodat een fout een platte Nederlandse
# zin geeft in plaats van de standaard validatielijst. Alleen meegestuurde velden tellen
# (`model_fields_set`).


class ProposalCreate(BaseModel):
    customer_id: Any = None
    card_ids: Any = None


class AddCardsBody(BaseModel):
    """Kans-kaarten van dezelfde klant als nieuwe onderdelen aan een voorstel in `concept`."""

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
    velden = leegmaken. `points`: lijst `{key, label?, current_text?, proposed_text?,
    approach?}` voor punten die al in `points` staan; per punt tellen alleen de meegestuurde
    velden (null bij `label` = niet wijzigen, bij de andere = leegmaken)."""

    title: Any = None
    description: Any = None
    current_text: Any = None
    proposed_text: Any = None
    impact: Any = None
    points: Any = None


class PointsBody(BaseModel):
    """De gekozen punten van een onderdeel (paginakaart): minstens één itemsleutel van de kaart."""

    point_keys: Any = None


class ExtendBody(BaseModel):
    """Aanvullen: `points` = onderdeel-id → nieuwe punt-sleutels (paginakaart in Te doen of
    Bezig), `card_ids` = Kans-kaarten van dezelfde klant."""

    points: Any = None
    card_ids: Any = None


class ExtendPointOption(ProposalPointOption):
    """Een punt dat er bij een aanvulling bij kan."""

    # Zat al in het onderdeel en de klant ging er niet mee akkoord (na keuze of na afhandeling van
    # een vraag); het staat nog op de kaart, buiten de scope. Kiezen = opnieuw voorleggen.
    previously_rejected: bool = False


class ExtendPageOption(BaseModel):
    item_id: str
    title: str
    points: list[ExtendPointOption] = Field(default_factory=list)


class ExtendCardOption(BaseModel):
    id: str
    title: str
    category: WorkKind
    category_label: str
    is_page_card: bool


class ExtendOptions(BaseModel):
    pages: list[ExtendPageOption] = Field(default_factory=list)
    cards: list[ExtendCardOption] = Field(default_factory=list)


class ResolveBody(BaseModel):
    resolution: Any = None


class PublicChoiceBody(BaseModel):
    choice: Any = None
    comment: Any = None


class PublicSubmitBody(BaseModel):
    name: Any = None

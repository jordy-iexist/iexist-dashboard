from datetime import datetime
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field

WorkStatus = Literal["kans", "voorstel", "todo", "doing", "review", "done"]
WorkSource = Literal["scan", "analysis", "search_console", "site_changes", "manual"]
WorkKind = Literal["ctr", "techniek", "content", "links", "update", "rapport"]
WorkSeverity = Literal["hoog", "middel", "laag"]
WorkEffort = Literal["klein", "middel", "groot"]
ProposalStatus = Literal["writing", "concept", "shared", "answered", "failed"]
ProposalChoice = Literal["akkoord", "niet_akkoord", "vraag"]


class WorkCardProposal(BaseModel):
    """Het open voorstel waar de kaart in zit (zie `proposals/services/state.py`)."""

    id: str
    status: ProposalStatus
    # Alleen gevuld bij status answered.
    choice: ProposalChoice | None = None
    # Answered, keuze vraag, nog niet afgehandeld.
    open_question: bool = False


class CardPoints(BaseModel):
    """Aantallen op een paginakaart per groep, en binnen de scope (de gekozen punten)."""

    # Actiepunten uit de fase 3-scan.
    scan: int = 0
    # AI-tekstvoorstellen.
    suggestion: int = 0
    # Overgenomen secties (Verbeteren).
    section: int = 0
    # Open punten binnen de scope; null zonder scope (dan telt alles, `item_count`).
    in_scope: int | None = None
    # Punten van deze kaart in een lopende aanvulling van een voorstel (de klant beslist nog);
    # null zonder lopende aanvulling. Ze tellen niet mee in `in_scope`.
    pending: int | None = None


class Card(BaseModel):
    id: str
    customer_id: str
    customer_name: str
    source: WorkSource
    kind: WorkKind
    # Zonder aantal; de frontend zet `item_count` en `unit` erachter.
    title: str
    item_count: int
    # Enkelvoud of meervoud bij `item_count`; null bij een eigen taak.
    unit: str | None = None
    severity: WorkSeverity
    # Leeg op de kaart = middel.
    effort: WorkEffort
    # Impact (ernst) × gemak (moeite): 1, 2, 3, 4, 6 of 9. De kolom Kans staat hierop.
    score: int
    status: WorkStatus
    position: float
    assignee_id: str | None = None
    assignee_name: str | None = None
    has_note: bool
    resolved_by_source: bool
    done_at: datetime | None = None
    created_at: datetime
    # Alleen voor een kaart in een open onderdeel van een voorstel; anders null.
    proposal: WorkCardProposal | None = None
    # Het nieuwste voorstel waar de kaart in zat, als ze niet (meer) in een open onderdeel zit
    # (bijv. na akkoord in Te doen); alleen voor de snelkoppeling, telt niet als "in voorstel".
    last_proposal: WorkCardProposal | None = None
    # Alleen bij een paginakaart (bron site_changes); anders null.
    points: CardPoints | None = None


class CardItem(BaseModel):
    key: str
    title: str
    url: str | None = None
    path: str | None = None
    severity: str | None = None
    # Alleen bij een paginakaart: scan, suggestion of section (`ref.group`); anders null.
    group: Literal["scan", "suggestion", "section"] | None = None
    # Alleen bij een paginakaart: de c3-sleutel (`issue_type` of `item_key`, `ref.type`) voor
    # `?punt=` op de contentpagina; null bij een oude kaart of een andere bron.
    type_key: str | None = None


class ScanLink(BaseModel):
    source: Literal["scan"] = "scan"
    customer_id: str
    phase: int
    issue_type: str


class AnalysisLink(BaseModel):
    source: Literal["analysis"] = "analysis"
    customer_id: str
    analysis_id: str
    keyword_id: str


class SearchConsoleLink(BaseModel):
    source: Literal["search_console"] = "search_console"
    customer_id: str


class SiteChangesLink(BaseModel):
    source: Literal["site_changes"] = "site_changes"
    customer_id: str
    url: str
    # `LaunchContentPage.id` in de laatste voltooide fase 3-scan met dezelfde `url_key`, voor de
    # contentpagina (`livegang/seo-geo/{customer_id}/content/pagina/{content_page_id}`); null =
    # niet gevonden, dan linkt de kaart naar Aanpassingen.
    content_page_id: str | None = None


SourceLink = Annotated[
    Union[ScanLink, AnalysisLink, SearchConsoleLink, SiteChangesLink],
    Field(discriminator="source"),
]


class CardDetail(Card):
    note: str | None = None
    items: list[CardItem] = Field(default_factory=list)
    # Gekozen itemsleutels uit een voorstel (paginakaart); null = alle punten. Items buiten de
    # scope blijven open als kans en komen na Klaar terug op een nieuwe kaart.
    scope_keys: list[str] | None = None
    # Sleutels van punten op deze kaart in een lopende aanvulling van een voorstel (open ronde 2
    # of later: geschreven, concept, gedeeld, of beantwoord met een open vraag), buiten de scope.
    # Na het akkoord van de klant staan ze in `scope_keys`; anders komen ze terug als kans.
    pending_keys: list[str] = Field(default_factory=list)
    # Waar de bron staat; null bij een eigen taak.
    source_link: SourceLink | None = None
    done_by_name: str | None = None
    created_by_name: str | None = None


class BoardColumn(BaseModel):
    status: WorkStatus
    label: str
    count: int
    cards: list[Card]


class BoardTotals(BaseModel):
    kans: int
    voorstel: int
    todo: int
    doing: int
    review: int
    done: int
    # Open kaarten zonder medewerker (binnen de filters), kansen en voorstellen inbegrepen.
    unassigned: int


class BoardCustomer(BaseModel):
    id: str
    name: str
    open_count: int


class BoardUser(BaseModel):
    id: str
    name: str
    email: str
    open_count: int


class BoardResponse(BaseModel):
    week_start: datetime
    columns: list[BoardColumn]
    totals: BoardTotals
    customers: list[BoardCustomer]
    users: list[BoardUser]


class UserOption(BaseModel):
    id: str
    name: str
    email: str


class PageCard(BaseModel):
    """De open paginakaart van één pagina (`GET /page-card`), voor "Voorstel maken" vanaf de
    pagina (Aanpassingen en de contentpagina)."""

    id: str
    status: WorkStatus
    # Zonder aantal, zoals op het bord ("Content verbeteren /pad").
    title: str
    # Alleen als de kaart in een open onderdeel van een voorstel zit; anders null.
    proposal: WorkCardProposal | None = None


class PageCardResponse(BaseModel):
    # Null als er voor deze pagina geen open paginakaart is.
    card: PageCard | None = None


# --- verzoeken ----------------------------------------------------------------------
# Bewust ruime types: de router controleert soort, status, ernst, moeite en titel zelf, zodat
# een fout een platte Nederlandse zin geeft in plaats van de standaard validatielijst.


class CardCreate(BaseModel):
    title: Any = None
    customer_id: Any = None
    kind: Any = None
    status: Any = None
    assignee_id: Any = None
    note: Any = None
    severity: Any = None
    effort: Any = None


class CardUpdate(BaseModel):
    """Alleen meegestuurde velden tellen (`model_fields_set`): `assignee_id: null` en
    `note: null` wissen de waarde, weggelaten velden blijven ongemoeid. Bij de overige velden
    is null hetzelfde als weglaten. `severity` mag alleen op een eigen taak, `effort` op elke
    kaart. Bij `status: "kans"` tellen `after_id` en `before_id` niet (die kolom staat op score)."""

    status: Any = None
    after_id: str | None = None
    before_id: str | None = None
    assignee_id: str | None = None
    note: str | None = None
    title: Any = None
    kind: Any = None
    severity: Any = None
    effort: Any = None


class OkResponse(BaseModel):
    ok: bool = True

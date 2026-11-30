"""Contract van Zoekwoordonderzoek › Klantversie (per klant) en de openbare link.

De klantversie is een bevroren kopie van de aangevinkte groepen van het zoekwoordonderzoek,
met teksten die Claude schrijft en de medewerker daarna aanpast:
1. `ClientReport`: de vorm van `customer_keyword_research_client.content` én de body van de
   openbare route `GET /api/keywords/research-share/{token}`. Bevat uitsluitend wat de klant
   mag zien: geen KD, DR, CPC, units, tokens, intentie of landingspagina-codes.
2. `ClientVersionOut`: het interne antwoord van GET, POST start, PATCH texts en POST share.
3. `ClientTextsPatch` en `ShareBody`: de bodies.

Volumes zijn afgerond (`client_mappers.round_volume`); tijdstippen zijn UTC.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.features.keywords.research_schemas import Priority

ClientStatus = Literal["idle", "writing", "ready", "failed"]
FormOfAddress = Literal["je", "u"]

# Grenzen van de kopie.
CLIENT_TOP_KEYWORDS = 10  # zoekwoorden per groep in de tabel "Waar mensen op zoeken"
CLIENT_TOP_COMPETITORS = 3  # concurrenten per groep onder "Wie staat er nu bovenaan?"
MAX_TEXT_CHARS = 2000  # per tekstveld (ook bij aanpassen)

BLOCKED_NO_RESULT = "Er is nog geen resultaat van het zoekwoordonderzoek."
BLOCKED_NO_GROUPS = "Er staan geen groepen aangevinkt."
BLOCKED_WRITING = "De teksten worden nog geschreven."

CLAUDE_FAILED_WARNING = "Claude kon de teksten niet schrijven; vul ze zelf in."


# --- ClientReport ----------------------------------------------------------------------------


class ClientKpis(BaseModel):
    volume: int = 0  # afgerond, alleen meegenomen groepen
    keywords: int = 0
    top10: int = 0


class ClientChance(BaseModel):
    group_id: str | None = None
    title: str = ""
    text: str = ""


class ClientKeyword(BaseModel):
    keyword: str
    volume: int | None = None  # afgerond
    position: int | None = None  # positie van de klant (≤ 50), None = niet gevonden


class ClientCompetitor(BaseModel):
    domain: str
    note: str


class ClientGroup(BaseModel):
    id: str
    number: int  # 1, 2, 3, ... in de volgorde van het interne scherm
    name: str
    priority: Priority | None = None
    volume: int = 0  # afgerond
    count: int = 0
    top10: int = 0
    keywords: list[ClientKeyword] = Field(default_factory=list)  # top 10 op volume
    more_count: int = 0
    competitors: list[ClientCompetitor] = Field(default_factory=list)  # hoogstens 3
    description: str = ""
    proposal: str = ""


class ClientReport(BaseModel):
    customer_name: str
    customer_domain: str
    prepared_by: str | None = None
    prepared_at: datetime
    country: str = "nl"
    form_of_address: FormOfAddress = "je"
    positions_measured_at: datetime | None = None
    intro: str = ""
    kpis: ClientKpis = Field(default_factory=ClientKpis)
    chance: ClientChance = Field(default_factory=ClientChance)
    groups: list[ClientGroup] = Field(default_factory=list)


# --- Intern ----------------------------------------------------------------------------------


class ClientVersionOut(BaseModel):
    status: ClientStatus
    error: str | None = None
    warning: str | None = None
    share_token: str | None = None
    shared_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    content: ClientReport | None = None
    research_completed_at: datetime | None = None
    outdated: bool = False  # onderzoek opnieuw voltooid of keuzes gewijzigd sinds de kopie
    can_start: bool = False
    blocked_reason: str | None = None


def _trim(value: str | None) -> str | None:
    return value.strip() if isinstance(value, str) else value


class GroupTextsPatch(BaseModel):
    description: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    proposal: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    competitor_notes: dict[str, str] | None = None

    _strip = field_validator("description", "proposal", mode="before")(_trim)

    @field_validator("competitor_notes")
    @classmethod
    def _notes(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        cleaned = {domain: note.strip() for domain, note in value.items()}
        if any(len(note) > MAX_TEXT_CHARS for note in cleaned.values()):
            raise ValueError(f"Een concurrentregel mag hoogstens {MAX_TEXT_CHARS} tekens zijn.")
        return cleaned


class ClientTextsPatch(BaseModel):
    """Alles optioneel; alleen meegegeven velden wijzigen. Strings worden getrimd."""

    intro: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    chance_title: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    chance_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    groups: dict[str, GroupTextsPatch] | None = None

    _strip = field_validator("intro", "chance_title", "chance_text", mode="before")(_trim)


class ShareBody(BaseModel):
    shared: bool

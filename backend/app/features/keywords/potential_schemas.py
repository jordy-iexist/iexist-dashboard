"""Contract van het scherm Zoekwoorden › Omzetpotentieel (per klant).

Per zoekwoord (PRT, Search Console en Ahrefs samengevoegd, plus nieuwe-paginakansen uit
Zoekwoordkansen): wat stijgen naar een doelpositie oplevert in extra bezoek,
aanvragen en euro's per maand, gedeeld door de uren werk ("€ per uur werk"). Niets van de
berekening wordt opgeslagen; alleen de aannames en de eigen doelen/uren per zoekwoord staan in
`customer_keyword_potential`. De rekenregels staan in `services/potential_compute.py`, de
CTR-curve in `services/potential_ctr.py`.

Conventies:
- Percentages zijn **fracties 0–1** (1,5% = 0.015), ook in de PATCH van de aannames.
- Bedragen in euro, afgerond op centen; bezoek als geheel getal, aanvragen op 2 decimalen.
- Zoekwoorden worden vergeleken met `rankings.keyword_key` (casefold + witruimte).
- Soort klant (`business_model`): "leads" (bezoek → aanvraag → klant × waarde nieuwe klant) of
  "webshop" (bezoek → bestelling × gemiddelde orderwaarde). Bij "webshop" telt aanvraag → klant
  als 100%; de opgeslagen `lead_to_client` blijft bewaard voor als je terugwisselt. De velden
  heten bij beide soorten hetzelfde (`leads` = aanvragen of bestellingen, `client_value_eur` =
  waarde nieuwe klant of gemiddelde orderwaarde).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# --- standaardwaarden en grenzen -------------------------------------------------------------

DEFAULT_VISIT_TO_LEAD = 0.015
DEFAULT_LEAD_TO_CLIENT = 0.25
DEFAULT_CTR_MODE = "own"
DEFAULT_BUSINESS_MODEL = "leads"

TARGET_MIN, TARGET_MAX = 1, 20
HOURS_MIN, HOURS_MAX = 0.5, 200.0
CLIENT_VALUE_MAX = 100_000_000.0

CtrMode = Literal["own", "standard"]
BusinessModel = Literal["leads", "webshop"]
CurveSource = Literal["own", "standard"]
# Waarom de standaardcurve geldt (None bij een eigen curve).
CurveReason = Literal["chosen", "not_configured", "token_expired", "no_property", "error", "no_data"]
AssumptionSource = Literal["default", "custom"]
# Soort klant: "profile" = volgt het webshop-vinkje uit het klantprofiel.
BusinessModelSource = Literal["profile", "custom"]
PrtState = Literal["ok", "not_configured", "not_tracked", "error"]
# "no_prt": geen enkele rij uit welke bron dan ook (de naam is gebleven van toen er alleen PRT was).
PotentialState = Literal["ok", "no_prt"]
# Bronnen van een rij: ProRankTracker, Search Console, Ahrefs en een Zoekwoordkans (nieuwe pagina).
Source = Literal["prt", "gsc", "ahrefs", "opportunity"]
# "ranking": de site rankt of het zoekwoord wordt gevolgd; "new_page": kans uit Zoekwoordkansen.
RowKind = Literal["ranking", "new_page"]
# "page": een bestaande pagina; "new_page": een nieuwe-paginakans; "no_page": een zoekwoord zonder
# bekende pagina (bijv. een PRT-zoekwoord zonder positie).
PageKind = Literal["page", "new_page", "no_page"]
SourceStateValue = Literal[
    "ok", "not_configured", "not_tracked", "token_expired", "no_property", "not_fetched", "none", "error",
]
WorkQueueMode = Literal["keywords", "pages"]


# --- opgeslagen vorm -------------------------------------------------------------------------


class Assumptions(BaseModel):
    """De aannames zoals gebruikt (opgeslagen waarde, anders de standaard)."""

    visit_to_lead: float = DEFAULT_VISIT_TO_LEAD
    lead_to_client: float = DEFAULT_LEAD_TO_CLIENT
    client_value_eur: float | None = None
    ctr_mode: CtrMode = DEFAULT_CTR_MODE
    business_model: BusinessModel = DEFAULT_BUSINESS_MODEL

    @property
    def effective_lead_to_client(self) -> float:
        """Aanvraag → klant zoals gerekend: 1.0 bij een webshop (er is geen aanvraag)."""
        return 1.0 if self.business_model == "webshop" else self.lead_to_client


class Override(BaseModel):
    """Eigen doel en/of uren voor één zoekwoord; None = de regel."""

    target: int | None = Field(default=None, ge=TARGET_MIN, le=TARGET_MAX)
    hours: float | None = Field(default=None, ge=HOURS_MIN, le=HOURS_MAX)


# --- verzoeken -------------------------------------------------------------------------------


class AssumptionsUpdate(BaseModel):
    """PATCH …/potential/assumptions. Alleen meegestuurde velden veranderen.

    Fracties 0–1 (1,5% = 0.015). `null` zet een veld terug op de standaard (bij
    `client_value_eur`: leeg). `ctr_mode`: "own" (eigen Search Console-curve, met terugval) of
    "standard". `business_model`: "leads" of "webshop"; `null` = terug naar het klantprofiel.
    """

    visit_to_lead: float | None = Field(default=None, ge=0, le=1)
    lead_to_client: float | None = Field(default=None, ge=0, le=1)
    client_value_eur: float | None = Field(default=None, ge=0, le=CLIENT_VALUE_MAX)
    ctr_mode: CtrMode | None = None
    business_model: BusinessModel | None = None


class KeywordUpdate(BaseModel):
    """PATCH …/potential/keywords/{keyword_key}. Alleen meegestuurde velden veranderen.

    `target` 1–20 (geheel), `hours` 0,5–200. `null` zet het veld terug op de regel.
    """

    target: int | None = Field(default=None, ge=TARGET_MIN, le=TARGET_MAX)
    hours: float | None = Field(default=None, ge=HOURS_MIN, le=HOURS_MAX)


# --- antwoord: GET /api/keywords/customers/{cid}/potential -----------------------------------


class AssumptionSources(BaseModel):
    """Per aanname: "default" (standaardwaarde) of "custom" (zelf ingesteld).

    `business_model`: "profile" (uit het klantprofiel) of "custom".
    """

    visit_to_lead: AssumptionSource = "default"
    lead_to_client: AssumptionSource = "default"
    client_value_eur: AssumptionSource = "default"
    ctr_mode: AssumptionSource = "default"
    business_model: BusinessModelSource = "profile"


class AssumptionsOut(Assumptions):
    sources: AssumptionSources = Field(default_factory=AssumptionSources)


class CurveInfo(BaseModel):
    """De CTR-curve die gebruikt is.

    `values[i]` is de CTR (fractie) op positie i+1, voor positie 1–20; dalend (nooit hoger dan
    de positie ervoor). `own_positions`: hoeveel posities uit eigen data komen (de rest uit de
    standaardcurve). Bij `source = "standard"` staat in `reason`/`message` waarom.
    """

    source: CurveSource = "standard"
    mode: CtrMode = DEFAULT_CTR_MODE
    values: list[float] = Field(default_factory=list)
    own_positions: int = 0
    min_impressions: int = 0
    days: int = 0
    property: str | None = None  # Search Console-property, bijv. "sc-domain:klant.nl"
    property_label: str | None = None  # bijv. "klant.nl"
    reason: CurveReason | None = None
    message: str | None = None


class PotentialRow(BaseModel):
    key: str
    keyword: str
    volume: int | None = None
    position: int | None = None  # nu, 1–100; None = niet in de top 100 ("–")
    target: int
    target_default: int
    target_custom: bool = False
    hours: float
    hours_default: float
    hours_custom: bool = False
    ctr_now: float = 0.0
    ctr_target: float = 0.0
    visits: int = 0
    leads: float = 0.0
    value_eur: float | None = None  # None zonder "waarde nieuwe klant"
    per_hour_eur: float | None = None  # None zonder waarde, of bij waarde 0
    rank: int | None = None  # 1, 2 of 3 voor de top 3
    url: str | None = None  # de pagina die rankt (PRT, dan Search Console, dan Ahrefs); None bij een kans
    sources: list[Source] = Field(default_factory=list)  # alle bronnen waarin het zoekwoord voorkomt
    volume_estimated: bool = False  # True: volume ≈ vertoningen ÷ 3 uit Search Console ("≈")
    kind: RowKind = "ranking"


class PotentialPage(BaseModel):
    """Eén groep in de weergave "Per pagina".

    Eén groep per genormaliseerde URL (host zonder www, kleine letters, zonder query en zonder
    slash aan het eind). Een nieuwe-paginakans en een zoekwoord zonder pagina zijn elk een eigen
    groep. `keys` verwijst naar `rows[].key` (in de volgorde van de rijen). Bezoek, aanvragen en
    waarde zijn opgeteld; `hours` is het hoogste aantal uren van de zoekwoorden met winst (zonder
    winst: van alle zoekwoorden), niet te bewerken. `per_hour_eur` = waarde ÷ uren. Gesorteerd op
    € per uur (aflopend, zonder winst onderaan); de eerste drie met winst krijgen `rank` 1–3.
    """

    key: str  # genormaliseerde URL, of "new:{keyword_key}" / "none:{keyword_key}"
    kind: PageKind = "page"
    url: str | None = None  # de volledige URL zoals eerst gezien; None bij new_page/no_page
    path: str | None = None  # bijv. "/diensten/seo/"; None bij new_page/no_page
    label: str  # het pad, "Nieuwe pagina · {zoekwoord}" of "Geen pagina · {zoekwoord}"
    keys: list[str] = Field(default_factory=list)
    keyword_count: int = 0
    visits: int = 0
    leads: float = 0.0
    value_eur: float | None = None
    hours: float = 0.0
    per_hour_eur: float | None = None
    rank: int | None = None


class SourceState(BaseModel):
    """Toestand van één bron. `keywords` = het aantal rijen in `rows` met deze bron.

    prt: ok | not_configured | not_tracked | error. gsc: ok | not_configured | token_expired |
    no_property | error. ahrefs: ok | not_configured | not_fetched | error (bij `ok` kan `message`
    zeggen dat vernieuwen mislukte en de vorige stand getoond wordt). opportunities: ok | none
    (nog geen Zoekwoordkansen-run).
    """

    state: SourceStateValue = "ok"
    message: str | None = None
    keywords: int = 0


class SourceStates(BaseModel):
    prt: SourceState = Field(default_factory=SourceState)
    gsc: SourceState = Field(default_factory=SourceState)
    ahrefs: SourceState = Field(default_factory=SourceState)
    opportunities: SourceState = Field(default_factory=SourceState)
    ahrefs_fetched_at: datetime | None = None  # laatste geslaagde Ahrefs-ophaling
    ahrefs_units: int = 0  # units van die ophaling


class Totals(BaseModel):
    """Som over de rijen met winst (`visits > 0`); `keywords` = het aantal van die rijen."""

    keywords: int = 0
    visits: int = 0
    leads: float = 0.0
    value_eur: float | None = None
    hours: float = 0.0
    avg_per_hour_eur: float | None = None


class Kpis(BaseModel):
    total_value_eur: float | None = None
    extra_visits: int = 0
    extra_leads: float = 0.0
    best_per_hour_eur: float | None = None
    best_keyword: str | None = None


class Example(BaseModel):
    """De som uitgeschreven voor de bovenste rij (kaart "Berekening").

    `lead_to_client` is de gebruikte waarde: 1.0 bij een webshop.
    """

    keyword: str
    volume: int
    position: int | None = None
    target: int
    ctr_now: float
    ctr_target: float
    visits: int
    visit_to_lead: float
    leads: float
    lead_to_client: float
    client_value_eur: float | None = None
    value_eur: float | None = None
    hours: float
    per_hour_eur: float | None = None
    business_model: BusinessModel = DEFAULT_BUSINESS_MODEL


class KeywordPotentialOverview(BaseModel):
    """Antwoord van GET en van beide PATCH-endpoints.

    `state = "no_prt"`: er zijn geen rijen uit welke bron dan ook (zie `prt_state`/`prt_message` en
    `source_states`); dan lege rijen en `pages`. `source_states` geeft per bron de toestand.
    `has_value = False`: "waarde nieuwe klant" ontbreekt; de €-velden zijn dan None en
    `value_message` zegt het. Beide zijn meldingen, geen fouten (altijd 200).
    """

    state: PotentialState = "ok"
    customer_domain: str = ""
    prt_state: PrtState = "ok"
    prt_message: str | None = None
    has_value: bool = False
    value_message: str | None = None
    assumptions: AssumptionsOut = Field(default_factory=AssumptionsOut)
    curve: CurveInfo = Field(default_factory=CurveInfo)
    kpis: Kpis = Field(default_factory=Kpis)
    rows: list[PotentialRow] = Field(default_factory=list)  # € per uur aflopend
    totals: Totals = Field(default_factory=Totals)
    example: Example | None = None
    pages: list[PotentialPage] = Field(default_factory=list)  # weergave "Per pagina"
    source_states: SourceStates = Field(default_factory=SourceStates)
    fetched_at: datetime | None = None


# --- POST …/potential/work-queue -------------------------------------------------------------


class WorkQueueRequest(BaseModel):
    """Body van POST …/potential/work-queue (optioneel; zonder body = "keywords").

    "keywords": de top 3 zoekwoorden; "pages": de top 3 pagina's.
    """

    mode: WorkQueueMode = "keywords"



class WorkQueueResult(BaseModel):
    created: int = 0
    skipped: int = 0
    titles: list[str] = Field(default_factory=list)  # titels van de aangemaakte kaarten
    skipped_titles: list[str] = Field(default_factory=list)

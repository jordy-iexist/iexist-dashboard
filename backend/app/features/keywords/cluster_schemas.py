"""Contract van het scherm Clusters (zoekwoordclusters & kannibalisatie, per klant).

Het antwoord van `/api/keywords/customers/{cid}/clusters` (`ClustersOverview`), één-op-één met
de types in `frontend/src/lib/keyword-clusters.ts`. De ruwe run-uitkomst in de kolom `data` van
`customer_keyword_clusters` heeft geen eigen schema: die komt uit
`services/cluster_compute.build_raw` en wordt door `build_view` omgezet naar de velden hieronder.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# none = nog nooit gedraaid (alleen in het antwoord, nooit in de tabel). pending (router) →
# running (worker) → completed of failed. Bij failed blijft `data` van de vorige geslaagde run staan.
ClustersStatus = Literal["none", "pending", "running", "completed", "failed"]
ACTIVE_CLUSTER_STATUSES: frozenset[str] = frozenset({"pending", "running"})

ClustersGscState = Literal["ok", "no_property", "not_configured", "error"]
ClusterKeywordStatus = Literal["ok", "wrong_page", "cannibalization", "no_ranking"]
ClusterIssueType = Literal["cannibalization", "wrong_page"]


class ClustersWeek(BaseModel):
    """Eén volle week (ma–zo); oud → nieuw."""

    key: str  # "2026-W40"
    label: str  # "wk 40"
    start: str  # maandag, "2026-09-28"


class ClustersSummary(BaseModel):
    keyword_count: int = 0  # gevolgd (ProRankTracker) + Search Console
    tracked_count: int = 0  # waarvan gevolgd in ProRankTracker
    cluster_count: int = 0  # zonder het restcluster "Overig"
    page_count: int = 0  # unieke doelpagina's in de clusters (zonder "Overig")
    cannibalization_count: int = 0  # alleen open problemen
    wrong_page_count: int = 0  # alleen open problemen
    skipped_keywords: list[str] = Field(default_factory=list)  # altijd leeg (geen Ahrefs meer)


class CompetingPages(BaseModel):
    """De twee belangrijkste pagina's bij kannibalisatie ("8 ↔ 14", "/seo ↔ /blog/…")."""

    # In de praktijk altijd een getal; None alleen als Search Console geen positie gaf.
    positions: list[int | None] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)


class ClusterKeyword(BaseModel):
    keyword: str
    keyword_key: str
    volume: int | None = None  # zoekvolume per maand (ProRankTracker); None bij alleen Search Console
    impressions: int | None = None  # vertoningen in Search Console over 90 dagen
    clicks: int | None = None  # klikken in Search Console over 90 dagen
    position: int | None = None  # None = geen ranking (PRT top 100 / Search Console ≤ 50)
    ranking_url: str | None = None  # eigen pagina waarmee het zoekwoord nu rankt
    target_page: str | None = None  # doelpagina; None = nog geen geschikte pagina
    tracked: bool = False  # gevolgd in ProRankTracker
    status: ClusterKeywordStatus  # opgeloste problemen tellen niet mee
    competing: CompetingPages | None = None  # alleen bij cannibalization
    issue_key: str | None = None  # sleutel van het open probleem


class Cluster(BaseModel):
    id: str  # slug van de naam; restcluster "overig" (altijd onderaan)
    name: str
    is_rest: bool = False
    target_url: str | None = None  # eerste van `pages`; None = nog geen doelpagina ("nieuwe pagina")
    pages: list[str] = Field(default_factory=list)  # doelpagina's, meeste zoekwoorden eerst
    keyword_count: int = 0
    volume_total: int = 0
    impressions_total: int = 0
    avg_position: float | None = None
    score: int = 0  # 0–100, open problemen tellen mee
    open_issue_count: int = 0
    keywords: list[ClusterKeyword] = Field(default_factory=list)  # volume, daarna vertoningen aflopend


class ClusterIssueWeek(BaseModel):
    week_key: str
    label: str
    url: str | None = None  # bovenste pagina van die week; None = geen gegevens
    position: float | None = None
    impressions: int | None = None


class ClusterIssue(BaseModel):
    key: str  # 16 hex, URL-veilig
    type: ClusterIssueType
    cluster_id: str
    keyword: str
    title: str
    explanation: str
    advice: str | None = None  # None als Claude niet beschikbaar was
    urls: list[str] = Field(default_factory=list)  # wrong_page: [rankende URL, doelpagina]
    weeks: list[ClusterIssueWeek] = Field(default_factory=list)  # alleen bij kannibalisatie
    resolved: bool = False
    task_id: str | None = None  # id van de WorkItem-kaart na "Maak taak"


class ClustersOverview(BaseModel):
    """Antwoord van GET, POST start, POST resolve en POST task."""

    status: ClustersStatus
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    ahrefs_units: int | None = None  # verbruik van de laatste geslaagde run (sinds de indeling op onderwerp 0)
    max_units: int = 0  # plafond per run (`settings.ahrefs_clusters_max_units`; niet meer gebruikt)
    gsc_state: ClustersGscState | None = None  # None zolang er geen voltooide run is
    gsc_message: str | None = None
    weeks: list[ClustersWeek] = Field(default_factory=list)  # leeg als gsc_state != ok
    summary: ClustersSummary = Field(default_factory=ClustersSummary)
    clusters: list[Cluster] = Field(default_factory=list)
    issues: list[ClusterIssue] = Field(default_factory=list)  # open én opgeloste

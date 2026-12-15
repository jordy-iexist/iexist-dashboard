"""Request- en responsemodellen van Automatische scans (`/api/scan-schedules`) en de meldingen
(`/api/notifications`).

Tijden van de planning staan als "HH:MM" in Europe/Amsterdam; datumtijden in de response zijn
ISO 8601 in UTC. Weekdag: 0 = maandag … 6 = zondag. De velden van `ScheduleUpdate` zijn
bewust ruim getypeerd: de router controleert de combinatie zelf en geeft 400 met een
Nederlandse melding (geen 422).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

ScanType = Literal[
    "seo_phase1", "seo_phase2", "seo_phase3", "seo_phase4",
    "keyword_competitors", "content_gap", "competitor_analysis", "monthly_report",
]
Cadence = Literal["weekly", "biweekly", "monthly", "quarterly"]
Group = Literal["seo_geo", "keywords", "reporting"]
LastStatus = Literal["queued", "completed", "failed", "skipped"]
FixedKey = Literal["sitemap_monitor", "ai_visibility", "competitor_monitor"]
FixedControl = Literal["toggle", "frequency"]
NotificationKind = Literal["scan_completed", "scan_failed", "scan_skipped"]


class ScheduleItem(BaseModel):
    scan_type: ScanType
    label: str
    group: Group
    enabled: bool
    cadence: Cadence
    weekday: Optional[int] = None
    day_of_month: Optional[int] = None
    time_of_day: str
    allowed_cadences: list[Cadence]
    available: bool
    unavailable_reason: Optional[str] = None
    cost_hint: Optional[str] = None
    next_run_at: Optional[datetime] = None
    retry_until: Optional[datetime] = None
    last_run_at: Optional[datetime] = None
    last_status: Optional[LastStatus] = None
    last_message: Optional[str] = None
    last_link: Optional[str] = None


class FixedItem(BaseModel):
    """Eén vaste ronde (vast tijdstip voor alle klanten, los van de hoofdschakelaar).

    - `value`: de stand per klant zoals gekozen; toggle "on"/"off", frequency
      "weekly"/"monthly"/"off". Los van de noodrem en de koppeling.
    - `options`: de keuzes voor `value`.
    - `available` / `unavailable_reason`: kan de ronde voor deze klant draaien (noodrem in de
      config, koppeling, nulmeting of eerste meting)? Uitzetten kan altijd.
    - `enabled`: draait echt (`value` aan én beschikbaar). `description` is dan het vaste
      tijdstip, anders "Uit".
    """

    key: FixedKey
    label: str
    description: str
    enabled: bool
    link: str
    control: FixedControl
    value: str
    options: list[str]
    available: bool
    unavailable_reason: Optional[str] = None


class ScheduleOverview(BaseModel):
    customer_website_id: str
    auto_scans_enabled: bool
    timezone: str = "Europe/Amsterdam"
    schedules: list[ScheduleItem]
    fixed: list[FixedItem]


class MasterSwitchUpdate(BaseModel):
    enabled: bool


class ScheduleUpdate(BaseModel):
    enabled: bool
    cadence: str
    weekday: Optional[int] = None
    day_of_month: Optional[int] = None
    time_of_day: str


class FixedUpdate(BaseModel):
    """PUT …/fixed/{key}. Ruim getypeerd: de router geeft 400 met een Nederlandse melding."""

    value: str


class NotificationItem(BaseModel):
    id: str
    customer_website_id: Optional[str] = None
    customer_name: Optional[str] = None
    kind: NotificationKind
    title: str
    body: Optional[str] = None
    link: Optional[str] = None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationItem]
    unread: int


class NotificationsSeen(BaseModel):
    unread: int = 0

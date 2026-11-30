"""De score van Zoekwoorden › Zoekwoordkansen: drie delen, gewichten, CTR-curve en tegels.

Puur: geen database, geen netwerk en geen instellingen. Wordt bij het lezen gebruikt (de
mapper), zodat een nieuw gewicht direct de volgorde verandert zonder nieuwe run.

Delen (elk 0–100):
- verkeer (`traffic`): traffic potential (anders volume) op een log-schaal ten opzichte van de
  hoogste in de lijst;
- haalbaarheid (`feasibility`): 60% KD tegenover de DR van de klant, plus een bonus voor de
  huidige positie (≤ 20 hoog, 21–50 middel, geen of verder laag) en voor een bestaande pagina;
- waarde (`value`): 70% CPC op een log-schaal (vol bij `CPC_FULL_EUR`), plus 30 als het
  zoekwoord bij een dienst uit het klantprofiel (of "Lokaal") hoort.

Score: gewogen meetkundig gemiddelde `100 × Π (max(deel, 1) / 100) ^ (gewicht / 100)`. Eén zwak
deel trekt de score dus sterk omlaag ("verkeer × haalbaarheid × waarde").
"""
from __future__ import annotations

import math

from app.features.keywords.opportunity_schemas import (
    ACTION_BY_TYPE,
    LATER_BELOW,
    Components,
    Kpis,
    OpportunityItem,
    ScoreWeights,
)

# Haalbaarheid.
KD_SHARE = 0.6  # aandeel van KD tegenover DR
KD_NEUTRAL = 50  # basis zonder KD
POSITION_BONUS_HIGH = 25  # positie ≤ 20
POSITION_BONUS_MID = 15  # positie 21–50
POSITION_BONUS_LOW = 5  # geen positie of verder dan 50
PAGE_BONUS = 15  # er rankt al een pagina

# Waarde.
CPC_SHARE = 70
CPC_FULL_EUR = 10.0  # vanaf deze CPC is het CPC-deel vol
SERVICE_BONUS = 30

# Vaste CTR-curve per positie (aandeel klikken in Google, organisch; gangbare
# gemiddelden uit openbare CTR-onderzoeken, afgerond). Buiten de top 20: 0.
CTR_BY_POSITION: dict[int, float] = {
    1: 0.28, 2: 0.157, 3: 0.11, 4: 0.08, 5: 0.072, 6: 0.051, 7: 0.04, 8: 0.032, 9: 0.028, 10: 0.025,
    11: 0.015, 12: 0.013, 13: 0.011, 14: 0.01, 15: 0.009, 16: 0.008, 17: 0.007, 18: 0.006, 19: 0.005, 20: 0.005,
}
# Het doel voor "extra verkeer": naar positie 5.
TARGET_POSITION = 5
EXTRA_TRAFFIC_MAX_POSITION = 20


def _clamp(value: float) -> int:
    return int(round(min(100.0, max(0.0, value))))


def traffic_basis(item: OpportunityItem) -> int:
    """Traffic potential, anders volume, anders 0."""
    if item.traffic_potential is not None:
        return max(0, item.traffic_potential)
    return max(0, item.volume or 0)


def max_traffic(items: list[OpportunityItem]) -> int:
    return max((traffic_basis(item) for item in items), default=0)


def traffic_component(item: OpportunityItem, max_value: int) -> int:
    if max_value <= 0:
        return 0
    return _clamp(100 * math.log10(1 + traffic_basis(item)) / math.log10(1 + max_value))


def feasibility_component(item: OpportunityItem, customer_dr: int | None) -> int:
    if item.kd is None:
        base = KD_NEUTRAL
    elif customer_dr is None:
        base = 100 - item.kd
    else:
        base = min(100, max(0, 50 + customer_dr - item.kd))
    position = item.position
    if position is not None and position <= 20:
        bonus = POSITION_BONUS_HIGH
    elif position is not None and position <= 50:
        bonus = POSITION_BONUS_MID
    else:
        bonus = POSITION_BONUS_LOW
    return _clamp(KD_SHARE * base + bonus + (PAGE_BONUS if item.url else 0))


def value_component(item: OpportunityItem) -> int:
    cpc = item.cpc_eur or 0.0
    part = 0.0
    if cpc > 0:
        part = CPC_SHARE * min(1.0, math.log10(1 + cpc) / math.log10(1 + CPC_FULL_EUR))
    return _clamp(part + (SERVICE_BONUS if item.service else 0))


def components(item: OpportunityItem, *, max_value: int, customer_dr: int | None) -> Components:
    return Components(
        traffic=traffic_component(item, max_value),
        feasibility=feasibility_component(item, customer_dr),
        value=value_component(item),
    )


def score(parts: Components, weights: ScoreWeights) -> int:
    """`100 × Π (max(deel, 1) / 100) ^ (gewicht / 100)`, afgerond op een geheel getal."""
    product = 1.0
    for value, weight in ((parts.traffic, weights.traffic), (parts.feasibility, weights.feasibility),
                          (parts.value, weights.value)):
        product *= (max(value, 1) / 100) ** (weight / 100)
    return _clamp(100 * product)


def action(kind: str, value: int) -> str:
    """De actie bij het type; onder `LATER_BELOW` "later"."""
    if value < LATER_BELOW:
        return "later"
    return ACTION_BY_TYPE.get(kind, "later")


def ctr(position: int | None) -> float:
    return CTR_BY_POSITION.get(position, 0.0) if position is not None else 0.0


def extra_traffic(volume: int | None, position: int | None) -> float:
    """Extra bezoekers per maand bij positie 5: volume × (CTR(5) − CTR(positie)).

    Alleen voor posities 6–20; op positie ≤ 5, zonder positie of zonder volume 0.
    """
    if not volume or position is None or position <= TARGET_POSITION or position > EXTRA_TRAFFIC_MAX_POSITION:
        return 0.0
    return volume * (ctr(TARGET_POSITION) - ctr(position))


def kpis(items: list[OpportunityItem]) -> Kpis:
    """De vier tegels: aantal kansen, snelle winst, extra verkeer top 20 en de waarde in euro."""
    traffic = 0.0
    value = 0.0
    for item in items:
        extra = extra_traffic(item.volume, item.position)
        traffic += extra
        value += extra * (item.cpc_eur or 0.0)
    return Kpis(
        opportunities=len(items),
        quick_wins=sum(1 for item in items if item.type == "quick_win"),
        extra_traffic=int(round(traffic)),
        estimated_value_eur=int(round(value)),
    )

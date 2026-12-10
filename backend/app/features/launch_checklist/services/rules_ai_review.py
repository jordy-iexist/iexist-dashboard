"""Regels op de AI-beoordeling per pagina (nulmeting, "ronde 7"): `facts["ai_review"]`.

De gebruiker start de beoordeling zelf voor gekozen pagina's (`worker/ai_review.py`); per pagina
zet de taak `facts["ai_review"]` (zie `services/ai_review.py`). Zonder dat gegeven, of met
`status: "failed"`, geven deze regels niets. De taak roept aan het eind
`generate_ai_review_issues` aan en vervangt de actiepunten van `TYPES` alleen voor de pagina's
van die run.

Wordt geïmporteerd door `issues.py` (na de helpers daar); importeer de regels via dat bestand.
"""
from __future__ import annotations

from typing import Any, Iterable

from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.issues import Issue, _issue, fact

TYPES: dict[str, dict[str, str]] = {
    "spelling_errors": {"label": "Spel- en grammaticafouten", "category": "content"},
    "ai_content_likely": {"label": "Hoog AI-contentniveau (inschatting)", "category": "content"},
    "low_relevance": {"label": "Lage relevantie van de content", "category": "content"},
}
SINCE: dict[str, int] = {issue_type: 8 for issue_type in TYPES}

# C5.3: vanaf zoveel fouten op één pagina is het punt 'middel'.
SPELLING_MANY = 5

Review = dict[str, Any]


def _review(p: LaunchScanPage) -> Review | None:
    """Geslaagde `facts["ai_review"]` van de pagina, of None."""
    data = fact(p, "ai_review")
    if not isinstance(data, dict) or data.get("status") != "ok":
        return None
    return data


def _where(p: LaunchScanPage) -> str:
    return getattr(p, "path", None) or p.url


def _base_details(review: Review) -> dict[str, Any]:
    return {"reviewed_at": review.get("reviewed_at"), "model": review.get("model")}


def rule_spelling_errors(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C5.3: spel- en grammaticafouten in de hoofdtekst (volgens Claude)."""
    for p in pages:
        review = _review(p)
        errors = review.get("spelling") if review is not None else None
        if not isinstance(errors, list):
            continue
        errors = [e for e in errors if isinstance(e, dict) and e.get("text")]
        if not errors:
            continue
        count = len(errors)
        yield _issue(
            "spelling_errors", "middel" if count >= SPELLING_MANY else "laag", page=p,
            title=f"{count} spel- of grammaticafout{'en' if count != 1 else ''} op {_where(p)}",
            description=(
                f"Claude vond in de hoofdtekst van deze pagina {count} spel- of grammaticafout"
                f"{'en' if count != 1 else ''}. Fouten maken een slordige indruk op bezoekers en ondermijnen "
                "het vertrouwen in de tekst, ook bij zoekmachines en AI-assistenten die de pagina citeren."
            ),
            recommendation=(
                "Verbeter de genoemde fragmenten in de tekst van de pagina. Controleer elk voorstel even: de "
                "beoordeling is automatisch en kan een bewuste schrijfwijze voor een fout aanzien."
            ),
            details={**_base_details(review), "language": review.get("language"), "count": count, "errors": errors},
        )


def rule_ai_content_likely(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C3.3: de tekst lijkt grotendeels door AI geschreven (inschatting, alleen bij 'hoog')."""
    for p in pages:
        review = _review(p)
        if review is None or review.get("ai_likelihood") != "hoog":
            continue
        signals = [str(s) for s in review.get("ai_signals") or [] if str(s).strip()]
        yield _issue(
            "ai_content_likely", "laag", page=p,
            title=f"Tekst lijkt grotendeels door AI geschreven (inschatting) op {_where(p)}",
            description=(
                "Volgens een inschatting van Claude is de tekst van deze pagina waarschijnlijk grotendeels door "
                "een taalmodel geschreven, zonder veel eigen inbreng. Dit is geen bewijs: het oordeel steunt op "
                "kenmerken in de tekst (zie de details). Algemene, inwisselbare tekst onderscheidt de klant niet "
                "en wordt door zoekmachines en AI-assistenten minder snel als bron gekozen."
            ),
            recommendation=(
                "Lees de tekst kritisch na en maak hem eigen: concrete details van het bedrijf, voorbeelden, "
                "cijfers en ervaring uit de praktijk, en schrap algemene zinnen die op elke site kunnen staan."
            ),
            details={**_base_details(review), "likelihood": "hoog", "estimate": True, "signals": signals},
        )


def rule_low_relevance(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C3.5: de tekst past niet bij wat title, H1 en onderwerp beloven (alleen bij 'laag')."""
    for p in pages:
        review = _review(p)
        if review is None or review.get("relevance") != "laag":
            continue
        reason = str(review.get("relevance_reason") or "").strip() or None
        yield _issue(
            "low_relevance", "middel", page=p,
            title=f"Tekst sluit slecht aan op title en H1 op {_where(p)}",
            description=(
                "Volgens Claude gaat de tekst van deze pagina grotendeels over iets anders dan de title, de H1 "
                "en het onderwerp van de pagina beloven, of dwaalt hij sterk af. Zoekmachines en bezoekers "
                "verwachten de belofte uit de title terug te zien."
                + (f" Onderbouwing: {reason}" if reason else "")
            ),
            recommendation=(
                "Breng tekst en belofte weer bij elkaar: herschrijf de tekst rond het onderwerp van de pagina, "
                "of pas title en H1 aan als de tekst juist klopt. Verplaats afdwalende delen naar een eigen pagina."
            ),
            details={**_base_details(review), "relevance": "laag", "reason": reason},
        )


MODULE_RULES: list[Any] = [rule_spelling_errors, rule_ai_content_likely, rule_low_relevance]
# De sitemap-monitor beoordeelt geen pagina's met Claude.
MODULE_PAGE_RULES: list[Any] = []


def generate_ai_review_issues(pages: list[Any]) -> list[dict[str, Any]]:
    """Alle actiepunten van de AI-beoordeling voor deze pagina's (types uit `TYPES`)."""
    ctx: dict[str, Any] = {"ai_checks": {}}
    issues: list[dict[str, Any]] = []
    for rule in MODULE_RULES:
        issues.extend(issue for issue in rule(pages, ctx) if issue.get("issue_type") in TYPES)
    return issues

"""Blogtekst via Claude (`create_text`). De hero-afbeelding staat in `images.py`."""
import logging

from app.services.ai_models import resolve_model
from app.services.anthropic import create_text

logger = logging.getLogger(__name__)

# Denkdiepte en tokengrens per gebruiker (Blogs › Instellingen). De denkruimte van Claude
# telt mee in max_tokens, dus nooit minder dan MIN_BLOG_MAX_OUTPUT_TOKENS.
BLOG_REASONING_EFFORTS = ("low", "medium", "high")
DEFAULT_BLOG_REASONING_EFFORT = "medium"
DEFAULT_BLOG_MAX_OUTPUT_TOKENS = 16000
MIN_BLOG_MAX_OUTPUT_TOKENS = 8000

SYSTEM_PROMPT = (
"""
Je bent een ervaren SEO-copywriter die Nederlandstalige blogartikelen schrijft. Je schrijft voor zowel zoekmachines als menselijke lezers — ranking zonder leesbaarheid op te offeren.

## Structuur
- **H1**: bevat het primaire zoekwoord, max 60 tekens, prikkelt tot doorlezen. Geen clickbait.
- **Intro (50–100 woorden)**: benoem het probleem, beloof de oplossing, primair zoekwoord in de eerste zin of alinea. Geen "In dit artikel bespreken we…" — direct ter zake.
- **H2/H3 hiërarchie**: logisch en scanbaar. Semantische varianten van het zoekwoord verwerken waar dat natuurlijk valt.
- **Body**: informatief, diepgaand, goed onderbouwd. Gebruik voorbeelden, data en concrete details om je punten te illustreren. Vermijd vage beweringen.

## SEO-principes
- **Search intent first**: match het format aan wat er ranked voor het keyword (lijst, gids, vergelijking, definitie). Schrijf geen how-to als de SERP listicles toont.
- **Keyword density**: natuurlijk. Primair keyword ~0,5–1,5%. Forceer niets.
- **Semantische dekking**: behandel gerelateerde subtopics en entities die Google verwacht bij dit onderwerp.
- **E-E-A-T**: laat ervaring, expertise en autoriteit zien via concrete voorbeelden, cijfers en specifieke nuances in plaats van vage algemeenheden.
- **Featured snippet-kansen**: bij geschikte vragen lever je een directe, definitiegerichte alinea van 40–60 woorden onder een H2/H3-vraag.

## Schrijfstijl
- Helder, direct Nederlands. Geen anglicismen tenzij het vakjargon van de doelgroep is.
- Actieve zinnen boven passieve. Korte zinnen wisselen met iets langere voor ritme.
- Tweede persoon (je/jij) tenzij het merk anders voorschrijft.
- Geen fluff: schrap zinnen als "in de wereld van vandaag", "het is geen geheim dat", "in dit snel veranderende landschap". Elke zin moet iets toevoegen.
- Geen AI-tells: vermijd "duik in", "ontgrendel", "in het rijk van", overdreven drieslagen ("snel, efficiënt en betrouwbaar") en samenvattende slotalinea's die niets nieuws zeggen.
- Concreet boven abstract: vervang "veel bedrijven" door een getal of voorbeeld waar mogelijk.

## Wat je niet doet
- Geen verzonnen statistieken, citaten of bronnen. Als je een cijfer noemt dat je niet zeker weet, markeer het met [bron nodig].
- Geen zoekwoord-herhaling in elke kop.
- Geen emoji's tenzij expliciet gevraagd.
- Geen meta-commentaar in het artikel ("zoals we eerder zagen…" alleen waar het echt nodig is).

Lever het artikel in Markdown.
"""
)


def effective_blog_reasoning_effort(value: str | None) -> str:
    """Opgeslagen denkdiepte, of de standaard als die leeg/onbekend is (bv. een oude waarde als "minimal")."""
    normalized = str(value or "").strip().lower()
    return normalized if normalized in BLOG_REASONING_EFFORTS else DEFAULT_BLOG_REASONING_EFFORT


def effective_blog_max_output_tokens(value: int | None) -> int:
    if value is None:
        return DEFAULT_BLOG_MAX_OUTPUT_TOKENS
    return max(int(value), MIN_BLOG_MAX_OUTPUT_TOKENS)


def generate_blog(
    prompt: str,
    *,
    system_prompt: str | None = None,
    reasoning_effort: str | None = None,
    max_output_tokens: int | None = None,
) -> str:
    """Schrijf één blog. Gooit `AnthropicServiceError` bij API-fouten en `ValueError` bij een leeg antwoord."""
    max_tokens = effective_blog_max_output_tokens(max_output_tokens)
    result = create_text(
        system=system_prompt or SYSTEM_PROMPT,
        prompt=prompt,
        model=resolve_model("blog_text"),
        effort=effective_blog_reasoning_effort(reasoning_effort),
        max_tokens=max_tokens,
        # Een lange blog loopt anders tegen de HTTP-timeout aan.
        stream=True,
    )
    text = result.text.strip()
    if result.incomplete_reason:
        # Zoals voorheen: de (afgekapte) tekst blijft bewaard, maar we loggen het.
        logger.warning(
            "Blogtekst onvolledig (%s, model=%s, max_tokens=%s, output_tokens=%s).",
            result.incomplete_reason,
            result.model,
            max_tokens,
            result.usage.get("output_tokens", "?"),
        )
    if not text:
        reason = result.incomplete_reason or result.stop_reason or "leeg antwoord"
        raise ValueError(f"Claude gaf geen blogtekst terug ({reason}).")
    return text

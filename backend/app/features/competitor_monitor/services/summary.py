"""Korte Nederlandse samenvatting per wijziging, op basis van regels (geen AI).

Voorbeelden (uit het ontwerp):
- "Pagina flink aangepast: +640 woorden, nieuwe sectie “Prijzen en pakketten”, 3 extra FAQ’s.
  Staat op #1 voor “seo bureau”."
- "Title gewijzigd naar “SEO bureau Amsterdam | Nu 20% korting”. Staat op #2 voor “seo bureau”."
- "Nieuwe pagina /blog/seo-prijzen – rankt al op #8 voor “seo kosten”."
"""
from __future__ import annotations

from urllib.parse import urlparse

from app.features.competitor_monitor.schemas import ChangeDetail, ChangeKeyword
from app.features.competitor_monitor.services.diff import added_sections
from app.features.competitor_monitor.services.impact import BIG_CHANGE_PCT

MAX_SECTIONS = 2
MAX_QUOTED = 90


def thousands(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _quote(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > MAX_QUOTED:
        text = text[:MAX_QUOTED - 1].rstrip() + "…"
    return f"“{text}”"


def _best(keywords: list[ChangeKeyword]) -> ChangeKeyword | None:
    return min(keywords, key=lambda k: (k.position, k.keyword)) if keywords else None


def _position_sentence(keywords: list[ChangeKeyword]) -> str:
    best = _best(keywords)
    return f" Staat op #{best.position} voor {_quote(best.keyword)}." if best is not None else ""


def _path(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    return path + (f"?{parsed.query}" if parsed.query else "")


def _sections(sections: list[str]) -> str | None:
    if not sections:
        return None
    shown = [_quote(s) for s in sections[:MAX_SECTIONS]]
    if len(shown) == 1:
        return f"nieuwe sectie {shown[0]}"
    rest = len(sections) - len(shown)
    text = f"nieuwe secties {shown[0]} en {shown[1]}"
    return text + (f" (+{rest})" if rest else "")


def _faq(before: int | None, after: int | None) -> str | None:
    delta = (after or 0) - (before or 0)
    if delta > 0:
        return f"{delta} extra FAQ’s" if delta > 1 else "1 extra FAQ"
    if delta < 0:
        return f"{-delta} FAQ’s minder" if delta < -1 else "1 FAQ minder"
    return None


def content_summary(detail: ChangeDetail, keywords: list[ChangeKeyword]) -> str:
    parts: list[str] = []
    if detail.words is not None:
        delta = (detail.words.after or 0) - (detail.words.before or 0)
        if delta > 0:
            parts.append(f"+{thousands(delta)} woorden")
        elif delta < 0:
            parts.append(f"−{thousands(-delta)} woorden")
    sections = _sections(added_sections(detail))
    if sections:
        parts.append(sections)
    if detail.faq is not None:
        faq = _faq(detail.faq.before, detail.faq.after)
        if faq:
            parts.append(faq)
    pct = detail.change_pct or 0
    if not parts:
        parts.append(f"{int(round(pct))}% van de tekst herschreven")
    lead = "Pagina flink aangepast" if pct >= BIG_CHANGE_PCT else "Pagina aangepast"
    return f"{lead}: {', '.join(parts)}.{_position_sentence(keywords)}"


def title_meta_summary(detail: ChangeDetail, keywords: list[ChangeKeyword]) -> str:
    title_changed = detail.title_before is not None or detail.title_after is not None
    meta_changed = detail.meta_before is not None or detail.meta_after is not None
    if title_changed and detail.title_after:
        text = f"Title gewijzigd naar {_quote(detail.title_after)}"
        if meta_changed:
            text += " en meta description aangepast"
    elif title_changed:
        text = "Title weggehaald" + (" en meta description aangepast" if meta_changed else "")
    else:
        text = "Meta description gewijzigd"
    return f"{text}.{_position_sentence(keywords)}"


def new_competitor_summary(url: str, domain: str, detail: ChangeDetail, keywords: list[ChangeKeyword]) -> str:
    best = _best(keywords)
    where = f" – rankt al op #{best.position} voor {_quote(best.keyword)}" if best is not None else ""
    lead = f"Nieuwe pagina {_path(url)}" if detail.known_domain else f"Nieuwe concurrent {domain}"
    text = f"{lead}{where}."
    if detail.opportunity:
        text += " Dit zoekwoord is ook een contentkans van de klant."
    return text


def summarize(kind: str, *, url: str, domain: str, detail: ChangeDetail, keywords: list[ChangeKeyword]) -> str:
    if kind == "content":
        return content_summary(detail, keywords)
    if kind == "title_meta":
        return title_meta_summary(detail, keywords)
    return new_competitor_summary(url, domain, detail, keywords)


__all__ = ["content_summary", "new_competitor_summary", "summarize", "thousands", "title_meta_summary"]

"""Meta title en meta description in Rank Math zetten (`POST rankmath/v1/updateMeta`).

Alleen `rank_math_title` en `rank_math_description` mogen worden geschreven (whitelist); elke
andere sleutel wordt geweigerd voordat er iets naar de site gaat. De waarde gaat direct live;
de aanroeper controleert daarna de live pagina (met cache-buster, zie `verify.fetch_live`).
"""
from __future__ import annotations

from typing import Any

from app.features.launch_checklist.services.rankmath_schema import OBJECT_TYPE, _call, _WordPress

META_KEYS: dict[str, str] = {
    "meta_title": "rank_math_title",
    "meta_description": "rank_math_description",
}
ALLOWED_KEYS = frozenset(META_KEYS.values())
LABELS = {"rank_math_title": "meta title", "rank_math_description": "meta description"}


class MetaKeyNotAllowed(ValueError):
    """Een sleutel buiten de whitelist."""


def key_for(topic: str) -> str | None:
    return META_KEYS.get(topic)


def update_meta(wp: _WordPress, post_id: int, values: dict[str, str]) -> Any:
    """Schrijf de meta-waarden van één bericht in één aanroep. Gooit RankMathSchemaError bij een fout."""
    if not values:
        return None
    bad = sorted(set(values) - ALLOWED_KEYS)
    if bad:
        raise MetaKeyNotAllowed(f"Niet toegestaan om te schrijven: {', '.join(bad)}")
    return _call(
        wp, "POST", "rankmath/v1/updateMeta", action="Meta opslaan in Rank Math mislukt",
        payload={"objectType": OBJECT_TYPE, "objectID": int(post_id),
                 "meta": {key: str(value) for key, value in values.items()}},
    )

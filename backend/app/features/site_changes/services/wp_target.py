"""WordPress-koppeling van een klant voor het doorvoeren, en wat die site kan (probe).

Koppeling: gedeeld op domein (`site_for_customer_shared`): eerst de eigen actieve koppeling, anders
die van een collega. De probe kijkt alleen (geen schrijfacties):
- Rank Math: `GET /wp-json` en of de namespace `rankmath/v1` erin staat;
- Elementor V4: de MCP `initialize` + `tools/list` (`elementor_v4`: True = MCP met de tools,
  False = geen MCP, None = niet vast te stellen, bijv. login geweigerd of time-out).
Per site wordt het resultaat 10 minuten in het geheugen van dit proces bewaard.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import CustomerWebsite, WordPressSite
from app.features.launch_checklist.services.rankmath_schema import (
    RankMathSchemaError,
    _call,
    _connect,
    _WordPress,
)
from app.features.site_changes.services import elementor_mcp
from app.services.site_matching import site_for_customer_shared

logger = logging.getLogger(__name__)

PROBE_TTL_SECONDS = 600
NO_SITE = ("Geen WordPress-koppeling voor dit domein; koppel de site bij Instellingen > WordPress "
           "(login met Application Password).")
NO_RANK_MATH = "Rank Math is niet gevonden op de site; meta doorvoeren vraagt Rank Math."
NO_V4 = "Inhoud doorvoeren vraagt Elementor V4 (met de Elementor MCP); deze site heeft die niet."
V4_UNKNOWN = "De Elementor MCP is niet bereikbaar; inhoud doorvoeren kan nu niet."
LOGIN_REJECTED = ("WordPress herkent de login van de koppeling niet; controleer gebruikersnaam en "
                  "Application Password bij Instellingen > WordPress.")
APP_PASSWORDS_OFF = ("WordPress herkent de login van de koppeling niet: Application Passwords staan uit op "
                     "deze site (vaak via een beveiligingsplugin zoals Wordfence). Zet ze aan om door te voeren.")


@dataclass
class Probe:
    rank_math: bool
    elementor_v4: bool | None
    problem: str | None = None
    mcp_problem: str | None = None


@dataclass
class WordPressTarget:
    connected: bool
    site: WordPressSite | None = None
    site_name: str | None = None
    shared_by: str | None = None
    rank_math: bool = False
    elementor_v4: bool | None = None
    problem: str | None = None
    mcp_problem: str | None = None

    def public(self) -> dict[str, Any]:
        return {"connected": self.connected, "site_name": self.site_name, "shared_by": self.shared_by,
                "rank_math": self.rank_math, "elementor_v4": self.elementor_v4, "problem": self.problem}

    def block_reason(self, mode: str | None) -> str | None:
        """Waarom een punt met deze route nu niet door te voeren is (None = kan)."""
        if mode is None:
            return None
        if not self.connected:
            return self.problem or NO_SITE
        if mode == "rankmath":
            return None if self.rank_math and not self.problem else (self.problem or NO_RANK_MATH)
        if mode == "elementor":
            if self.problem:
                return self.problem
            if self.elementor_v4 is True:
                return None
            if self.elementor_v4 is False:
                return NO_V4
            return self.mcp_problem or self.problem or V4_UNKNOWN
        return None


_cache: dict[str, tuple[float, Probe]] = {}
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _cache_key(site: WordPressSite) -> str:
    return f"{site.id}|{site.base_url}|{site.updated_at}"


def _probe_uncached(wp: _WordPress) -> Probe:
    rank_math = False
    problem: str | None = None
    index: Any = None
    try:
        index = _call(wp, "GET", "", action="WordPress opvragen mislukt")
        namespaces = index.get("namespaces") if isinstance(index, dict) else None
        rank_math = isinstance(namespaces, list) and "rankmath/v1" in namespaces
    except RankMathSchemaError as exc:
        problem = str(exc)
    if problem is None:
        # De index is openbaar; pas een ingelogde aanroep laat zien of de login werkt.
        try:
            _call(wp, "GET", "wp/v2/users/me", action="Inloggen bij WordPress mislukt")
        except RankMathSchemaError as exc:
            if "weigert de toegang" in str(exc):
                auth = index.get("authentication") if isinstance(index, dict) else None
                app_passwords = isinstance(auth, dict) and "application-passwords" in auth
                problem = LOGIN_REJECTED if app_passwords else APP_PASSWORDS_OFF
            else:
                problem = str(exc)
    elementor_v4: bool | None
    mcp_problem: str | None = None
    try:
        elementor_v4 = elementor_mcp.probe(wp.base_url, wp.headers)
    except elementor_mcp.McpError as exc:
        elementor_v4, mcp_problem = None, str(exc)
    return Probe(rank_math=rank_math, elementor_v4=elementor_v4, problem=problem, mcp_problem=mcp_problem)


def probe(site: WordPressSite, wp: _WordPress) -> Probe:
    key = _cache_key(site)
    now = time.monotonic()
    with _lock:
        cached = _cache.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]
    result = _probe_uncached(wp)
    with _lock:
        _cache[key] = (now + PROBE_TTL_SECONDS, result)
    return result


def resolve(db: Session, customer: CustomerWebsite | None, user_id: str, *, with_probe: bool = True) -> WordPressTarget:
    """De gedeelde koppeling voor deze klant, met (zo gevraagd) de probe."""
    site, shared_by = site_for_customer_shared(db, customer, user_id)
    if site is None:
        return WordPressTarget(connected=False, problem=NO_SITE)
    target = WordPressTarget(connected=True, site=site, site_name=site.name, shared_by=shared_by)
    if not with_probe:
        return target
    try:
        wp = _connect(site)
    except RankMathSchemaError as exc:
        target.connected = False
        target.problem = str(exc)
        return target
    result = probe(site, wp)
    target.rank_math = result.rank_math
    target.elementor_v4 = result.elementor_v4
    target.problem = result.problem
    target.mcp_problem = result.mcp_problem
    return target


def connection(target: WordPressTarget) -> _WordPress:
    """Verbinding met de site van de koppeling (gooit RankMathSchemaError)."""
    if target.site is None:
        raise RankMathSchemaError(NO_SITE)
    return _connect(target.site)

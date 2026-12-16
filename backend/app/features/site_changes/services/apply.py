"""Goedgekeurde aanpassingen doorvoeren in WordPress, altijd in twee stappen.

1. **Voorbereiden** (`prepare_*`, alleen lezen): per punt wat er precies gaat gebeuren (site, pagina,
   post-ID, route, nu live -> wordt, kan wel/niet met reden) en een ondertekend `confirm_token`
   (JWT met `JWT_SECRET_KEY`, 10 minuten geldig, met user, klant, punten en per punt een hash van het
   plan: de goedgekeurde tekst, de live tekst en de elementen). Er wordt niets opgeslagen.
2. **Bevestigen** (`apply`, `publish`, `revert`): het token wordt gecontroleerd (verlopen, andere
   gebruiker of klant = geweigerd), het plan wordt opnieuw (alleen lezend) opgebouwd en per punt met de
   hash in het token vergeleken. Is er iets veranderd, dan gebeurt er voor dat punt niets (`changed`).
   Alleen precies het bevestigde plan wordt uitgevoerd.

Routes:
- `rankmath`: meta title / description via `rankmath/v1/updateMeta` (direct live), daarna een live
  controle (één fetch per pagina). Teruggezien = doorgevoerd en gecontroleerd; anders blijft het punt
  goedgekeurd met `verified=False`.
- `elementor`: koppen en tekst via de Elementor MCP als concept (autosave). Daarna Preview, en
  Publiceren (opnieuw voorbereiden + bevestigen) of Concept weggooien.
Terugdraaien zet de tekst terug die vóór het doorvoeren live stond en zet het punt terug op goedgekeurd.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from jose import ExpiredSignatureError, JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CustomerWebsite, LaunchScan, SiteChange
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.rankmath_schema import (
    RankMathPlacementBlocked,
    RankMathSchemaError,
    resolve_post_id,
)
from app.features.site_changes.services import elementor_mcp, rankmath_meta, verify, wp_target
from app.features.site_changes.services.changes import (
    APPROVED,
    DONE,
    KIND_SUGGESTION,
    Entry,
    mark_not_found,
    mark_verified,
    rebuild_scans,
    upsert_row,
    write_source_status,
)
from app.features.site_changes.services.elementor_mcp import ElementUpdate
from app.features.site_changes.services.sources import collect_entries

logger = logging.getLogger(__name__)

MAX_ITEMS = 60
TOKEN_MINUTES = 10
TOKEN_TYPE = "site_change_confirm"
PURPOSE_APPLY = "apply"
PURPOSE_PUBLISH = "publish"
PURPOSE_REVERT = "revert"

MODE_RANKMATH = "rankmath"
MODE_ELEMENTOR = "elementor"
ELEMENTOR_TOPICS = frozenset({"headings", "text"})

CHANGED = "Er is iets veranderd; bereid opnieuw voor"
NOT_APPROVED = "Alleen goedgekeurde voorstellen kunnen worden doorgevoerd."
NOT_AUTOMATIC = "Dit punt kan niet automatisch worden doorgevoerd; voer zelf door."
ALREADY_CONCEPT = "Staat al als concept in Elementor; publiceer of gooi het concept weg."
ALREADY_LIVE = "Deze tekst staat al live; gebruik 'Zelf doorgevoerd – controleer live'."
PAGE_NOT_FOUND = "De pagina is niet als bericht of pagina op de gekoppelde WordPress-site gevonden; voer zelf door."
NOT_APPLIED = "Dit punt is niet via het dashboard doorgevoerd; er is niets terug te draaien."
CONCEPT_EDITED = "Het concept is intussen in Elementor aangepast; controleer het daar."
TEXT_EDITED = "De tekst is intussen in Elementor aangepast; draai zelf terug."
ELEMENT_GONE = "Het element staat niet meer op de pagina; controleer het in Elementor."
OTHER_CONCEPT = "Op deze pagina staat nog een concept; publiceer of gooi dat eerst weg."
NOT_SEEN_AFTER_PUBLISH = "Gepubliceerd, maar nog niet teruggezien op de live pagina (cache?). Controleer later opnieuw."


class ApplyError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


# --- per punt: route en blokkades zonder netwerk ------------------------------------------

def apply_mode(entry: Entry) -> str | None:
    """Welke WordPress-knop een punt krijgt: meta -> rankmath; koppen/tekst -> elementor."""
    if entry.kind != KIND_SUGGESTION:
        return None
    if rankmath_meta.key_for(entry.topic):
        return MODE_RANKMATH
    if entry.topic in ELEMENTOR_TOPICS:
        return MODE_ELEMENTOR
    return None


def detail_of(row: SiteChange | None) -> dict[str, Any]:
    return dict(row.apply_detail) if row is not None and isinstance(row.apply_detail, dict) else {}


def is_concept(row: SiteChange | None) -> bool:
    return bool(row is not None and row.applied_via == MODE_ELEMENTOR and detail_of(row).get("concept"))


def item_block_reason(entry: Entry, target: wp_target.WordPressTarget | None) -> str | None:
    """Reden waarom de WordPress-knop van dit punt uit staat (None = kan, of geen knop)."""
    mode = apply_mode(entry)
    if mode is None:
        return None
    value = entry.field("approved_value") or entry.field("proposed_value")
    if mode == MODE_ELEMENTOR and not str(entry.field("current_value") or "").strip():
        return elementor_mcp.NEW_CONTENT
    if elementor_mcp.has_placeholders(value):
        return elementor_mcp.PLACEHOLDERS
    return target.block_reason(mode) if target is not None else None


def applicable_count(entries: list[Entry]) -> int:
    """Goedgekeurde punten met een WordPress-route die nog niet als concept klaarstaan."""
    return sum(
        1 for e in entries
        if e.status == APPROVED and apply_mode(e) is not None and e.row is not None and e.row.approved_value
        and not is_concept(e.row)
    )


# --- plan ------------------------------------------------------------------------------------

@dataclass
class PlanItem:
    entry: Entry | None
    source_key: str
    source_kind: str
    page_url: str
    topic: str | None = None
    title: str | None = None
    mode: str | None = None
    site_id: str | None = None
    site_name: str | None = None
    shared_by: str | None = None
    post_id: int | None = None
    route: str | None = None
    target: str | None = None
    live_value: str | None = None
    new_value: str | None = None
    previous_value: str | None = None
    can_apply: bool = False
    reason: str | None = None
    meta_key: str | None = None
    updates: list[ElementUpdate] = field(default_factory=list)
    publish_after: bool = False

    def block(self, reason: str) -> "PlanItem":
        self.can_apply = False
        self.reason = reason
        return self

    def plan_hash(self, purpose: str) -> str:
        return _sha({
            "purpose": purpose, "key": self.source_key, "mode": self.mode, "site": self.site_id,
            "post": self.post_id, "meta": self.meta_key, "live": self.live_value, "new": self.new_value,
            "previous": self.previous_value, "updates": [u.as_dict() for u in self.updates],
            "publish_after": self.publish_after, "ok": self.can_apply,
        })

    def public(self) -> dict[str, Any]:
        return {
            "source_key": self.source_key, "source_kind": self.source_kind, "topic": self.topic,
            "title": self.title, "page_url": self.page_url, "site_name": self.site_name,
            "shared_by": self.shared_by, "post_id": self.post_id, "route": self.route, "target": self.target,
            "live_value": self.live_value, "new_value": self.new_value, "can_apply": self.can_apply,
            "reason": self.reason,
        }


class _Blocked(Exception):
    pass


class _Context:
    """Alles wat per verzoek één keer wordt opgehaald: koppeling, post-ID's, live pagina's, MCP-teksten."""

    def __init__(self, db: Session, customer: CustomerWebsite, user_id: str) -> None:
        self.db = db
        self.customer = customer
        self.user_id = user_id
        self.target = wp_target.resolve(db, customer, user_id)
        self._wp = None
        self._mcp: elementor_mcp.ElementorMcp | None = None
        self._post_ids: dict[str, Any] = {}
        self._live: dict[str, Any] = {}
        self._texts: dict[int, Any] = {}

    def close(self) -> None:
        if self._mcp is not None:
            self._mcp.__exit__(None, None, None)
            self._mcp = None

    @property
    def wp(self):
        if self._wp is None:
            try:
                self._wp = wp_target.connection(self.target)
            except RankMathSchemaError as exc:
                raise _Blocked(str(exc)) from exc
        return self._wp

    @property
    def mcp(self) -> elementor_mcp.ElementorMcp:
        if self._mcp is None:
            self._mcp = elementor_mcp.ElementorMcp(self.wp.base_url, self.wp.headers).__enter__()
        return self._mcp

    def _cached(self, store: dict, key: Any, load: Callable[[], Any]) -> Any:
        if key not in store:
            try:
                store[key] = load()
            except _Blocked as exc:
                store[key] = exc
        value = store[key]
        if isinstance(value, _Blocked):
            raise value
        return value

    def post_id(self, page_url: str) -> int:
        def load() -> int:
            try:
                return resolve_post_id(self.wp, page_url)
            except RankMathPlacementBlocked as exc:
                raise _Blocked(PAGE_NOT_FOUND) from exc
            except RankMathSchemaError as exc:
                raise _Blocked(str(exc)) from exc
        return self._cached(self._post_ids, url_key(page_url), load)

    def live(self, page_url: str) -> verify.LivePage:
        def load() -> verify.LivePage:
            try:
                return verify.fetch_live(page_url)
            except verify.LiveFetchError as exc:
                raise _Blocked(f"De live pagina kon niet worden opgehaald: {exc}") from exc
        return self._cached(self._live, url_key(page_url), load)

    def texts(self, post_id: int) -> elementor_mcp.PageTexts:
        def load() -> elementor_mcp.PageTexts:
            try:
                return elementor_mcp.page_texts(self.mcp, post_id)
            except elementor_mcp.McpError as exc:
                raise _Blocked(str(exc)) from exc
        return self._cached(self._texts, int(post_id), load)

    def current_raw(self, post_id: int) -> dict[str, str]:
        texts = self.texts(post_id)
        if texts.reason:
            raise _Blocked(texts.reason)
        return {e.element_id: e.raw for e in texts.elements}


def _base_item(ctx: _Context, entry: Entry) -> PlanItem:
    return PlanItem(
        entry=entry, source_key=entry.key, source_kind=entry.kind, page_url=entry.page_url,
        topic=entry.topic, title=entry.field("title"), mode=apply_mode(entry),
        site_id=ctx.target.site.id if ctx.target.site is not None else None,
        site_name=ctx.target.site_name, shared_by=ctx.target.shared_by,
    )


def _live_meta(live: verify.LivePage, topic: str) -> str | None:
    return live.title if topic == "meta_title" else live.meta_description


def _plain_join(values: list[str]) -> str:
    return "\n".join(v for v in (elementor_mcp.plain(x).strip() for x in values) if v)


def _element_route(updates: list[ElementUpdate]) -> tuple[str, str]:
    targets = ", ".join(f"{u.widget} {u.element_id}" for u in updates)
    if len(updates) == 1:
        kind = "kop" if updates[0].widget == elementor_mcp.HEADING else "tekst"
        return f"Elementor · {kind} {targets}", targets
    return f"Elementor · {len(updates)} elementen", targets


def _meta_route(meta_key: str) -> str:
    return f"Rank Math · {rankmath_meta.LABELS.get(meta_key, meta_key)}"


def _plan_apply(ctx: _Context, entry: Entry) -> PlanItem:
    item = _base_item(ctx, entry)
    row = entry.row
    approved = row.approved_value if row is not None else None
    item.new_value = approved
    if entry.status != APPROVED or not approved:
        return item.block(NOT_APPROVED)
    if item.mode is None:
        return item.block(NOT_AUTOMATIC)
    if is_concept(row):
        return item.block(ALREADY_CONCEPT)
    reason = item_block_reason(entry, ctx.target)
    if reason:
        return item.block(reason)
    try:
        item.post_id = ctx.post_id(entry.page_url)
        if item.mode == MODE_RANKMATH:
            item.meta_key = rankmath_meta.key_for(entry.topic)
            item.route, item.target = _meta_route(item.meta_key), item.meta_key
            live = ctx.live(entry.page_url)
            item.live_value = _live_meta(live, entry.topic)
            item.previous_value = item.live_value if item.live_value is not None else entry.field("current_value")
            if item.live_value is not None and verify.normalize(item.live_value) == verify.normalize(approved):
                return item.block(ALREADY_LIVE)
        else:
            match = elementor_mcp.match_change(entry.field("current_value"), approved, ctx.texts(item.post_id))
            if match.reason:
                return item.block(match.reason)
            item.updates = match.updates
            item.route, item.target = _element_route(match.updates)
            item.live_value = _plain_join([u.old for u in match.updates])
            item.previous_value = item.live_value
    except _Blocked as exc:
        return item.block(str(exc))
    item.can_apply = True
    return item


# --- tokens ---------------------------------------------------------------------------------

def make_token(purpose: str, user_id: str, customer_id: str, items: list[PlanItem],
               *, page_url: str | None = None) -> tuple[str, datetime]:
    now = _now()
    expires = now + timedelta(minutes=TOKEN_MINUTES)
    claims = {
        "typ": TOKEN_TYPE, "pur": purpose, "uid": user_id, "cid": customer_id, "url": page_url,
        "iat": int(now.timestamp()), "exp": int(expires.timestamp()),
        "items": [{"k": i.source_key, "s": i.source_kind, "h": i.plan_hash(purpose), "ok": i.can_apply}
                  for i in items],
    }
    return jwt.encode(claims, settings.jwt_secret_key, algorithm="HS256"), expires


def read_token(token: str, purpose: str, user_id: str, customer_id: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(token, settings.jwt_secret_key, algorithms=["HS256"])
    except ExpiredSignatureError as exc:
        raise ApplyError(410, "De bevestiging is verlopen; bereid opnieuw voor.") from exc
    except JWTError as exc:
        raise ApplyError(400, "De bevestiging is ongeldig; bereid opnieuw voor.") from exc
    if claims.get("typ") != TOKEN_TYPE or claims.get("pur") != purpose:
        raise ApplyError(400, "Deze bevestiging hoort bij een andere actie; bereid opnieuw voor.")
    if claims.get("uid") != user_id:
        raise ApplyError(403, "Deze bevestiging hoort bij een andere gebruiker.")
    if claims.get("cid") != customer_id:
        raise ApplyError(403, "Deze bevestiging hoort bij een andere klant.")
    if not isinstance(claims.get("items"), list):
        raise ApplyError(400, "De bevestiging is ongeldig; bereid opnieuw voor.")
    return claims


# --- punten laden -----------------------------------------------------------------------------

def _entries_by_key(db: Session, customer_id: str, keys: list[str]) -> dict[str, Entry]:
    if not keys:
        return {}
    ukeys = {
        u for (u,) in db.query(SiteChange.url_key)
        .filter(SiteChange.customer_website_id == customer_id, SiteChange.source_key.in_(keys))
        .distinct()
    }
    found: dict[str, Entry] = {}
    wanted = set(keys)
    for ukey in sorted(ukeys):
        _, entries = collect_entries(db, customer_id, ukey)
        for entry in entries:
            if entry.key in wanted:
                found[entry.key] = entry
    return found


def _unique_refs(refs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for kind, key in refs:
        if key not in seen:
            seen.add(key)
            out.append((kind, key))
    return out


def _missing(kind: str, key: str, reason: str) -> PlanItem:
    return PlanItem(entry=None, source_key=key, source_kind=kind, page_url="", reason=reason)


def _plan_refs(ctx: _Context, refs: list[tuple[str, str]], planner: Callable[[_Context, Entry], PlanItem],
               missing_reason: str) -> list[PlanItem]:
    refs = _unique_refs(refs)
    if len(refs) > MAX_ITEMS:
        raise ApplyError(422, f"Maximaal {MAX_ITEMS} punten tegelijk.")
    entries = _entries_by_key(ctx.db, ctx.customer.id, [k for _, k in refs])
    items: list[PlanItem] = []
    for kind, key in refs:
        entry = entries.get(key)
        if entry is None or entry.kind != kind:
            items.append(_missing(kind, key, missing_reason))
        else:
            items.append(planner(ctx, entry))
    return items


def _compare(claims: dict[str, Any], items: list[PlanItem], purpose: str) -> tuple[list[PlanItem], list[dict[str, Any]]]:
    """(uit te voeren punten, resultaten voor de rest) door de nieuwe plannen met het token te vergelijken."""
    by_key = {i.source_key: i for i in items}
    todo: list[PlanItem] = []
    results: list[dict[str, Any]] = []
    for claim in claims["items"]:
        item = by_key.get(str(claim.get("k")))
        if item is None:
            continue
        if item.plan_hash(purpose) != claim.get("h"):
            results.append(_result(item, "changed", CHANGED))
        elif not item.can_apply or not claim.get("ok"):
            results.append(_result(item, "skipped", item.reason or "Niet door te voeren."))
        else:
            todo.append(item)
    return todo, results


def _claim_refs(claims: dict[str, Any]) -> list[tuple[str, str]]:
    return [(str(c.get("s") or ""), str(c.get("k") or "")) for c in claims["items"] if isinstance(c, dict)]


def _result(item: PlanItem, outcome: str, message: str | None) -> dict[str, Any]:
    return {"source_key": item.source_key, "outcome": outcome, "message": message}


def _by_page(items: list[PlanItem]) -> dict[str, list[PlanItem]]:
    pages: dict[str, list[PlanItem]] = defaultdict(list)
    for item in items:
        pages[url_key(item.page_url)].append(item)
    return pages


# --- doorvoeren ---------------------------------------------------------------------------------

def prepare_apply(db: Session, customer: CustomerWebsite, user_id: str,
                  refs: list[tuple[str, str]]) -> dict[str, Any]:
    """Alleen lezen: het plan per punt plus het bevestigingstoken."""
    ctx = _Context(db, customer, user_id)
    try:
        items = _plan_refs(ctx, refs, _plan_apply, NOT_APPROVED)
    finally:
        ctx.close()
    token, expires = make_token(PURPOSE_APPLY, user_id, customer.id, items)
    return {"confirm_token": token, "expires_at": expires, "items": [i.public() for i in items]}


def _applied_detail(item: PlanItem, user_id: str, now: datetime, **extra: Any) -> dict[str, Any]:
    return {
        "via": item.mode, "site_id": item.site_id, "site_name": item.site_name, "shared_by": item.shared_by,
        "post_id": item.post_id, "route": item.route, "meta_key": item.meta_key,
        "element_ids": [u.element_id for u in item.updates], "updates": [u.as_dict() for u in item.updates],
        "concept": False, "error": None, "confirmed_by": user_id, "confirmed_at": now.isoformat(),
        **extra,
    }


def _record_failure(item: PlanItem, user_id: str, message: str) -> None:
    row = item.entry.row if item.entry is not None else None
    if row is None:
        return
    detail = detail_of(row)
    detail.update({"error": message, "failed_at": _now().isoformat(), "failed_via": item.mode,
                   "failed_by": user_id})
    row.apply_detail = detail
    row.updated_at = _now()


def _mark_applied(item: PlanItem, user_id: str, now: datetime, **extra: Any) -> SiteChange:
    row = item.entry.row
    assert row is not None
    row.applied_via = item.mode
    row.applied_at = now
    row.applied_by = user_id
    row.previous_value = item.previous_value
    row.apply_detail = _applied_detail(item, user_id, now, **extra)
    row.updated_at = now
    return row


def _apply_meta(ctx: _Context, items: list[PlanItem], user_id: str,
                scans: list[LaunchScan | None]) -> list[dict[str, Any]]:
    post_id = items[0].post_id
    values = {i.meta_key: i.new_value or "" for i in items}
    try:
        rankmath_meta.update_meta(ctx.wp, int(post_id), values)
    except (RankMathSchemaError, rankmath_meta.MetaKeyNotAllowed, _Blocked) as exc:
        for item in items:
            _record_failure(item, user_id, str(exc))
        return [_result(i, "failed", str(exc)) for i in items]
    now = _now()
    for item in items:
        _mark_applied(item, user_id, now)
    try:
        live = verify.fetch_live(items[0].page_url)
    except verify.LiveFetchError as exc:
        message = f"Rank Math heeft de tekst opgeslagen, maar de live pagina kon niet worden gecontroleerd: {exc}"
        for item in items:
            mark_not_found(item.entry, verify.detail_of(verify.CheckResult(False, message), now))
        return [_result(i, "live_not_seen", message) for i in items]
    results = []
    for item in items:
        entry = item.entry
        check = verify.check_suggestion(entry.topic, item.new_value or "", entry.field("ref"), live)
        if check.found:
            mark_verified(ctx.db, ctx.customer.id, entry, user_id=user_id,
                          detail=verify.detail_of(check, live.checked_at))
            scans.append(write_source_status(ctx.db, entry, DONE, user_id))
            results.append(_result(item, "live_verified", "Staat live en is teruggezien op de pagina."))
        else:
            message = ("Rank Math heeft de tekst opgeslagen, maar hij is nog niet op de live pagina gezien "
                       f"(cache?). {check.message or ''}").strip()
            mark_not_found(entry, verify.detail_of(verify.CheckResult(False, message, check.live_value),
                                                   live.checked_at))
            results.append(_result(item, "live_not_seen", message))
    return results


def _apply_elementor(ctx: _Context, items: list[PlanItem], user_id: str) -> list[dict[str, Any]]:
    post_id = int(items[0].post_id)
    updates = [u for i in items for u in i.updates]
    try:
        ctx.mcp.update(post_id, updates)
    except (elementor_mcp.McpError, _Blocked) as exc:
        for item in items:
            _record_failure(item, user_id, str(exc))
        return [_result(i, "failed", str(exc)) for i in items]
    preview_url = edit_url = None
    try:
        preview_url, edit_url = ctx.mcp.preview(post_id)
    except elementor_mcp.McpError as exc:
        logger.info("Previewlink voor post %s niet te maken: %s", post_id, exc)
    now = _now()
    for item in items:
        _mark_applied(item, user_id, now, concept=True, preview_url=preview_url, edit_url=edit_url)
    return [_result(i, "concept", "Als concept in Elementor gezet; bekijk de preview en publiceer.") for i in items]


def apply(db: Session, customer: CustomerWebsite, user_id: str, token: str) -> dict[str, Any]:
    """Voer precies het bevestigde plan uit (synchroon, per pagina)."""
    claims = read_token(token, PURPOSE_APPLY, user_id, customer.id)
    ctx = _Context(db, customer, user_id)
    try:
        items = _plan_refs(ctx, _claim_refs(claims), _plan_apply, NOT_APPROVED)
        todo, results = _compare(claims, items, PURPOSE_APPLY)
        scans: list[LaunchScan | None] = []
        for page_items in _by_page(todo).values():
            meta = [i for i in page_items if i.mode == MODE_RANKMATH]
            content = [i for i in page_items if i.mode == MODE_ELEMENTOR]
            if meta:
                results.extend(_apply_meta(ctx, meta, user_id, scans))
            if content:
                results.extend(_apply_elementor(ctx, content, user_id))
            rebuild_scans(db, scans)
            scans.clear()
            db.commit()
    finally:
        ctx.close()
    return {"results": _in_order(results, claims)}


def _in_order(results: list[dict[str, Any]], claims: dict[str, Any]) -> list[dict[str, Any]]:
    order = {str(c.get("k")): i for i, c in enumerate(claims["items"])}
    return sorted(results, key=lambda r: order.get(r["source_key"], len(order)))


# --- concept: preview, publiceren, weggooien ----------------------------------------------------

def _page_entries(db: Session, customer_id: str, page_url: str) -> list[Entry]:
    _, entries = collect_entries(db, customer_id, url_key(page_url))
    return entries


def _concepts(entries: list[Entry]) -> list[Entry]:
    return [e for e in entries if is_concept(e.row)]


def _stored_updates(row: SiteChange) -> list[ElementUpdate]:
    return [ElementUpdate.from_dict(u) for u in detail_of(row).get("updates") or [] if isinstance(u, dict)]


def _stored_post_id(row: SiteChange) -> int | None:
    try:
        return int(detail_of(row).get("post_id"))
    except (TypeError, ValueError):
        return None


def _unchanged(current_raw: str, update: ElementUpdate) -> bool:
    """Staat in het element nog onze nieuwe tekst of de oude tekst (en niet iets van iemand anders)?

    Beide tellen: of `get-page-structure` het concept (autosave) of de gepubliceerde versie leest,
    is op een echte site nog niet vastgesteld.
    """
    value = elementor_mcp.norm(current_raw)
    return value in {elementor_mcp.norm(update.new), elementor_mcp.norm(update.old)}


def _plan_publish(ctx: _Context, entry: Entry) -> PlanItem:
    item = _base_item(ctx, entry)
    row = entry.row
    item.mode = MODE_ELEMENTOR
    item.new_value = row.approved_value if row is not None else None
    if not is_concept(row):
        return item.block("Er staat voor dit punt geen concept klaar.")
    item.updates = _stored_updates(row)
    item.post_id = _stored_post_id(row)
    item.route, item.target = _element_route(item.updates)
    item.live_value = _plain_join([u.old for u in item.updates])
    item.previous_value = row.previous_value
    reason = ctx.target.block_reason(MODE_ELEMENTOR)
    if reason:
        return item.block(reason)
    if item.post_id is None or not item.updates:
        return item.block(CONCEPT_EDITED)
    try:
        current = ctx.current_raw(item.post_id)
    except _Blocked as exc:
        return item.block(str(exc))
    for update in item.updates:
        if update.element_id not in current:
            return item.block(ELEMENT_GONE)
        if not _unchanged(current[update.element_id], update):
            return item.block(CONCEPT_EDITED)
    item.can_apply = True
    return item


def preview(db: Session, customer: CustomerWebsite, user_id: str, page_url: str) -> dict[str, Any]:
    """Alleen lezen: previewlink en 'Open in Elementor' voor de pagina."""
    ctx = _Context(db, customer, user_id)
    try:
        reason = ctx.target.block_reason(MODE_ELEMENTOR)
        if reason:
            raise ApplyError(409, reason)
        concepts = _concepts(_page_entries(db, customer.id, page_url))
        post_id = next((p for p in (_stored_post_id(e.row) for e in concepts) if p), None)
        try:
            if post_id is None:
                post_id = ctx.post_id(page_url)
            preview_url, edit_url = ctx.mcp.preview(post_id)
        except _Blocked as exc:
            raise ApplyError(409, str(exc)) from exc
        except elementor_mcp.McpError as exc:
            raise ApplyError(502, str(exc)) from exc
    finally:
        ctx.close()
    return {"preview_url": preview_url, "edit_url": edit_url}


def prepare_publish(db: Session, customer: CustomerWebsite, user_id: str, page_url: str) -> dict[str, Any]:
    concepts = _concepts(_page_entries(db, customer.id, page_url))
    if not concepts:
        raise ApplyError(404, "Er staat geen concept klaar voor deze pagina.")
    ctx = _Context(db, customer, user_id)
    try:
        items = [_plan_publish(ctx, e) for e in concepts]
    finally:
        ctx.close()
    token, expires = make_token(PURPOSE_PUBLISH, user_id, customer.id, items, page_url=url_key(page_url))
    return {"confirm_token": token, "expires_at": expires, "items": [i.public() for i in items]}


def publish(db: Session, customer: CustomerWebsite, user_id: str, token: str) -> dict[str, Any]:
    claims = read_token(token, PURPOSE_PUBLISH, user_id, customer.id)
    ctx = _Context(db, customer, user_id)
    try:
        items = _plan_refs(ctx, _claim_refs(claims), _plan_publish, "Er staat voor dit punt geen concept klaar.")
        todo, results = _compare(claims, items, PURPOSE_PUBLISH)
        if results:
            # Publiceren zet het hele concept van de pagina live: bij één wijziging gaat niets door.
            results.extend(_result(i, "changed", CHANGED) for i in todo)
            return {"results": _in_order(results, claims)}
        if not todo:
            return {"results": []}
        post_id = int(todo[0].post_id)
        try:
            ctx.mcp.publish(post_id)
        except (elementor_mcp.McpError, _Blocked) as exc:
            for item in todo:
                _record_failure(item, user_id, str(exc))
            db.commit()
            return {"results": [_result(i, "failed", str(exc)) for i in todo]}
        now = _now()
        live: verify.LivePage | None = None
        live_error: str | None = None
        try:
            live = verify.fetch_live(todo[0].page_url)
        except verify.LiveFetchError as exc:
            live_error = str(exc)
        scans: list[LaunchScan | None] = []
        for item in todo:
            entry, row = item.entry, item.entry.row
            detail = detail_of(row)
            detail.update({"concept": False, "published_at": now.isoformat(), "published_by": user_id})
            row.apply_detail = detail
            check = (verify.check_suggestion(entry.topic, row.approved_value or "", entry.field("ref"), live)
                     if live is not None else None)
            if check is not None and check.found:
                mark_verified(db, customer.id, entry, user_id=user_id, detail=verify.detail_of(check, live.checked_at))
                results.append(_result(item, "live_verified", "Gepubliceerd en teruggezien op de live pagina."))
            else:
                message = NOT_SEEN_AFTER_PUBLISH if live_error is None else (
                    f"Gepubliceerd, maar de live pagina kon niet worden gecontroleerd: {live_error}")
                upsert_row(db, customer.id, entry, {
                    "status": DONE, "verified": None, "done_by": user_id, "done_at": now,
                    "verify_detail": verify.detail_of(verify.CheckResult(False, message), now),
                })
                results.append(_result(item, "live_not_seen", message))
            scans.append(write_source_status(db, entry, DONE, user_id))
        rebuild_scans(db, scans)
        db.commit()
    finally:
        ctx.close()
    return {"results": _in_order(results, claims)}


def discard(db: Session, customer: CustomerWebsite, user_id: str, page_url: str) -> dict[str, Any]:
    """Oude teksten terug in het concept (autosave); de live pagina verandert niet."""
    concepts = _concepts(_page_entries(db, customer.id, page_url))
    if not concepts:
        raise ApplyError(404, "Er staat geen concept klaar voor deze pagina.")
    ctx = _Context(db, customer, user_id)
    results: list[dict[str, Any]] = []
    try:
        reason = ctx.target.block_reason(MODE_ELEMENTOR)
        if reason:
            raise ApplyError(409, reason)
        by_post: dict[int, list[Entry]] = defaultdict(list)
        for entry in concepts:
            post_id = _stored_post_id(entry.row)
            if post_id is not None:
                by_post[post_id].append(entry)
        now = _now()
        for post_id, entries in by_post.items():
            updates = [u for e in entries for u in _stored_updates(e.row)]
            try:
                ctx.mcp.update(post_id, updates, revert=True)
            except (elementor_mcp.McpError, _Blocked) as exc:
                results.extend({"source_key": e.key, "outcome": "failed", "message": str(exc)} for e in entries)
                continue
            for entry in entries:
                row = entry.row
                detail = detail_of(row)
                detail.update({"concept": False, "discarded": {"at": now.isoformat(), "by": user_id}})
                row.apply_detail = detail
                row.applied_via = row.applied_at = row.applied_by = row.previous_value = None
                row.updated_at = now
                results.append({"source_key": entry.key, "outcome": "discarded",
                                "message": "Concept weggegooid; de oude tekst staat weer in het concept."})
        db.commit()
    finally:
        ctx.close()
    return {"results": results}


# --- terugdraaien ---------------------------------------------------------------------------------

def _plan_revert(ctx: _Context, entry: Entry) -> PlanItem:
    item = _base_item(ctx, entry)
    row = entry.row
    if row is None or not row.applied_via or not (row.status == DONE or is_concept(row)):
        return item.block(NOT_APPLIED)
    item.mode = row.applied_via
    detail = detail_of(row)
    item.post_id = _stored_post_id(row)
    reason = ctx.target.block_reason(item.mode)
    if reason:
        return item.block(reason)
    if item.post_id is None:
        return item.block(NOT_APPLIED)
    try:
        if item.mode == MODE_RANKMATH:
            item.meta_key = str(detail.get("meta_key") or rankmath_meta.key_for(entry.topic) or "")
            item.route, item.target = _meta_route(item.meta_key), item.meta_key
            live = ctx.live(entry.page_url)
            item.live_value = _live_meta(live, entry.topic)
            if row.previous_value is None:
                return item.block("Er is geen oude tekst bewaard; draai zelf terug.")
            item.new_value = row.previous_value
        else:
            item.updates = _stored_updates(row)
            item.route, item.target = _element_route(item.updates)
            item.new_value = _plain_join([u.old for u in item.updates])
            item.publish_after = not is_concept(row)
            current = ctx.current_raw(item.post_id)
            item.live_value = _plain_join([current.get(u.element_id, "") for u in item.updates])
            for update in item.updates:
                if update.element_id not in current:
                    return item.block(ELEMENT_GONE)
                if not _unchanged(current[update.element_id], update):
                    return item.block(TEXT_EDITED)
    except _Blocked as exc:
        return item.block(str(exc))
    item.can_apply = True
    return item


def _block_other_concepts(db: Session, customer_id: str, items: list[PlanItem]) -> None:
    """Terugdraaien van gepubliceerde inhoud publiceert opnieuw; een ander concept zou mee live gaan."""
    keys = {i.source_key for i in items}
    for page_items in _by_page([i for i in items if i.can_apply and i.publish_after]).values():
        others = [e for e in _concepts(_page_entries(db, customer_id, page_items[0].page_url)) if e.key not in keys]
        if others:
            for item in page_items:
                item.block(OTHER_CONCEPT)


def prepare_revert(db: Session, customer: CustomerWebsite, user_id: str,
                   refs: list[tuple[str, str]]) -> dict[str, Any]:
    ctx = _Context(db, customer, user_id)
    try:
        items = _plan_refs(ctx, refs, _plan_revert, NOT_APPLIED)
        _block_other_concepts(db, customer.id, items)
    finally:
        ctx.close()
    token, expires = make_token(PURPOSE_REVERT, user_id, customer.id, items)
    return {"confirm_token": token, "expires_at": expires, "items": [i.public() for i in items]}


def _reverted(db: Session, item: PlanItem, user_id: str, scans: list[LaunchScan | None]) -> dict[str, Any]:
    row = item.entry.row
    now = _now()
    detail = detail_of(row)
    history = {"at": now.isoformat(), "by": user_id, "via": row.applied_via, "restored": row.previous_value,
               "applied_at": row.applied_at.isoformat() if row.applied_at else None,
               "applied_by": row.applied_by}
    detail.update({"concept": False, "revert": history})
    row.apply_detail = detail
    row.applied_via = row.applied_at = row.applied_by = row.previous_value = None
    row.status = APPROVED
    row.verified = None
    row.verify_detail = None
    row.done_by = None
    row.done_at = None
    row.updated_at = now
    scans.append(write_source_status(db, item.entry, APPROVED, user_id))
    return _result(item, "reverted", "Teruggedraaid; de oude tekst is teruggezet. Het punt is weer goedgekeurd.")


def revert(db: Session, customer: CustomerWebsite, user_id: str, token: str) -> dict[str, Any]:
    claims = read_token(token, PURPOSE_REVERT, user_id, customer.id)
    ctx = _Context(db, customer, user_id)
    try:
        items = _plan_refs(ctx, _claim_refs(claims), _plan_revert, NOT_APPLIED)
        _block_other_concepts(db, customer.id, items)
        todo, results = _compare(claims, items, PURPOSE_REVERT)
        scans: list[LaunchScan | None] = []
        for page_items in _by_page(todo).values():
            meta = [i for i in page_items if i.mode == MODE_RANKMATH]
            content = [i for i in page_items if i.mode == MODE_ELEMENTOR]
            if meta:
                try:
                    rankmath_meta.update_meta(ctx.wp, int(meta[0].post_id),
                                              {i.meta_key: i.new_value or "" for i in meta})
                    results.extend(_reverted(db, i, user_id, scans) for i in meta)
                except (RankMathSchemaError, rankmath_meta.MetaKeyNotAllowed, _Blocked) as exc:
                    results.extend(_result(i, "failed", str(exc)) for i in meta)
            if content:
                post_id = int(content[0].post_id)
                try:
                    ctx.mcp.update(post_id, [u for i in content for u in i.updates], revert=True)
                    if any(i.publish_after for i in content):
                        ctx.mcp.publish(post_id)
                    results.extend(_reverted(db, i, user_id, scans) for i in content)
                except (elementor_mcp.McpError, _Blocked) as exc:
                    results.extend(_result(i, "failed", str(exc)) for i in content)
            rebuild_scans(db, scans)
            scans.clear()
            db.commit()
    finally:
        ctx.close()
    return {"results": _in_order(results, claims)}


# --- weergave -------------------------------------------------------------------------------------

def applied_view(row: SiteChange | None, names: dict[str, str]) -> dict[str, Any] | None:
    """`ChangeItem.applied`: doorgevoerd via het dashboard, of de laatste mislukte poging."""
    if row is None:
        return None
    detail = detail_of(row)
    if row.applied_via:
        concept = is_concept(row)
        can_revert = (row.status == DONE or concept) and (
            row.previous_value is not None if row.applied_via == MODE_RANKMATH else bool(detail.get("updates")))
        return {
            "via": row.applied_via, "at": row.applied_at,
            "by": names.get(row.applied_by) if row.applied_by else None,
            "concept": concept, "can_revert": bool(can_revert), "previous_value": row.previous_value,
            "error": detail.get("error"), "preview_url": detail.get("preview_url"),
            "edit_url": detail.get("edit_url"),
        }
    if detail.get("error"):
        return {
            "via": detail.get("failed_via"), "at": detail.get("failed_at"),
            "by": names.get(detail.get("failed_by")) if detail.get("failed_by") else None,
            "concept": False, "can_revert": False, "previous_value": None, "error": detail.get("error"),
            "preview_url": None, "edit_url": None,
        }
    return None

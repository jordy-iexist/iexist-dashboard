"""Elementor MCP: een kleine JSON-RPC-client en het zoeken van de V4-elementen bij een voorstel.

Geen AI: het dashboard is zelf de MCP-client en voert vaste code uit.

- Endpoint `{site}/wp-json/elementor/mcp/`, Basic auth met de WordPress-login + Application
  Password van de koppeling (dezelfde als de REST-koppeling).
- Streamable HTTP: `initialize` (sessie-id uit de header `Mcp-Session-Id`), dan
  `notifications/initialized`, dan `tools/list` / `tools/call`. Een antwoord is JSON of SSE
  (`text/event-stream` met `data:`-regels); beide worden gelezen.
- Toolnamen verschillen per versie (`elementor-get-page-structure`, `elementor/get-page-structure`):
  ze worden via `tools/list` opgezocht op het laatste deel van de naam.

Tools (vastgesteld op een V4-site):
- `get-page-structure {post_id, element_id?, include_content?}`: boom met id/elType/widgetType;
  met `include_content` (vereist `element_id`) ook `settings` van de V4-elementen.
- `manage-elements {post_id, operations:[{action:"update", element_id, settings}]}`: schrijft naar de
  autosave (concept); de live pagina verandert niet.
- `publish-document {post_id}`: zet het concept live.
- `create-preview-link {post_id}`: `url` (preview) en `edit_url` (Open in Elementor).

V4-widgets beginnen met `e-`: `e-heading` (tekst in `settings.title`) en `e-paragraph`
(`settings.paragraph`). Beide mogen beperkte inline-HTML bevatten.
"""
from __future__ import annotations

import html as html_lib
import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.url_guard import UnsafeURLError, validate_external_url
from app.features.site_changes.services.verify import normalize

TIMEOUT_SECONDS = 20.0
PROTOCOL_VERSION = "2025-03-26"
MCP_ROUTE = "wp-json/elementor/mcp/"

HEADING = "e-heading"
PARAGRAPH = "e-paragraph"
TEXT_FIELDS = {HEADING: "title", PARAGRAPH: "paragraph"}

V3_PAGE = "Deze pagina is Elementor V3; inhoud doorvoeren vraagt Elementor V4"
NOT_ELEMENTOR = "Deze pagina is niet met Elementor gebouwd; voer zelf door"
NOT_FOUND = "Tekst niet gevonden in een V4-element; voer zelf door"
AMBIGUOUS = "De tekst staat meer dan eens op de pagina; voer zelf door"
NEW_CONTENT = "Nieuwe inhoud toevoegen kan nog niet automatisch"
SHAPE_MISMATCH = "De opbouw van het voorstel (koppen en alinea's) past niet op de pagina; voer zelf door"
HEADING_TOO_LONG = "Het voorstel past niet in één kop; voer zelf door"
PLACEHOLDERS = "Het voorstel bevat nog invulvelden tussen [ ]; vul ze eerst in"


class McpError(RuntimeError):
    """De MCP gaf een fout of een onverwacht antwoord (Nederlandse melding)."""


class McpUnavailable(McpError):
    """Er is geen Elementor MCP op deze site (geen route)."""


class McpAuthError(McpError):
    """De MCP weigert de login."""


# --- client -----------------------------------------------------------------------------

def _open_client(url: str) -> httpx.Client:
    """httpx-client voor de MCP (tests vervangen deze functie door een MockTransport)."""
    try:
        validate_external_url(url)
    except UnsafeURLError as exc:
        raise McpError("De site-URL wijst naar een niet-toegestaan (intern) adres.") from exc
    return httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True)


def _messages(response: httpx.Response) -> list[dict[str, Any]]:
    """JSON-RPC-berichten uit een JSON- of SSE-antwoord."""
    content_type = (response.headers.get("content-type") or "").lower()
    text = response.text or ""
    if "text/event-stream" in content_type:
        out: list[dict[str, Any]] = []
        data: list[str] = []
        for line in itertools.chain(text.splitlines(), [""]):
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line.strip() and data:
                try:
                    message = json.loads("\n".join(data))
                except ValueError:
                    message = None
                if isinstance(message, dict):
                    out.append(message)
                data = []
        return out
    if not text.strip():
        return []
    try:
        payload = response.json()
    except ValueError as exc:
        raise McpError("De Elementor MCP gaf geen geldig antwoord (geen JSON).") from exc
    if isinstance(payload, list):
        return [m for m in payload if isinstance(m, dict)]
    return [payload] if isinstance(payload, dict) else []


def _error_text(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return (response.text or "").strip()[:200] or f"status {response.status_code}"
    if isinstance(payload, dict):
        for key in ("message", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict) and isinstance(value.get("message"), str):
                return value["message"].strip()
    return f"status {response.status_code}"


class ElementorMcp:
    """Eén MCP-sessie met een WordPress-site. Gebruik als context manager."""

    def __init__(self, base_url: str, headers: dict[str, str]) -> None:
        self.url = f"{base_url.rstrip('/')}/{MCP_ROUTE}"
        self.headers = dict(headers)
        self.session_id: str | None = None
        self.protocol_version: str | None = None
        self._ids = itertools.count(1)
        self._client: httpx.Client | None = None
        self._tools: list[str] | None = None

    def __enter__(self) -> "ElementorMcp":
        self._client = _open_client(self.url)
        return self

    def __exit__(self, *exc: object) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    # --- protocol ---
    def _post(self, body: dict[str, Any]) -> dict[str, Any] | None:
        if self._client is None:
            self._client = _open_client(self.url)
        headers = {**self.headers, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            # Verplicht na `initialize` (MCP 2025-06-18): de afgesproken protocolversie.
            headers["MCP-Protocol-Version"] = self.protocol_version
        try:
            response = self._client.post(self.url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise McpError("De Elementor MCP reageerde niet op tijd.") from exc
        except httpx.HTTPError as exc:
            raise McpError("Kon geen verbinding maken met de Elementor MCP.") from exc
        if response.status_code in {401, 403}:
            raise McpAuthError(f"De Elementor MCP weigert de toegang ({_error_text(response)}). "
                               "Controleer de koppeling bij Instellingen > WordPress.")
        if response.status_code == 404:
            raise McpUnavailable("Er is geen Elementor MCP op deze site.")
        if response.status_code >= 400:
            raise McpError(f"De Elementor MCP gaf een fout (status {response.status_code}): {_error_text(response)}")
        session = response.headers.get("mcp-session-id")
        if session:
            self.session_id = session
        if "id" not in body:
            return None
        messages = _messages(response)
        message = next((m for m in messages if m.get("id") == body["id"]), None)
        if message is None:
            message = next((m for m in reversed(messages) if "result" in m or "error" in m), None)
        if message is None:
            raise McpError("De Elementor MCP gaf geen antwoord.")
        if isinstance(message.get("error"), dict):
            raise McpError(f"Elementor MCP: {message['error'].get('message') or 'onbekende fout'}")
        result = message.get("result")
        return result if isinstance(result, dict) else {}

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": next(self._ids), "method": method}
        if params is not None:
            body["params"] = params
        return self._post(body) or {}

    def initialize(self) -> None:
        if self.session_id is not None or self._tools is not None:
            return
        result = self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "iexist-dashboard", "version": "1.0"},
        })
        self.protocol_version = str(result.get("protocolVersion") or PROTOCOL_VERSION)
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def tools(self) -> list[str]:
        if self._tools is None:
            self.initialize()
            result = self._rpc("tools/list", {})
            self._tools = [str(t.get("name")) for t in result.get("tools") or [] if isinstance(t, dict) and t.get("name")]
        return self._tools

    def tool_name(self, short: str) -> str | None:
        """Echte toolnaam voor bijv. `get-page-structure` (`elementor-…`, `elementor/…` of kaal)."""
        for name in self.tools():
            if name == short or re.split(r"[/.:]", name)[-1] in {short, f"elementor-{short}"}:
                return name
        return None

    def call(self, short: str, arguments: dict[str, Any]) -> Any:
        name = self.tool_name(short)
        if name is None:
            raise McpUnavailable(f"De Elementor MCP heeft geen tool '{short}'.")
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        texts = [c.get("text") for c in result.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
        if result.get("isError"):
            raise McpError(f"Elementor MCP ({short}): {(texts[0] if texts else '') or 'onbekende fout'}"[:500])
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        for text in texts:
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                continue
        return texts[0] if texts else None

    # --- tools ---
    def structure(self, post_id: int) -> list[dict[str, Any]]:
        data = self.call("get-page-structure", {"post_id": int(post_id)})
        return _elements_of(data)

    def content(self, post_id: int, element_id: str) -> list[dict[str, Any]]:
        data = self.call("get-page-structure", {"post_id": int(post_id), "element_id": element_id,
                                                "include_content": True})
        return _elements_of(data)

    def update(self, post_id: int, updates: list["ElementUpdate"], *, revert: bool = False) -> Any:
        operations = [
            {"action": "update", "element_id": u.element_id,
             "settings": {u.field: u.old if revert else u.new}}
            for u in updates
        ]
        return self.call("manage-elements", {"post_id": int(post_id), "operations": operations})

    def publish(self, post_id: int) -> Any:
        return self.call("publish-document", {"post_id": int(post_id)})

    def preview(self, post_id: int) -> tuple[str | None, str | None]:
        data = self.call("create-preview-link", {"post_id": int(post_id)})
        if not isinstance(data, dict):
            return None, None
        preview = data.get("url") or data.get("preview_url")
        edit = data.get("edit_url")
        return (str(preview) if preview else None, str(edit) if edit else None)


def _elements_of(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict) and isinstance(data.get("elements"), list):
        return [e for e in data["elements"] if isinstance(e, dict)]
    if isinstance(data, list):
        return [e for e in data if isinstance(e, dict)]
    return []


def probe(base_url: str, headers: dict[str, str]) -> bool:
    """Heeft de site een bruikbare Elementor MCP (V4)? Gooit McpError bij fouten (behalve geen route)."""
    try:
        with ElementorMcp(base_url, headers) as mcp:
            return mcp.tool_name("get-page-structure") is not None and mcp.tool_name("manage-elements") is not None
    except McpUnavailable:
        return False


# --- tekst van de pagina ------------------------------------------------------------------

_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"<\s*(?:br|/p|/li|/h[1-6]|/blockquote|/ul|/ol)\s*/?\s*>", re.IGNORECASE)


def plain(raw: str | None) -> str:
    """Tekst van een Elementor-instelling: tags weg (regeleinden bij <br>, </li>, …), entities omgezet."""
    value = _BREAK.sub("\n", str(raw or ""))
    return html_lib.unescape(_TAG.sub("", value))


def norm(raw: str | None) -> str:
    return normalize(plain(raw))


@dataclass
class TextElement:
    element_id: str
    widget: str  # e-heading | e-paragraph
    field: str  # title | paragraph
    raw: str

    @property
    def is_heading(self) -> bool:
        return self.widget == HEADING


@dataclass
class PageTexts:
    """De V4-tekstelementen van een pagina, in documentvolgorde (of de reden waarom niet)."""

    elements: list[TextElement] = field(default_factory=list)
    reason: str | None = None
    has_v3: bool = False


def _is_v4(node: dict[str, Any]) -> bool:
    return str(node.get("widgetType") or "").startswith("e-") or str(node.get("elType") or "").startswith("e-")


def _walk(nodes: list[dict[str, Any]]):
    for node in nodes:
        yield node
        children = node.get("elements")
        if isinstance(children, list):
            yield from _walk([c for c in children if isinstance(c, dict)])


def _has_text_widget(node: dict[str, Any]) -> bool:
    return any(str(n.get("widgetType") or "") in TEXT_FIELDS for n in _walk([node]))


def page_texts(mcp: ElementorMcp, post_id: int) -> PageTexts:
    """Lees de pagina: skelet, dan per bovenste element met V4-tekst de instellingen."""
    try:
        tree = mcp.structure(post_id)
    except McpUnavailable:
        raise
    except McpError as exc:
        return PageTexts(reason=f"{NOT_ELEMENTOR} ({exc})"[:300])
    nodes = list(_walk(tree))
    if not nodes:
        return PageTexts(reason=NOT_ELEMENTOR)
    v4 = [n for n in nodes if _is_v4(n)]
    has_v3 = any(not _is_v4(n) and (n.get("widgetType") or n.get("elType") in {"section", "column", "container"})
                 for n in nodes)
    if not v4:
        return PageTexts(reason=V3_PAGE, has_v3=True)
    elements: list[TextElement] = []
    for top in tree:
        if not _has_text_widget(top) or not top.get("id"):
            continue
        for node in _walk(mcp.content(post_id, str(top["id"]))):
            widget = str(node.get("widgetType") or "")
            fname = TEXT_FIELDS.get(widget)
            settings = node.get("settings") if isinstance(node.get("settings"), dict) else {}
            value = settings.get(fname) if fname else None
            if fname and isinstance(value, str) and node.get("id"):
                elements.append(TextElement(str(node["id"]), widget, fname, value))
    return PageTexts(elements=elements, has_v3=has_v3)


# --- voorstel omzetten ------------------------------------------------------------------

_HEADING_LINE = re.compile(r"^\s*#{1,6}\s+(.*)$")
_LIST_LINE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+(.*)$")
_PLACEHOLDER = re.compile(r"\[[^\]\n]+\](?!\()")
_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


@dataclass
class Unit:
    """Eén kop, alinea of lijst uit een markdown-tekst."""

    heading: bool
    lines: list[str]
    is_list: bool = False

    def text(self) -> str:
        return " ".join(self.lines)


def units(markdown: str | None) -> list[Unit]:
    out: list[Unit] = []
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _HEADING_LINE.match(line):
            out.append(Unit(True, [m.group(1).strip()]))
            continue
        if m := _LIST_LINE.match(line):
            if out and out[-1].is_list:
                out[-1].lines.append(m.group(1).strip())
            else:
                out.append(Unit(False, [m.group(1).strip()], is_list=True))
            continue
        out.append(Unit(False, [line]))
    return out


def has_placeholders(value: str | None) -> bool:
    return bool(_PLACEHOLDER.search(value or ""))


def _inline(text: str) -> str:
    """Markdown-inline naar de HTML die Elementor V4 toestaat (vet en links)."""
    links: list[str] = []

    def keep_link(m: re.Match) -> str:
        links.append(f'<a href="{html_lib.escape(m.group(2), quote=True)}">{html_lib.escape(m.group(1))}</a>')
        return f"\x00{len(links) - 1}\x00"

    value = _LINK.sub(keep_link, text)
    value = html_lib.escape(value, quote=False)
    value = _BOLD.sub(lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", value)
    return re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], value)


def unit_html(unit: Unit) -> str:
    if unit.is_list:
        return "<ul>" + "".join(f"<li>{_inline(line)}</li>" for line in unit.lines) + "</ul>"
    return _inline(unit.text())


def _paragraph_html(items: list[Unit]) -> str:
    return "<br><br>".join(unit_html(u) for u in items)


@dataclass
class ElementUpdate:
    element_id: str
    widget: str
    field: str
    old: str
    new: str

    def as_dict(self) -> dict[str, str]:
        return {"element_id": self.element_id, "widget": self.widget, "field": self.field,
                "old": self.old, "new": self.new}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ElementUpdate":
        return cls(str(data.get("element_id") or ""), str(data.get("widget") or ""),
                   str(data.get("field") or ""), str(data.get("old") or ""), str(data.get("new") or ""))


@dataclass
class Match:
    updates: list[ElementUpdate] = field(default_factory=list)
    reason: str | None = None


def find_run(current: str | None, elements: list[TextElement]) -> list[list[TextElement]]:
    """Alle reeksen opeenvolgende tekstelementen waarvan de tekst samen gelijk is aan `current`."""
    target = " ".join(n for n in (normalize(u.text()) for u in units(current)) if n)
    if not target:
        return []
    norms = [norm(e.raw) for e in elements]
    runs: list[list[TextElement]] = []
    for start in range(len(elements)):
        if not norms[start] or not target.startswith(norms[start]):
            continue
        acc: list[str] = []
        for end in range(start, len(elements)):
            if norms[end]:
                acc.append(norms[end])
            joined = " ".join(acc)
            if joined == target:
                runs.append(elements[start:end + 1])
                break
            if len(joined) >= len(target) or not target.startswith(joined):
                break
    return runs


def _segments(items: list[Any], is_heading) -> list[tuple[Any | None, list[Any]]]:
    out: list[tuple[Any | None, list[Any]]] = []
    for item in items:
        if is_heading(item) or not out:
            out.append((item, []) if is_heading(item) else (None, [item]))
        else:
            out[-1][1].append(item)
    return out


def _distribute(run: list[TextElement], new_units: list[Unit]) -> Match:
    if len(run) == 1:
        element = run[0]
        if element.is_heading:
            if len(new_units) != 1 or new_units[0].is_list:
                return Match(reason=HEADING_TOO_LONG)
            return Match([ElementUpdate(element.element_id, element.widget, element.field, element.raw,
                                        _inline(new_units[0].text()))])
        if any(u.heading for u in new_units):
            return Match(reason=SHAPE_MISMATCH)
        return Match([ElementUpdate(element.element_id, element.widget, element.field, element.raw,
                                    _paragraph_html(new_units))])

    if len(run) == len(new_units):
        updates: list[ElementUpdate] = []
        for element, unit in zip(run, new_units):
            if unit.heading and not element.is_heading:
                break
            if element.is_heading and unit.is_list:
                break
            new = _inline(unit.text()) if element.is_heading else unit_html(unit)
            updates.append(ElementUpdate(element.element_id, element.widget, element.field, element.raw, new))
        else:
            return Match(updates)

    old_segments = _segments(run, lambda e: e.is_heading)
    new_segments = _segments(new_units, lambda u: u.heading)
    if len(old_segments) != len(new_segments):
        return Match(reason=SHAPE_MISMATCH)
    updates = []
    for (old_head, old_paras), (new_head, new_paras) in zip(old_segments, new_segments):
        if (old_head is None) != (new_head is None):
            return Match(reason=SHAPE_MISMATCH)
        if old_head is not None:
            updates.append(ElementUpdate(old_head.element_id, old_head.widget, old_head.field, old_head.raw,
                                         _inline(new_head.text())))
        if new_paras and not old_paras:
            return Match(reason=SHAPE_MISMATCH)
        for index, element in enumerate(old_paras):
            if index < len(old_paras) - 1:
                chunk = new_paras[index:index + 1]
            else:
                chunk = new_paras[index:]
            updates.append(ElementUpdate(element.element_id, element.widget, element.field, element.raw,
                                         _paragraph_html(chunk)))
    return Match(updates)


def match_change(current: str | None, new: str | None, texts: PageTexts) -> Match:
    """Welke V4-elementen het voorstel vervangt, met de oude en nieuwe tekst (of de reden waarom niet)."""
    if not (current or "").strip():
        return Match(reason=NEW_CONTENT)
    if has_placeholders(new):
        return Match(reason=PLACEHOLDERS)
    if texts.reason:
        return Match(reason=texts.reason)
    new_units = units(new)
    if not new_units:
        return Match(reason="De goedgekeurde tekst is leeg.")
    runs = find_run(current, texts.elements)
    if not runs:
        return Match(reason=NOT_FOUND)
    if len(runs) > 1:
        return Match(reason=AMBIGUOUS)
    return _distribute(runs[0], new_units)

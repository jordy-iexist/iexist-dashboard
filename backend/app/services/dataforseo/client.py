"""DataForSEO SERP API-client (sync httpx), voor de top 10 van Google per zoekwoord.

Werkt met de standaardwachtrij: eerst taken posten (`post_tasks`), daarna per taak de uitslag
ophalen (`get_task`) zodra die klaar is (meestal na ±5 minuten). Basic auth met
`DATAFORSEO_LOGIN` (de API-login uit het DataForSEO-dashboard, niet het e-mailadres) en
`DATAFORSEO_PASSWORD`. Fouten worden vertaald naar `DataForSeoServiceError` met een `code`.

Statuscodes van DataForSEO (in de JSON, naast de HTTP-status):
- top-level `status_code` 20000 = verzoek in orde;
- per taak: 20100 = taak aangemaakt (task_post), 20000 = klaar met `result` (task_get),
  40601 "Task Handed" en 40602 "Task In Queue" = nog niet klaar; elke andere code is een fout.

Gemeten op 7-12-2026 (zie het plan van Concurrentmonitoring): zonder
`resolve_poisoned_results` geeft Google via DataForSEO rommelresultaten; de client zet die
instelling daarom altijd aan ($0,0012 per zoekopdracht in de standaardwachtrij).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from app.core.config import settings
from app.services.site_matching import normalize_host

API_URL = "https://api.dataforseo.com/v3"
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 15.0
# DataForSEO accepteert hooguit 100 taken per POST.
MAX_TASKS_PER_POST = 100

# Nederland, Nederlands, google.nl, desktop. De locatie is een parameter van `post_tasks`, zodat
# een zoeklocatie per klant later kan.
DEFAULT_LOCATION_CODE = 2528
DEFAULT_LANGUAGE_CODE = "nl"
SE_DOMAIN = "google.nl"
DEVICE = "desktop"
DEPTH = 10
TOP_N = 10

STATUS_OK = 20000
STATUS_TASK_CREATED = 20100
STATUS_TASK_HANDED = 40601
STATUS_TASK_IN_QUEUE = 40602
PENDING_STATUSES = frozenset({STATUS_TASK_HANDED, STATUS_TASK_IN_QUEUE})


class DataForSeoServiceError(Exception):
    def __init__(self, message: str, code: str = "dataforseo_error"):
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class PostedTask:
    """Eén geposte taak: het taak-id en de kosten, of een foutmelding (dan geen id)."""

    keyword: str
    task_id: str | None = None
    cost: float = 0.0
    error: str | None = None


@dataclass(frozen=True)
class TaskResult:
    """Uitslag van `get_task`: `state` is "ready", "pending" of "error"."""

    state: str
    result: dict[str, Any] | None = None
    cost: float = 0.0
    error: str | None = None


@dataclass(frozen=True)
class Top10:
    """De gewone resultaten (hooguit 10, op positie) en het aantal overgeslagen items zonder URL."""

    entries: list[dict[str, Any]] = field(default_factory=list)
    skipped: int = 0


def is_configured() -> bool:
    return bool(settings.dataforseo_login.strip() and settings.dataforseo_password.strip())


def _retry_wait(response: httpx.Response | None, attempt: int) -> float:
    header = response.headers.get("Retry-After") if response is not None else None
    try:
        wait = float(header) if header else float(2 ** attempt)
    except ValueError:
        wait = float(2 ** attempt)
    return max(0.0, min(wait, MAX_RETRY_WAIT_SECONDS))


def _message(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict) and payload.get("status_message"):
        return str(payload["status_message"])[:300]
    return fallback


def _request(
    method: str,
    path: str,
    *,
    json: Any = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Voer één request uit en geef de JSON-payload terug (top-level `status_code` 20000).

    `client` is alleen bedoeld voor tests (httpx.MockTransport).
    """
    if not is_configured():
        raise DataForSeoServiceError(
            "DataForSEO is niet gekoppeld: DATAFORSEO_LOGIN of DATAFORSEO_PASSWORD ontbreekt in de "
            "backend-configuratie.",
            code="not_configured",
        )
    auth = (settings.dataforseo_login.strip(), settings.dataforseo_password.strip())
    owns_client = client is None
    http = client or httpx.Client(timeout=settings.dataforseo_request_timeout_seconds)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            last_attempt = attempt == MAX_ATTEMPTS
            try:
                response = http.request(method, f"{API_URL}{path}", auth=auth, json=json,
                                        headers={"Accept": "application/json"})
            except httpx.TimeoutException as exc:
                raise DataForSeoServiceError("Timeout bij verbinden met DataForSEO.", code="timeout") from exc
            except httpx.HTTPError as exc:
                raise DataForSeoServiceError(
                    "Kon geen verbinding maken met DataForSEO.", code="connection_error"
                ) from exc

            if response.status_code == 401:
                raise DataForSeoServiceError(
                    "DataForSEO weigert de inlog (controleer DATAFORSEO_LOGIN en DATAFORSEO_PASSWORD; de login "
                    "is de API-login, niet het e-mailadres).",
                    code="unauthorized",
                )
            if response.status_code == 402:
                raise DataForSeoServiceError(
                    "Het tegoed bij DataForSEO is op. Waardeer het account op.", code="payment_required"
                )
            if response.status_code == 429 or response.status_code >= 500:
                if last_attempt:
                    code = "rate_limited" if response.status_code == 429 else "dataforseo_error"
                    raise DataForSeoServiceError(
                        f"DataForSEO is tijdelijk niet beschikbaar (HTTP {response.status_code}).", code=code
                    )
                time.sleep(_retry_wait(response, attempt))
                continue

            try:
                payload = response.json()
            except ValueError as exc:
                raise DataForSeoServiceError("Onleesbaar antwoord van DataForSEO.", code="dataforseo_error") from exc
            if response.status_code >= 400:
                raise DataForSeoServiceError(
                    f"DataForSEO-fout: {_message(payload, f'HTTP {response.status_code}')}", code="dataforseo_error"
                )
            if not isinstance(payload, dict):
                raise DataForSeoServiceError("Onleesbaar antwoord van DataForSEO.", code="dataforseo_error")
            status = payload.get("status_code")
            if status == 40200:
                raise DataForSeoServiceError(
                    "Het tegoed bij DataForSEO is op. Waardeer het account op.", code="payment_required"
                )
            if status == 40100:
                raise DataForSeoServiceError("DataForSEO weigert de inlog.", code="unauthorized")
            if status != STATUS_OK:
                raise DataForSeoServiceError(
                    f"DataForSEO-fout: {_message(payload, f'status {status}')}", code="dataforseo_error"
                )
            return payload
        raise DataForSeoServiceError("DataForSEO-request mislukt.", code="dataforseo_error")
    finally:
        if owns_client:
            http.close()


def _tasks(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [task for task in (payload.get("tasks") or []) if isinstance(task, dict)]


def _cost(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _echoed_keyword(task: dict[str, Any]) -> str | None:
    data = task.get("data")
    keyword = data.get("keyword") if isinstance(data, dict) else None
    return keyword if isinstance(keyword, str) else None


def post_tasks(
    keywords: list[str],
    *,
    tag: str,
    location_code: int = DEFAULT_LOCATION_CODE,
    language_code: str = DEFAULT_LANGUAGE_CODE,
    device: str = DEVICE,
    depth: int = DEPTH,
    client: httpx.Client | None = None,
) -> list[PostedTask]:
    """Post één SERP-taak per zoekwoord (standaardwachtrij), in porties van hooguit 100.

    `device` ("desktop" of "mobile") en `depth` (aantal resultaten; elke 10 extra kost een extra
    zoekopdracht) hebben de waarden van Concurrentmonitoring als standaard; Posities volgt dieper.

    Geeft per zoekwoord (in de volgorde van de invoer) het taak-id en de kosten terug; een taak
    met een foutstatus (niet 20100) krijgt `error` en geen id. Een fout van het hele verzoek
    wordt een `DataForSeoServiceError`.
    """
    posted: list[PostedTask] = []
    for start in range(0, len(keywords), MAX_TASKS_PER_POST):
        chunk = keywords[start:start + MAX_TASKS_PER_POST]
        body = [
            {
                "keyword": keyword,
                "location_code": location_code,
                "language_code": language_code,
                "se_domain": SE_DOMAIN,
                "device": device,
                "depth": depth,
                # Verplicht: zonder deze instelling geeft Google rommelresultaten (getest 7-12-2026).
                "resolve_poisoned_results": True,
                "tag": tag,
            }
            for keyword in chunk
        ]
        payload = _request("POST", "/serp/google/organic/task_post", json=body, client=client)
        tasks = _tasks(payload)
        by_keyword: dict[str, dict[str, Any]] = {}
        for task in tasks:
            echoed = _echoed_keyword(task)
            if echoed is not None:
                by_keyword.setdefault(echoed, task)
        for index, keyword in enumerate(chunk):
            # DataForSEO geeft de taken in de volgorde van de invoer; het zoekwoord in `data` is de controle.
            task = tasks[index] if index < len(tasks) else None
            if task is None or _echoed_keyword(task) not in (None, keyword):
                task = by_keyword.get(keyword)
            if task is None:
                posted.append(PostedTask(keyword=keyword, error="Geen taak teruggekregen van DataForSEO."))
                continue
            status = task.get("status_code")
            task_id = task.get("id")
            if status != STATUS_TASK_CREATED or not isinstance(task_id, str) or not task_id:
                message = str(task.get("status_message") or f"status {status}")[:200]
                posted.append(PostedTask(keyword=keyword, cost=_cost(task.get("cost")),
                                         error=f"Taak niet aangemaakt: {message}"))
                continue
            posted.append(PostedTask(keyword=keyword, task_id=task_id, cost=_cost(task.get("cost"))))
    return posted


def get_task(task_id: str, *, client: httpx.Client | None = None) -> TaskResult:
    """Uitslag van één taak: "ready" met de eerste `result`, "pending" of "error"."""
    payload = _request("GET", f"/serp/google/organic/task_get/regular/{task_id}", client=client)
    tasks = _tasks(payload)
    if not tasks:
        return TaskResult(state="error", error="Geen taak in het antwoord van DataForSEO.")
    task = tasks[0]
    status = task.get("status_code")
    if status in PENDING_STATUSES:
        return TaskResult(state="pending")
    if status != STATUS_OK:
        message = str(task.get("status_message") or f"status {status}")[:200]
        return TaskResult(state="error", error=f"DataForSEO-fout: {message}")
    results = [item for item in (task.get("result") or []) if isinstance(item, dict)]
    if not results:
        return TaskResult(state="error", error="DataForSEO gaf geen uitslag terug.")
    return TaskResult(state="ready", result=results[0], cost=_cost(task.get("cost")))


def tasks_ready(*, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    """De taken die klaar zijn om op te halen: lijst van `{id, tag, ...}` (kan leeg zijn)."""
    payload = _request("GET", "/serp/google/organic/tasks_ready", client=client)
    ready: list[dict[str, Any]] = []
    for task in _tasks(payload):
        for item in task.get("result") or []:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                ready.append(item)
    return ready


# Volgparameters die Google en advertentieplatforms aan een URL hangen. `srsltid` wisselt per
# zoekopdracht; zonder opschonen lijkt dezelfde pagina elke run een nieuwe URL.
_TRACKING_PARAMS = frozenset({"srsltid", "gclid", "gbraid", "wbraid", "fbclid", "msclkid", "dclid"})


def _is_tracking_param(name: str) -> bool:
    lowered = name.lower()
    return lowered in _TRACKING_PARAMS or lowered.startswith("utm_")


def _http_url(value: Any) -> str | None:
    """Bruikbare http(s)-URL zonder volgparameters en zonder fragment, anders None."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if not parsed.query and not parsed.fragment:
        return url
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    kept = [(name, val) for name, val in pairs if not _is_tracking_param(name)]
    query = parsed.query if len(kept) == len(pairs) else urlencode(kept)
    return urlunparse(parsed._replace(query=query, fragment=""))


def organic_top10(result: dict[str, Any] | None) -> Top10:
    """De gewone resultaten uit één uitslag: `[{position, url, domain, title}]`, op positie.

    Alleen items met `type == "organic"`; de positie is `rank_group` (de plek tussen de gewone
    resultaten, niet `rank_absolute`), hooguit 10. Een item zonder bruikbare http(s)-URL wordt
    overgeslagen en geteld. `domain` is kleine letters zonder `www.` (`normalize_host`, dezelfde
    regel als `host_of` elders).
    """
    entries: list[dict[str, Any]] = []
    skipped = 0
    seen: set[int] = set()
    for item in (result or {}).get("items") or []:
        if not isinstance(item, dict) or item.get("type") != "organic":
            continue
        position = item.get("rank_group")
        if isinstance(position, bool) or not isinstance(position, int) or position < 1 or position > TOP_N:
            continue
        url = _http_url(item.get("url"))
        if url is None:
            skipped += 1
            continue
        if position in seen:
            continue
        seen.add(position)
        domain = normalize_host(url)
        title = item.get("title")
        entries.append({
            "position": position,
            "url": url,
            "domain": domain,
            "title": title.strip() or None if isinstance(title, str) else None,
        })
    entries.sort(key=lambda entry: entry["position"])
    return Top10(entries=entries[:TOP_N], skipped=skipped)


__all__ = [
    "DataForSeoServiceError",
    "PostedTask",
    "TaskResult",
    "Top10",
    "get_task",
    "is_configured",
    "organic_top10",
    "post_tasks",
    "tasks_ready",
]

"""Fouten van Claude (`AnthropicServiceError`) als HTTP-fout voor de synchrone endpoints
(fixprompt, schema-markup)."""
from __future__ import annotations

from fastapi import HTTPException

from app.services.anthropic import AnthropicServiceError

NOT_CONFIGURED = "Claude is niet gekoppeld: ANTHROPIC_API_KEY ontbreekt in de backend-configuratie."

# Code van `AnthropicServiceError` → HTTP-status; de rest wordt 502.
_STATUS = {
    "not_configured": 400,
    "rate_limited": 429,
    "timeout": 504,
}


def claude_http_error(exc: AnthropicServiceError, prefix: str) -> HTTPException:
    """`prefix`: bv. "De prompt kon niet worden gemaakt." (niet bij een ontbrekende sleutel)."""
    status = _STATUS.get(exc.code, 502)
    if exc.code == "not_configured":
        detail = exc.message or NOT_CONFIGURED
    elif exc.code == "rate_limited":
        detail = (f"{prefix} Claude is overbelast of de limiet van de bureausleutel is bereikt. "
                  "Probeer het over een paar minuten opnieuw.")
    elif exc.code == "timeout":
        detail = f"{prefix} Claude reageerde niet op tijd. Probeer het opnieuw."
    else:
        detail = f"{prefix} Claude gaf een fout: {exc.message}"
    return HTTPException(status_code=status, detail=detail)

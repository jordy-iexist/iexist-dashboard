from pydantic import BaseModel


# Instellingen › Bureau › AI-modellen (één keuze voor het hele bureau).
class AIModelFunction(BaseModel):
    key: str
    label: str
    group: str
    # Opgeslagen model; None = het standaardmodel.
    model: str | None = None
    # Het model dat de functie gebruikt (opgeslagen `claude-…`-naam, anders het standaardmodel).
    effective_model: str
    # False: opgeslagen waarde is geen `claude-`-naam, of staat niet in de lijst van Anthropic.
    valid: bool


class AIModelSettingsResponse(BaseModel):
    functions: list[AIModelFunction]
    groups: list[str]
    default_model: str
    available_models: list[str]
    # "api" = uit Anthropic's Models API; "static" = vaste lijst (API niet bereikbaar).
    available_models_source: str


class AIModelSettingsUpdateRequest(BaseModel):
    # {function_key: model}; None of "" = terug naar het standaardmodel.
    models: dict[str, str | None]

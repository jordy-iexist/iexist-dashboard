// Zoekwoorden › overzicht: de stappen in de volgorde waarin je de schermen doorloopt.
// De backend levert per stap de stand; titels, uitleg en links staan hier en in de kaarten.

import { customerHref, type CustomerSection } from "@/lib/active-customer"

// --- Types (spiegel van GET /api/keywords/customers/{id}/steps) -----------------------------

export type StepKey =
  | "profile"
  | "research"
  | "monitoring"
  | "competitors"
  | "content_gap"
  | "theme_map"
  | "opportunities"
  | "detail"

export type StepState = "todo" | "running" | "done" | "failed" | "blocked"

export type Step = {
  key: StepKey
  state: StepState
  /** Waar bij Themakaart en Zoekwoorddetail; die worden nooit "Volgende stap". */
  optional: boolean
  completed_at: string | null
  /** Korte regel van de backend, bijv. "Frequentie staat op Uit". */
  detail: string | null
  blocked_by: StepKey | null
  /** Diensten (profile), gekozen zoekwoorden (monitoring), uitgewerkte zoekwoorden (detail). */
  count: number | null
}

export type StepsResponse = {
  steps: Step[]
  /** De eerste stap die niet gedaan en niet geblokkeerd is; null als alles gedaan is. */
  next: StepKey | null
}

// --- Vaste gegevens per stap ----------------------------------------------------------------

export type StepInfo = {
  title: string
  /** Waarom deze stap op deze plek staat. */
  why: string
  section: CustomerSection
  /** Label naast de titel, bijv. "Optioneel". */
  label?: string
  /** Hoort niet bij de genummerde volgorde (Zoekwoorddetail). */
  unnumbered?: boolean
}

export const STEP_INFO: Record<StepKey, StepInfo> = {
  profile: {
    title: "Klantprofiel: diensten invullen",
    why: "Het zoekwoordonderzoek gebruikt de diensten als bron; zonder diensten valt er niets te onderzoeken.",
    section: "profiel",
  },
  research: {
    title: "Zoekwoordonderzoek",
    why: "Zoekt zoekwoorden bij de diensten uit het klantprofiel; Monitoring haalt hier zijn voorstel uit.",
    section: "zoekwoordOnderzoek",
  },
  monitoring: {
    title: "Monitoring: zoekwoorden kiezen en controleren",
    why: "Stelt 20 zoekwoorden uit het onderzoek voor en haalt per controle de top 10 in Google op; daaruit komen de concurrenten.",
    section: "monitoring",
  },
  competitors: {
    title: "Concurrenten",
    why: "Haalt de concurrenten uit de top 10 van de laatste controle in Monitoring, in plaats van ze via Ahrefs te zoeken.",
    section: "zoekwoordConcurrenten",
  },
  content_gap: {
    title: "Content gap",
    why: "Zoekt zoekwoorden waarop de concurrenten scoren en de klant niet, en heeft daarvoor een voltooide concurrentenscan met minstens 2 concurrenten nodig.",
    section: "zoekwoordContentGap",
  },
  theme_map: {
    title: "Themakaart",
    why: "Zet de klant en de concurrenten per thema naast elkaar en heeft, net als de content gap, een scan met minstens 2 concurrenten nodig.",
    section: "zoekwoordThemakaart",
    label: "Optioneel",
  },
  opportunities: {
    title: "Zoekwoordkansen",
    why: "Gebruikt de content gap voor nieuwe pagina's; werk daarna het zoekwoordonderzoek bij, zodat de gap en de kansen erin meetellen.",
    section: "zoekwoordKansen",
  },
  detail: {
    title: "Zoekwoorddetail",
    why: "Werkt één zoekwoord uit en kan op elk moment, los van de volgorde hierboven.",
    section: "zoekwoordDetail",
    label: "Wanneer je wilt",
    unnumbered: true,
  },
}

/** Adres van het scherm achter een stap. */
export function stepHref(key: StepKey, customerId: string) {
  return customerHref(STEP_INFO[key].section, customerId)
}

/** Nog iets aan de gang: de pagina ververst zichzelf tot alles stil staat. */
export function hasRunningStep(response: StepsResponse) {
  return response.steps.some((step) => step.state === "running")
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class KeywordStepsError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "KeywordStepsError"
  }
}

/** De stand van alle stappen. Alleen lezen: dit plant nooit zelf een run in. */
export async function fetchKeywordSteps(customerId: string): Promise<StepsResponse> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/customers/${encodeURIComponent(customerId)}/steps`, {
      cache: "no-store",
    })
  } catch {
    throw new KeywordStepsError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (StepsResponse & { error?: string })
    | null
  if (!response.ok) {
    const message = payload?.error?.trim()
    // FastAPI zonder deze route antwoordt met het Engelse "Not Found".
    if (response.status === 404 && (!message || message === "Not Found")) {
      throw new KeywordStepsError("Dit overzicht is nog niet beschikbaar op de server.", 404)
    }
    throw new KeywordStepsError(message || "Er ging iets mis.", response.status)
  }
  if (!payload || !Array.isArray(payload.steps)) {
    throw new KeywordStepsError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

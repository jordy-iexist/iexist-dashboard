// Werkwijze: de vaste route per klant in 6 fases, van inrichten tot rapporteren.
// De backend levert per fase en per stap de stand; titels, uitleg en links staan hier.

import { customerHref } from "@/lib/active-customer"
import { proposalsHref } from "@/lib/proposals"
import { seoGeoSectionHref } from "@/lib/seo-geo-sections"
import { workBoardHref } from "@/lib/work-queue"

// --- Types (spiegel van GET /api/werkwijze/customers/{id}) ----------------------------------

export type PhaseKey = "inrichten" | "nulmeting" | "onderzoek" | "plannen" | "uitvoeren" | "meten"

export type PhaseState = "done" | "current" | "ongoing" | "todo"

export type StepState = "todo" | "running" | "done" | "failed" | "blocked"

export type WorkflowStep = {
  /** Sleutel van de stap; een onbekende sleutel (nieuwere backend) slaan we over. */
  key: string
  state: StepState
  /** Optionele stappen worden nooit "Volgende stap" en tellen niet mee voor "gedaan". */
  optional: boolean
  completed_at: string | null
  /** Korte regel van de backend, bijv. "2 van 4 gekoppeld" of "Laatst op … (vorig kwartaal)". */
  detail: string | null
  /** Sleutel van de stap die eerst moet; kan in een andere fase staan. */
  blocked_by: string | null
  count: number | null
}

export type WorkflowPhase = {
  key: PhaseKey
  state: PhaseState
  done_count: number
  total: number
  steps: WorkflowStep[]
}

export type WorkflowOverview = {
  /** Alle 6 fases, in volgorde. */
  phases: WorkflowPhase[]
  /** De eerste niet-optionele stap in fase 1 t/m 5 die open staat; null als alles gedaan is. */
  next: { phase: string; step: string } | null
}

// --- Vaste gegevens per fase ----------------------------------------------------------------

export type PhaseInfo = {
  number: number
  title: string
  /** Hoe vaak de fase terugkomt. */
  rhythm: string
  /** Korte uitleg (tegel in "Zo werkt het"). */
  summary: string
  /** Uitleg boven de stappen van de fase. */
  intro: string
}

export const PHASE_INFO: Record<PhaseKey, PhaseInfo> = {
  inrichten: {
    number: 1,
    title: "Inrichten",
    rhythm: "Eenmalig",
    summary: "Profiel, koppelingen en bij een nieuwe site de livegang.",
    intro: "Leg de basis: het profiel en de koppelingen gebruikt elk scherm hierna.",
  },
  nulmeting: {
    number: 2,
    title: "Nulmeting",
    rhythm: "Per kwartaal",
    summary: "Waar staat de site nu? Scan, Search Console en AI-zichtbaarheid.",
    intro: "Waar staat de site nu? Telt als gedaan als de scan en de AI-zichtbaarheid dit kwartaal zijn uitgevoerd.",
  },
  onderzoek: {
    number: 3,
    title: "Onderzoek",
    rhythm: "Per kwartaal",
    summary: "Welke zoekwoorden zijn het waard, en wie zijn de concurrenten?",
    intro: "Welke zoekwoorden zijn het waard? Loop de stappen op volgorde door: elke stap gebruikt de uitkomst van de vorige.",
  },
  plannen: {
    number: 4,
    title: "Plannen & voorstel",
    rhythm: "Per kwartaal",
    summary: "Kansen kiezen en de klant laten akkoord geven.",
    intro: "Kies de kansen, laat Claude het voorstel schrijven en laat de klant via de gedeelde link akkoord geven.",
  },
  uitvoeren: {
    number: 5,
    title: "Uitvoeren",
    rhythm: "Doorlopend",
    summary: "Top 10-analyse, brief, tekst en aanpassingen op de site.",
    intro: "Werk de akkoord gegeven punten uit: van top 10-analyse en brief tot tekst en aanpassingen op de site.",
  },
  meten: {
    number: 6,
    title: "Meten & rapporteren",
    rhythm: "Maandelijks",
    summary: "Posities, verkeer en het maandrapport.",
    intro: "Volg posities en verkeer en stuur elke maand het rapport.",
  },
}

export function isPhaseKey(key: string): key is PhaseKey {
  return key in PHASE_INFO
}

// --- Vaste gegevens per stap ----------------------------------------------------------------

export type StepInfo = {
  /** Naam van het scherm, bijv. "Concurrenten". */
  title: string
  /** Wat je doet, als titel van "Volgende stap", bijv. "Concurrenten bepalen". */
  action: string
  /** Waarom deze stap op deze plek staat. */
  why: string
  href: (customerId: string) => string
  /** Label naast de titel, bijv. "Optioneel". */
  label?: string
  /** Geen opgeslagen stand (Search Console, Analytics): "Wanneer je wilt" in plaats van een pil. */
  noStatus?: boolean
  /** Alleen in de rij "Los te gebruiken" (Zoekwoorddetail), niet tussen de stappen. */
  loose?: boolean
  /** Het getal bij de stap in woorden, als de backend er een meestuurt. */
  countLabel?: (count: number) => string
}

const countFormat = new Intl.NumberFormat("nl-NL")

function counted(one: string, many: string) {
  return (count: number) => (count === 1 ? `1 ${one}` : `${countFormat.format(count)} ${many}`)
}

export const STEP_INFO: Record<string, StepInfo> = {
  // 1 Inrichten
  profile: {
    title: "Klantprofiel",
    action: "Klantprofiel invullen",
    why: "Diensten, doelgroep, regio en tone of voice. Wordt overal hergebruikt, van onderzoek tot brief.",
    href: (id) => customerHref("profiel", id),
    countLabel: counted("dienst", "diensten"),
  },
  connections: {
    title: "Koppelingen",
    action: "Koppelingen instellen",
    why: "Search Console, PRT, Ahrefs en WordPress. Zonder koppeling blijven Nulmeting en Monitoring leeg.",
    href: (id) => `${customerHref("profiel", id)}#koppelingen`,
  },
  livegang: {
    title: "Livegang",
    action: "Livegang doorlopen",
    why: "Opleverchecklist voor een nieuwe of vernieuwde website. Sla over bij een bestaande site.",
    href: (id) => customerHref("oplevering", id),
    label: "Optioneel",
  },
  // 2 Nulmeting
  seo_geo_scan: {
    title: "SEO/GEO-scan",
    action: "SEO/GEO-scan uitvoeren",
    why: "Meet hoe de site er nu voor staat in Google en in AI-zoekmachines; daar komen de aanpassingen uit.",
    href: (id) => customerHref("seoGeo", id),
  },
  search_console: {
    title: "Search Console",
    action: "Search Console bekijken",
    why: "Klikken, vertoningen en posities van de afgelopen maanden. Het scherm haalt de cijfers zelf op.",
    href: (id) => customerHref("searchConsole", id),
    label: "Optioneel",
    noStatus: true,
  },
  ai_visibility: {
    title: "AI-zichtbaarheid",
    action: "AI-zichtbaarheid meten",
    why: "Hoe vaak de klant genoemd wordt in antwoorden van AI-assistenten, via de AI-tracking van PRT.",
    href: (id) => customerHref("aiZichtbaarheid", id),
  },
  // 3 Onderzoek
  research: {
    title: "Zoekwoordonderzoek",
    action: "Zoekwoordonderzoek doen",
    why: "Zoekwoorden op basis van de diensten uit het klantprofiel. De basis voor alles hierna.",
    href: (id) => customerHref("zoekwoordOnderzoek", id),
  },
  monitoring: {
    title: "Monitoring",
    action: "Zoekwoorden kiezen en controleren",
    why: "Kies de zoekwoorden die je volgt. De eerste controle haalt per zoekwoord de top 10 uit Google op.",
    href: (id) => customerHref("monitoring", id),
    countLabel: counted("zoekwoord gekozen", "zoekwoorden gekozen"),
  },
  competitors: {
    title: "Concurrenten",
    action: "Concurrenten bepalen",
    why: "Welke domeinen staan steeds in de top 10? Die kies je als echte concurrenten.",
    href: (id) => customerHref("zoekwoordConcurrenten", id),
  },
  content_gap: {
    title: "Content gap",
    action: "Content gap ophalen",
    why: "Zoekwoorden waarop concurrenten wel scoren en de klant niet. Claude filtert wat bij de diensten past.",
    href: (id) => customerHref("zoekwoordContentGap", id),
  },
  theme_map: {
    title: "Themakaart",
    action: "Themakaart maken",
    why: "Welke thema's dekken concurrenten af en welke nog niet? Handig bij een nieuwe sitestructuur.",
    href: (id) => customerHref("zoekwoordThemakaart", id),
    label: "Optioneel",
  },
  opportunities: {
    title: "Zoekwoordkansen",
    action: "Zoekwoordkansen bepalen",
    why: "Score per zoekwoord op CPC en dienst: wat levert het meeste op? Vult het onderzoek aan.",
    href: (id) => customerHref("zoekwoordKansen", id),
  },
  detail: {
    title: "Zoekwoorddetail",
    action: "Zoekwoord uitwerken",
    why: "Alles over één zoekwoord, op elk moment.",
    href: (id) => customerHref("zoekwoordDetail", id),
    loose: true,
    countLabel: counted("zoekwoord uitgewerkt", "zoekwoorden uitgewerkt"),
  },
  // 4 Plannen & voorstel
  choose: {
    title: "Kansen kiezen",
    action: "Kansen kiezen op de werkvoorraad",
    why: "Kies op de werkvoorraad welke kansen in het voorstel komen; de kaarten van deze klant staan klaar.",
    href: (id) => workBoardHref({ customerId: id }),
  },
  proposal: {
    title: "Voorstel",
    action: "Voorstel laten schrijven",
    why: "Claude schrijft een voorstel van de gekozen kansen; de klant kiest via een gedeelde link.",
    href: (id) => proposalsHref(id),
  },
  approval: {
    title: "Akkoord van de klant",
    action: "Akkoord van de klant",
    why: "De klant kiest via de gedeelde link welke punten door mogen; die kaarten schuiven vanzelf door.",
    href: (id) => proposalsHref(id),
  },
  // 5 Uitvoeren
  top10: {
    title: "Top 10-analyse",
    action: "Top 10-analyse maken",
    why: "Analyse van de top 10 voor één zoekwoord, als opstap naar de content brief.",
    href: (id) => customerHref("analyses", id),
    countLabel: counted("analyse", "analyses"),
  },
  briefs: {
    title: "Content briefs",
    action: "Content brief maken",
    why: "Brief en concepttekst per zoekwoord, in de toon uit het klantprofiel.",
    href: (id) => customerHref("contentBriefs", id),
    countLabel: counted("brief", "briefs"),
  },
  blogs: {
    title: "Blogs",
    action: "Blog of pagina publiceren",
    why: "Schrijf de tekst en zet hem op de WordPress-site van de klant.",
    href: (id) => customerHref("blogs", id),
    countLabel: counted("blog", "blogs"),
  },
  changes: {
    title: "Aanpassingen",
    action: "Aanpassingen doorvoeren",
    why: "Voer de voorstellen uit de SEO/GEO-scan door op de site.",
    href: (id) => seoGeoSectionHref(id, "aanpassingen"),
    countLabel: counted("doorgevoerd", "doorgevoerd"),
  },
  // 6 Meten & rapporteren
  positions: {
    title: "Posities",
    action: "Posities bekijken",
    why: "Dagelijkse posities uit Pro Rank Tracker, op het klantdashboard.",
    href: (id) => customerHref("home", id),
  },
  analytics: {
    title: "Analytics",
    action: "Analytics bekijken",
    why: "Verkeer en aanvragen uit Google Analytics.",
    href: (id) => customerHref("analytics", id),
    label: "Optioneel",
    noStatus: true,
  },
  report: {
    title: "Maandrapport",
    action: "Maandrapport maken",
    why: "Het rapport over de vorige maand, voor de klant.",
    href: (id) => customerHref("maandrapport", id),
  },
}

export function stepInfo(key: string | null | undefined): StepInfo | null {
  return key && Object.hasOwn(STEP_INFO, key) ? STEP_INFO[key] : null
}

/** De getoonde stappen van een fase: bekende sleutels, zonder de losse (Zoekwoorddetail). */
export function phaseSteps(phase: WorkflowPhase): WorkflowStep[] {
  return phase.steps.filter((step) => {
    const info = stepInfo(step.key)
    return info !== null && !info.loose
  })
}

/** Bekende fases in de volgorde van de backend. */
export function knownPhases(overview: WorkflowOverview): WorkflowPhase[] {
  return overview.phases.filter((phase) => isPhaseKey(phase.key))
}

/** Detail en getal van een stap op één regel, bijv. "2 van 4 gekoppeld · 3 diensten". */
export function stepExtra(step: WorkflowStep): string {
  const info = stepInfo(step.key)
  const count = step.count !== null && info?.countLabel ? info.countLabel(step.count) : null
  return [step.detail, count].filter(Boolean).join(" · ")
}

/** "Eerst: Klantprofiel": de titel van de stap die eerst moet, ook als die in een andere fase staat. */
export function blockedLabel(step: WorkflowStep): string {
  const blocker = stepInfo(step.blocked_by)
  return blocker ? `Eerst: ${blocker.title}` : "Kan nog niet"
}

export type NextStep = {
  phase: WorkflowPhase
  step: WorkflowStep
  info: StepInfo
  /** Plek van de stap in de fase (1-based) en het aantal getoonde stappen. */
  position: number
  of: number
}

/** De volgende stap met fase en plek, of null als er geen is (of de sleutels onbekend zijn). */
export function resolveNext(overview: WorkflowOverview): NextStep | null {
  if (!overview.next) return null
  const phase = knownPhases(overview).find((item) => item.key === overview.next?.phase)
  if (!phase) return null
  const steps = phaseSteps(phase)
  const index = steps.findIndex((item) => item.key === overview.next?.step)
  const info = stepInfo(overview.next.step)
  if (index < 0 || !info) return null
  return { phase, step: steps[index], info, position: index + 1, of: steps.length }
}

/** Nog iets aan de gang: de pagina ververst zichzelf tot alles stil staat. */
export function hasRunningStep(overview: WorkflowOverview) {
  return overview.phases.some((phase) => phase.steps.some((step) => step.state === "running"))
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/werkwijze"

export class WerkwijzeError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "WerkwijzeError"
  }
}

/** De stand van alle fases. Alleen lezen: dit start nooit zelf iets. */
export async function fetchWerkwijze(customerId: string): Promise<WorkflowOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/customers/${encodeURIComponent(customerId)}`, {
      cache: "no-store",
    })
  } catch {
    throw new WerkwijzeError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (WorkflowOverview & { error?: string })
    | null
  if (!response.ok) {
    const message = payload?.error?.trim()
    // FastAPI zonder deze route antwoordt met het Engelse "Not Found".
    if (response.status === 404 && (!message || message === "Not Found")) {
      throw new WerkwijzeError("Werkwijze is nog niet beschikbaar op de server.", 404)
    }
    throw new WerkwijzeError(message || "Er ging iets mis.", response.status)
  }
  if (!payload || !Array.isArray(payload.phases)) {
    throw new WerkwijzeError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

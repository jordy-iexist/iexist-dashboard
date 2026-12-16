// Openbare klantpagina van een voorstel (akkoordlijst): types uit het contract, de aanroepen voor
// keuze opslaan en versturen (via de Next-route zonder login `/api/proposal-share/{token}/...`) en
// pure helpers. Vrij van React. Importeert bewust niets uit `@/lib/proposals` (intern).

// --- Types ----------------------------------------------------------------------------------

export type ProposalChoice = "akkoord" | "niet_akkoord" | "vraag"
export type ProposalCategory = "ctr" | "techniek" | "content" | "links" | "update" | "rapport"

export type PublicProposalItem = {
  id: string
  position: number
  category: ProposalCategory
  category_label: string
  title: string
  description: string
  current_text: string
  proposed_text: string
  impact: string
  /** Bij een onderdeel met punten een samenvatting van de keuzes per punt. */
  choice: ProposalChoice | null
  comment: string | null
  /**
   * Wat we op deze pagina aanpassen (paginakaart); gevuld = Nu en Voorstel vallen weg en de klant
   * kiest per punt.
   */
  points?: PublicProposalPoint[] | null
  /** Ronde waarin het onderdeel voor het laatst iets nieuws kreeg (zonder veld: 1). */
  round?: number
  /** Uit een eerdere ronde, zonder nieuwe punten: niets meer te kiezen. */
  locked?: boolean
  /** Eerder onderdeel zonder punten dat klaar is (Doorgevoerd). */
  done?: boolean
  /** Uitkomst na keuze en afhandeling van een vraag (eerdere ronde); null = nog niet bekend. */
  outcome?: "akkoord" | "niet_akkoord" | null
}

/** Eén punt van een onderdeel: Nu + Voorstel, of Aanpak, met de keuze van de klant. */
export type PublicProposalPoint = {
  key: string
  label: string
  current_text: string
  proposed_text: string
  approach: string
  choice: ProposalChoice | null
  comment: string | null
  /** Ronde waarin het punt in het voorstel kwam (zonder veld: 1). */
  round?: number
  /** Uit een eerdere ronde: niets meer te kiezen. */
  locked?: boolean
  /** Eerder punt dat we hebben doorgevoerd. */
  done?: boolean
  /** Uitkomst na keuze en afhandeling van een vraag (eerdere ronde); null = nog niet bekend. */
  outcome?: "akkoord" | "niet_akkoord" | null
}

/** Eén afgeronde eerdere ronde (oudste eerst in `rounds`). */
export type PublicProposalRound = {
  round: number
  shared_at: string | null
  submitted_at: string | null
  submitted_name: string | null
}

export type PublicProposal = {
  customer_name: string
  form_of_address: "je" | "u"
  /** Deel van het e-mailadres vóór de @, met hoofdletter. */
  prepared_by: string | null
  /** "YYYY-MM-DD" */
  created_on: string
  /** "YYYY-MM-DD" */
  reply_by: string | null
  intro: string
  state: "open" | "submitted"
  submitted_at: string | null
  submitted_name: string | null
  items: PublicProposalItem[]
  /** Huidige ronde: 2 en hoger = een aanvulling op een eerder beantwoord voorstel. */
  round?: number
  rounds?: PublicProposalRound[]
}

export type SavedChoice = {
  id: string
  choice: ProposalChoice | null
  comment: string | null
  chosen_at: string | null
  /** Alleen bij een onderdeel met punten: de keuze per punt. */
  points?: { key: string; choice: ProposalChoice | null; comment: string | null }[] | null
}

/** Grenzen uit het contract. */
export const COMMENT_MAX = 2000
export const NAME_MAX = 120

export const CHOICES: readonly ProposalChoice[] = ["akkoord", "niet_akkoord", "vraag"]

// --- Aanroepen ------------------------------------------------------------------------------

/** Fout van een aanroep, met de HTTP-status (409 = al verstuurd, 422 = ongeldig, 429 = te vaak). */
export class ProposalShareError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = "ProposalShareError"
    this.status = status
  }
}

function shareUrl(token: string, path: string) {
  return `/api/proposal-share/${encodeURIComponent(token)}/${path}`
}

async function send<T>(url: string, method: "PUT" | "POST", body: unknown, fallback: string): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
    })
  } catch {
    throw new ProposalShareError("Geen verbinding. Controleer de internetverbinding en probeer het opnieuw.", 0)
  }

  const payload = (await response.json().catch(() => null)) as Record<string, unknown> | null
  if (!response.ok) {
    const message =
      typeof payload?.error === "string" && payload.error.trim()
        ? payload.error
        : typeof payload?.detail === "string" && payload.detail.trim()
          ? payload.detail
          : fallback
    throw new ProposalShareError(message, response.status)
  }
  return payload as T
}

/**
 * Keuze en opmerking van één onderdeel opslaan (`choice: null` wist de keuze). Bij een onderdeel
 * met punten geldt de keuze voor elk punt ("Alles akkoord").
 */
export function saveProposalChoice(
  token: string,
  itemId: string,
  value: { choice: ProposalChoice | null; comment: string | null }
): Promise<SavedChoice> {
  return send<SavedChoice>(
    shareUrl(token, `items/${encodeURIComponent(itemId)}`),
    "PUT",
    value,
    "De keuze kon niet worden opgeslagen. Probeer het opnieuw."
  )
}

/** Keuze en opmerking van één punt van een onderdeel opslaan (`choice: null` wist de keuze). */
export function saveProposalPointChoice(
  token: string,
  itemId: string,
  pointKey: string,
  value: { choice: ProposalChoice | null; comment: string | null }
): Promise<SavedChoice> {
  return send<SavedChoice>(
    shareUrl(token, `items/${encodeURIComponent(itemId)}/points/${encodeURIComponent(pointKey)}`),
    "PUT",
    value,
    "De keuze kon niet worden opgeslagen. Probeer het opnieuw."
  )
}

/** Alle keuzes versturen; geeft de weergave terug met `state: "submitted"`. */
export function submitProposal(token: string, name: string): Promise<PublicProposal> {
  return send<PublicProposal>(
    shareUrl(token, "submit"),
    "POST",
    { name },
    "Versturen is niet gelukt. Probeer het opnieuw."
  )
}

// --- Helpers --------------------------------------------------------------------------------

export type ChoiceCounts = {
  total: number
  akkoord: number
  niet_akkoord: number
  vraag: number
  pending: number
}

export function countChoices(choices: readonly (ProposalChoice | null)[]): ChoiceCounts {
  const counts: ChoiceCounts = { total: choices.length, akkoord: 0, niet_akkoord: 0, vraag: 0, pending: 0 }
  for (const choice of choices) {
    if (choice) counts[choice] += 1
    else counts.pending += 1
  }
  return counts
}

// --- Keuzes per onderdeel of per punt -------------------------------------------------------

/**
 * Eén keuze die de klant maakt: een onderdeel zonder punten, of één punt van een onderdeel met
 * punten. `id` is het onderdeel-id, of `pointUnitId(onderdeel, punt)`.
 */
export type ChoiceUnit = {
  id: string
  itemId: string
  /** Sleutel en volgnummer (0-based) van het punt; null bij een onderdeel zonder punten. */
  pointKey: string | null
  pointIndex: number | null
  choice: ProposalChoice | null
  comment: string | null
}

/** Id van de keuze voor één punt (in de toestand van de klantpagina). */
export function pointUnitId(itemId: string, pointKey: string): string {
  return `${itemId}::${pointKey}`
}

/** Of de klant bij dit onderdeel per punt kiest. */
export function hasPoints(item: Pick<PublicProposalItem, "points">): item is { points: PublicProposalPoint[] } {
  return Array.isArray(item.points) && item.points.length > 0
}

/** Alle keuzes van het voorstel, in de volgorde van de onderdelen en hun punten. */
export function choiceUnits(items: readonly PublicProposalItem[]): ChoiceUnit[] {
  return [...items]
    .sort((a, b) => a.position - b.position)
    .flatMap((item): ChoiceUnit[] =>
      hasPoints(item)
        ? item.points.map((point, index) => ({
            id: pointUnitId(item.id, point.key),
            itemId: item.id,
            pointKey: point.key,
            pointIndex: index,
            choice: point.choice,
            comment: point.comment,
          }))
        : [{ id: item.id, itemId: item.id, pointKey: null, pointIndex: null, choice: item.choice, comment: item.comment }]
    )
}

/**
 * Samenvatting van de keuzes per punt (zelfde regel als de backend): een vraag → vraag; anders
 * minstens één akkoord → akkoord; anders niet akkoord; zolang een punt geen keuze heeft → null.
 */
export function summaryChoice(choices: readonly (ProposalChoice | null)[]): ProposalChoice | null {
  if (choices.length === 0 || choices.some((choice) => !choice)) return null
  if (choices.includes("vraag")) return "vraag"
  return choices.includes("akkoord") ? "akkoord" : "niet_akkoord"
}

// --- Rondes (aanvulling) ----------------------------------------------------------------------

/**
 * Wat de klant nu kiest: onderdelen die niet locked zijn, met alleen hun nieuwe punten. Bij een
 * voorstel zonder aanvulling zijn dat alle onderdelen, ongewijzigd.
 */
export function currentRoundItems(items: readonly PublicProposalItem[]): PublicProposalItem[] {
  return items
    .filter((item) => !item.locked)
    .map((item) =>
      item.points?.some((point) => point.locked)
        ? { ...item, points: item.points.filter((point) => !point.locked) }
        : item
    )
}

/** Eén eerder afgesproken punt of onderdeel, voor de samenvatting. */
export type EarlierEntry = {
  id: string
  label: string
  choice: ProposalChoice | null
  comment: string | null
  done: boolean
}

/** Eerder afgesproken, per onderdeel (in volgorde): de eerdere punten, of het onderdeel zelf. */
export type EarlierGroup = { itemId: string; title: string; entries: EarlierEntry[] }

export function earlierGroups(items: readonly PublicProposalItem[]): EarlierGroup[] {
  return [...items]
    .sort((a, b) => a.position - b.position)
    .flatMap((item): EarlierGroup[] => {
      const points = (item.points ?? []).filter((point) => item.locked || point.locked)
      if (points.length > 0) {
        return [
          {
            itemId: item.id,
            title: item.title,
            entries: points.map((point) => ({
              id: pointUnitId(item.id, point.key),
              label: point.label,
              // Een vraag die we na contact hebben afgehandeld toont de uitkomst, niet "Vraag gesteld".
              choice: point.outcome ?? point.choice,
              comment: point.comment,
              done: Boolean(point.done),
            })),
          },
        ]
      }
      if (!item.locked) return []
      return [
        {
          itemId: item.id,
          title: item.title,
          entries: [
            { id: item.id, label: item.title, choice: item.outcome ?? item.choice, comment: item.comment, done: Boolean(item.done) },
          ],
        },
      ]
    })
}

/** Of het voorstel een aanvulling is (ronde 2 of later) met iets eerder afgesprokens. */
export function isExtension(proposal: Pick<PublicProposal, "round">): boolean {
  return (proposal.round ?? 1) > 1
}

export type CategoryGroup<T> = { label: string; items: T[] }

/** Groepeer op `category_label`, in de volgorde van eerste voorkomen (onderdelen op `position`). */
export function groupByCategory<T extends Pick<PublicProposalItem, "category_label" | "position">>(
  items: readonly T[]
): CategoryGroup<T>[] {
  const sorted = [...items].sort((a, b) => a.position - b.position)
  const groups = new Map<string, T[]>()
  for (const item of sorted) {
    const label = item.category_label.trim() || "Overig"
    const list = groups.get(label)
    if (list) list.push(item)
    else groups.set(label, [item])
  }
  return [...groups.entries()].map(([label, groupItems]) => ({ label, items: groupItems }))
}

const longDate = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Amsterdam",
})

const dayMonth = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "long",
  timeZone: "Europe/Amsterdam",
})

const time = new Intl.DateTimeFormat("nl-NL", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Amsterdam",
})

/** "2026-12-09" als middag UTC (valt in Amsterdam altijd op dezelfde dag); ISO-tijdstip ongewijzigd. */
function parseDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00Z` : value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "9 december 2026"; "" bij een lege of ongeldige waarde. */
export function formatLongDate(value: string | null | undefined): string {
  const date = parseDate(value)
  return date ? longDate.format(date) : ""
}

/** "9 december"; "" bij een lege of ongeldige waarde. */
export function formatDayMonth(value: string | null | undefined): string {
  const date = parseDate(value)
  return date ? dayMonth.format(date) : ""
}

/** "14:32"; "" bij een lege of ongeldige waarde. */
export function formatTime(value: string | null | undefined): string {
  const date = parseDate(value)
  return date ? time.format(date) : ""
}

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
  choice: ProposalChoice | null
  comment: string | null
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
}

export type SavedChoice = {
  id: string
  choice: ProposalChoice | null
  comment: string | null
  chosen_at: string | null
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

/** Keuze en opmerking van één onderdeel opslaan (`choice: null` wist de keuze). */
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

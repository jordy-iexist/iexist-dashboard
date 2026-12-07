/**
 * Content brief en concepttekst per zoekwoord uit een concurrentieanalyse: types, API-aanroepen
 * en het adres van het scherm. Loopt via dezelfde proxy als de analyse (`/api/competitor-analyses`).
 *
 * De types volgen het contract met `backend/app/features/competitor_analysis` (zelfde veldnamen).
 * Kosten in USD (`AiUsage.cost_usd`); tijdstippen zijn ISO-tekst.
 */

import {
  KEYWORD_PARAM,
  analysisHref,
  apiFetch,
  type AiUsage,
  type AnalysisStatus,
} from "@/lib/competitor-analysis"

// --- Types ----------------------------------------------------------------------------------

/** `pending` = in de wachtrij, `brief`/`concept` = die stap loopt. */
export type ContentBriefStatus = "pending" | "brief" | "concept" | "completed" | "failed"

export const ACTIVE_BRIEF_STATUSES: readonly ContentBriefStatus[] = ["pending", "brief", "concept"]

export type HeadingLevel = "h1" | "h2" | "h3"

export type FormOfAddress = "je" | "u"

export type OutlineItem = {
  level: HeadingLevel
  text: string
  /** 2–3 korte punten: wat de sectie moet uitleggen of beantwoorden. Ontbreekt bij oude briefs. */
  points?: string[]
  /** Richtlengte van deze sectie in woorden; null/ontbrekend = geen. */
  words?: number | null
  /** Interne id's van de gekozen onderwerpen en vragen; niet tonen. */
  covers?: string[]
}

export type Brief = {
  /** 2–4 bullets. */
  goal_intent: string[]
  title: string
  meta_description: string
  outline: OutlineItem[]
  /** Richtlengte in woorden. */
  word_count: number
  /** Uit het klantprofiel; null = niet ingevuld. */
  tone_of_voice: string | null
  form_of_address: FormOfAddress | null
  /** Paden op de site van de klant. */
  internal_links: string[]
  schema_types: string[]
}

export type ConceptSection = {
  level: HeadingLevel
  heading: string
  /** Markdown. */
  body: string
  /** Wat de reviewer moet controleren; null = niets. */
  review_note: string | null
}

export type ConceptCheckKey = "topics" | "questions" | "keyword" | "length" | "review"

export type ConceptCheck = {
  key: ConceptCheckKey
  label: string
  ok: boolean
}

export type Concept = {
  version: number
  /** Door de backend geteld. */
  word_count: number
  sections: ConceptSection[]
  checks: ConceptCheck[]
}

/** Antwoord van alle drie de endpoints. */
export type ContentBrief = {
  id: string
  analysis_id: string
  keyword_id: string
  keyword: string
  target_url: string | null
  status: ContentBriefStatus
  error_message: string | null
  analysis_date: string | null
  model: string | null
  ai_usage: AiUsage | null
  created_at: string
  updated_at: string
  completed_at: string | null
  brief: Brief | null
  concept: Concept | null
}

/** Eén rij in het overzicht van content briefs van een klant. */
export type ContentBriefListItem = {
  id: string
  analysis_id: string
  keyword_id: string
  keyword: string
  target_url: string | null
  status: ContentBriefStatus
  error_message: string | null
  /** Title uit de brief; null zolang de brief er niet is. */
  title: string | null
  concept_version: number | null
  /** Woorden van de concepttekst; null zolang die er niet is. */
  word_count: number | null
  analysis_date: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

/**
 * Zoekwoord van een lopende concurrentieanalyse met `auto_brief` waar nog geen brief voor bestaat:
 * de brief volgt zodra de analyse klaar is.
 */
export type ContentBriefUpcoming = {
  analysis_id: string
  keyword_id: string
  keyword: string
  target_url: string | null
  /** Status van de analyse (pending, serp, fetching of analyzing). */
  status: AnalysisStatus
  created_at: string
}

export type ContentBriefListResponse = {
  items: ContentBriefListItem[]
  /** Ontbreekt bij een oudere backend: behandelen als leeg. */
  upcoming?: ContentBriefUpcoming[]
}

export const BRIEF_STATUS_LABELS: Record<ContentBriefStatus, string> = {
  pending: "In de wachtrij",
  brief: "Brief wordt opgesteld",
  concept: "Tekst wordt geschreven",
  completed: "Concept klaar",
  failed: "Mislukt",
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isBriefActive(status: ContentBriefStatus) {
  return ACTIVE_BRIEF_STATUSES.includes(status)
}

/** Oude opzet: geen enkele kop in de structuur heeft punten ("wat erin moet"). */
export function isLegacyBrief(brief: Brief) {
  return !brief.outline.some((item) => (item.points?.length ?? 0) > 0)
}

/** Eén kop in de lijst "Structuur & tekst": wat de brief vraagt en wat er geschreven is. */
export type BriefSectionPart = {
  level: HeadingLevel
  /** Koptekst: die van de geschreven sectie als die er is (zo staat hij ook in de kopie), anders die uit de brief. */
  heading: string
  /** Punten uit de brief; leeg bij een oude brief of een sectie zonder kop in de brief. */
  points: string[]
  /** Richtlengte uit de brief; null = geen. */
  words: number | null
  /** De bijbehorende sectie uit de concepttekst; null = (nog) geen tekst bij deze kop. */
  section: ConceptSection | null
  /** Er staat een kop voor in de brief (false = alleen tekst, zonder bijpassende kop). */
  inBrief: boolean
}

/** Eén rij: een H1 of H2 met de H3's die erop volgen. Een H3 vóór de eerste H1/H2 wordt een eigen rij. */
export type BriefSection = BriefSectionPart & {
  children: BriefSectionPart[]
}

/** Kop vergelijken zonder verschil in hoofdletters en witruimte. */
function normalizeHeading(text: string) {
  return text.toLowerCase().replace(/\s+/g, " ").trim()
}

/**
 * De rijen van "Structuur & tekst": de structuur uit de brief met per kop de geschreven sectie.
 *
 * Koppelen:
 * 1. Op positie als de brief en de tekst evenveel koppen hebben met per positie hetzelfde niveau.
 * 2. Anders op gelijke koptekst (hoofdletters en witruimte genegeerd), elke sectie hooguit één keer.
 * 3. Wat dan overblijft heeft geen koppeling: een kop zonder tekst houdt `section: null`; een sectie
 *    zonder kop wordt met `keepUnmatched` (standaard) een eigen rij (`inBrief: false`), ingevoegd op
 *    de plek waar hij in de tekst staat. Zo verdwijnt er geen geschreven tekst van het scherm.
 *    Tijdens een run (nieuwe brief naast de oude tekst) kan de aanroeper ze weglaten.
 *
 * Daarna groeperen: elke H1 of H2 begint een rij, de H3's die erop volgen worden kinderen.
 */
export function briefSections(
  brief: Brief | null,
  concept: Concept | null,
  { keepUnmatched = true }: { keepUnmatched?: boolean } = {}
): BriefSection[] {
  const outline = brief?.outline ?? []
  const sections = concept?.sections ?? []

  // Per kop uit de brief: de index van de bijbehorende sectie, of -1.
  let matches: number[]
  const positional =
    outline.length === sections.length && outline.every((item, index) => item.level === sections[index].level)
  if (positional) {
    matches = outline.map((_, index) => index)
  } else {
    const byText = new Map<string, number[]>()
    sections.forEach((section, index) => {
      const key = normalizeHeading(section.heading)
      byText.set(key, [...(byText.get(key) ?? []), index])
    })
    matches = outline.map((item) => byText.get(normalizeHeading(item.text))?.shift() ?? -1)
  }

  const used = new Set(matches.filter((index) => index >= 0))
  const leftovers = keepUnmatched ? sections.map((_, index) => index).filter((index) => !used.has(index)) : []

  const fromSection = (index: number): BriefSectionPart => ({
    level: sections[index].level,
    heading: sections[index].heading,
    points: [],
    words: null,
    section: sections[index],
    inBrief: false,
  })

  // Platte volgorde: de koppen uit de brief; losse secties vóór de eerste kop die later in de tekst staat.
  const flat: BriefSectionPart[] = []
  let next = 0
  outline.forEach((item, position) => {
    const match = matches[position]
    if (match >= 0) {
      while (next < leftovers.length && leftovers[next] < match) flat.push(fromSection(leftovers[next++]))
    }
    const section = match >= 0 ? sections[match] : null
    flat.push({
      level: item.level,
      heading: section?.heading.trim() || item.text,
      points: (item.points ?? []).map((point) => point.trim()).filter(Boolean),
      words: typeof item.words === "number" && item.words > 0 ? item.words : null,
      section,
      inBrief: true,
    })
  })
  while (next < leftovers.length) flat.push(fromSection(leftovers[next++]))

  const rows: BriefSection[] = []
  for (const part of flat) {
    const current = rows[rows.length - 1]
    if (part.level === "h3" && current && current.level !== "h3") current.children.push(part)
    else rows.push({ ...part, children: [] })
  }
  return rows
}

/** Richtlengte van een rij: de kop plus zijn H3's; null als geen van allen er een heeft. */
export function sectionWords(row: BriefSection) {
  const values = [row.words, ...row.children.map((child) => child.words)].filter((value): value is number => value !== null)
  return values.length > 0 ? values.reduce((sum, value) => sum + value, 0) : null
}

/** Het scherm met brief en concept voor één zoekwoord. */
export function briefHref(customerId: string, analysisId: string, keywordId: string) {
  return `${analysisHref(customerId, analysisId)}/brief?${new URLSearchParams({ [KEYWORD_PARAM]: keywordId })}`
}

/** Modelnaam leesbaar: "claude-sonnet-5-5" → "Claude Sonnet 5.5"; null → "Claude". */
export function modelLabel(model: string | null | undefined) {
  if (!model?.trim()) return "Claude"
  const parts = model.trim().split("-")
  const words: string[] = []
  const version: string[] = []
  for (const part of parts) {
    if (/^\d+$/.test(part) && part.length <= 2) version.push(part)
    else if (version.length === 0 && !/^\d{6,}$/.test(part)) words.push(part.charAt(0).toUpperCase() + part.slice(1))
  }
  return [...words, version.join(".")].filter(Boolean).join(" ")
}

// --- API ------------------------------------------------------------------------------------

const briefPath = (analysisId: string, keywordId: string) =>
  `/analyses/${encodeURIComponent(analysisId)}/keywords/${encodeURIComponent(keywordId)}/brief`

/** Content briefs van een klant, laatst bijgewerkte eerst. */
export function fetchBriefs(customerId: string, limit?: number) {
  const query = limit ? `?${new URLSearchParams({ limit: String(limit) })}` : ""
  return apiFetch<ContentBriefListResponse>(`/customers/${encodeURIComponent(customerId)}/briefs${query}`)
}

/** De brief van een zoekwoord; 404 als er nog geen is. */
export function fetchBrief(analysisId: string, keywordId: string) {
  return apiFetch<ContentBrief>(briefPath(analysisId, keywordId))
}

/**
 * Start de brief (of herstart na `failed`; de backend hervat vanaf de mislukte stap).
 * 400 als het zoekwoord niet klaar is, 409 als er al een loopt of klaar is, 503 zonder wachtrij of sleutel.
 */
export function startBrief(analysisId: string, keywordId: string) {
  return apiFetch<ContentBrief>(briefPath(analysisId, keywordId), { method: "POST" })
}

/** Alleen de concepttekst opnieuw schrijven; 409 als er geen brief is of er een run loopt. */
export function regenerateConcept(analysisId: string, keywordId: string) {
  return apiFetch<ContentBrief>(`${briefPath(analysisId, keywordId)}/concept`, { method: "POST" })
}

/**
 * De brief én daarna de concepttekst opnieuw maken (twee Claude-aanroepen). De oude brief en tekst
 * blijven in het antwoord staan tot de nieuwe klaar zijn. 409 als er een run loopt of er geen brief
 * is, 503 zonder Claude of wachtrij.
 */
export function regenerateBrief(analysisId: string, keywordId: string) {
  return apiFetch<ContentBrief>(`${briefPath(analysisId, keywordId)}/regenerate`, { method: "POST" })
}

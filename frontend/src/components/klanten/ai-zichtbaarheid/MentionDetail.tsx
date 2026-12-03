"use client"

import { useEffect, useState } from "react"
import { ArrowLeft, ArrowRight, RotateCcw } from "lucide-react"

import { ResultCard, formatShortDate, shortUrl } from "@/components/klanten/analyses/result-parts"
import { SentimentBadge } from "@/components/klanten/ai-zichtbaarheid/SentimentBadge"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  fetchPromptDetail,
  type PromptDetail,
  type PromptDetailLink,
  type PromptDetailPlatform,
} from "@/lib/ai-visibility"

/** Zoveel geciteerde bronnen tonen we (eigen links eerst). */
const MAX_SOURCES = 5

const BEGIN_MARK = "[Begin van markering]"
const END_MARK = "[Einde van markering]"

type Segment = { text: string; marked: boolean }

/** Tekst met de PRT-markeringen: de stukken ertussen gemarkeerd, de markeringen zelf weg. */
function segmentsFromMarkers(text: string): Segment[] {
  const segments: Segment[] = []
  let rest = text
  while (rest.length > 0) {
    const begin = rest.indexOf(BEGIN_MARK)
    if (begin === -1) {
      segments.push({ text: rest.replaceAll(END_MARK, ""), marked: false })
      break
    }
    if (begin > 0) segments.push({ text: rest.slice(0, begin).replaceAll(END_MARK, ""), marked: false })
    const afterBegin = rest.slice(begin + BEGIN_MARK.length)
    const end = afterBegin.indexOf(END_MARK)
    if (end === -1) {
      segments.push({ text: afterBegin.replaceAll(BEGIN_MARK, ""), marked: true })
      break
    }
    segments.push({ text: afterBegin.slice(0, end), marked: true })
    rest = afterBegin.slice(end + END_MARK.length)
  }
  return segments.filter((segment) => segment.text.length > 0)
}

/** Tekst zonder markeringen: de vermeldingszinnen (voor zover letterlijk terug te vinden) gemarkeerd. */
function segmentsFromSentences(text: string, sentences: string[]): Segment[] {
  const ranges: [number, number][] = []
  for (const sentence of sentences) {
    const needle = sentence.trim()
    if (!needle) continue
    let from = 0
    while (from < text.length) {
      const index = text.indexOf(needle, from)
      if (index === -1) break
      ranges.push([index, index + needle.length])
      from = index + needle.length
    }
  }
  if (ranges.length === 0) return [{ text, marked: false }]

  ranges.sort((a, b) => a[0] - b[0])
  const merged: [number, number][] = []
  for (const range of ranges) {
    const last = merged[merged.length - 1]
    if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1])
    else merged.push([...range])
  }

  const segments: Segment[] = []
  let cursor = 0
  for (const [start, end] of merged) {
    if (start > cursor) segments.push({ text: text.slice(cursor, start), marked: false })
    segments.push({ text: text.slice(start, end), marked: true })
    cursor = end
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor), marked: false })
  return segments
}

function answerSegments(platform: PromptDetailPlatform): Segment[] {
  const text = platform.answer_text ?? ""
  if (text.includes(BEGIN_MARK)) return segmentsFromMarkers(text)
  return segmentsFromSentences(text, platform.mention_sentences)
}

/** Eigen links eerst, dan op positie in het antwoord; dubbele URL's één keer. */
function sortedSources(links: PromptDetailLink[]) {
  const seen = new Set<string>()
  return [...links]
    .sort((a, b) => Number(b.is_own) - Number(a.is_own) || (a.rank ?? Infinity) - (b.rank ?? Infinity))
    .filter((link) => {
      if (seen.has(link.url)) return false
      seen.add(link.url)
      return true
    })
}

/** Positie: "#2 van 5" tussen de merken volgens Claude; zonder analyse de PRT-positie. */
function Position({ platform }: { platform: PromptDetailPlatform }) {
  if (platform.position != null) {
    return (
      <span title="Plek van de klant tussen de merken die dit antwoord noemt (volgens Claude)">
        #{platform.position}
        {platform.brands_count != null && <> van {platform.brands_count}</>}
      </span>
    )
  }
  if (platform.mentioned) return <>{platform.rank != null && !platform.analyzed ? `#${platform.rank}` : "Genoemd"}</>
  return <span className="text-[#b42318] dark:text-red-400">Niet genoemd</span>
}

/** Eén eerdere PRT-meting: genoemd, niet genoemd of toen nog niet gevolgd. */
function EarlierValue({ measured, rank }: { measured: boolean | undefined; rank: number | null | undefined }) {
  if (measured === undefined) return <span className="text-muted-foreground">—</span>
  if (!measured) return <span className="font-normal text-muted-foreground">nog niet gevolgd</span>
  return rank != null ? (
    <span className="text-[#027a48] dark:text-green-400">genoemd</span>
  ) : (
    <span className="font-normal text-muted-foreground">niet genoemd</span>
  )
}

/** "Eerdere metingen" van ProRankTracker op dit platform: gisteren, een week en een maand geleden. */
function EarlierMeasurements({ platform }: { platform: PromptDetailPlatform }) {
  const rows: { label: string; measured: boolean | undefined; rank: number | null | undefined }[] = [
    { label: "gisteren", measured: platform.measured_yesterday, rank: platform.rank_yesterday },
    { label: "week geleden", measured: platform.measured_week_ago, rank: platform.rank_week_ago },
    { label: "maand geleden", measured: platform.measured_month_ago, rank: platform.rank_month_ago },
  ]
  return (
    <ul className="flex flex-col gap-0.5">
      {rows.map((row) => (
        <li key={row.label}>
          <span className="font-normal text-muted-foreground">{row.label}: </span>
          <EarlierValue measured={row.measured} rank={row.rank} />
        </li>
      ))}
    </ul>
  )
}

function DetailRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <dt className="w-[150px] shrink-0 text-[13px] text-muted-foreground">{label}</dt>
      <dd className="min-w-0 flex-1 text-[13px] font-semibold break-words">{children}</dd>
    </div>
  )
}

function DetailSkeleton() {
  return (
    <div className="flex flex-col gap-6 lg:flex-row" aria-busy="true" aria-label="Antwoord laden">
      <div className="flex flex-1 flex-col gap-2 rounded-lg bg-muted/60 px-4 py-3.5">
        <Skeleton className="h-3.5 w-48 max-w-full" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-3.5 w-full opacity-70" />
        <Skeleton className="h-3.5 w-4/5 opacity-60" />
      </div>
      <div className="flex flex-col gap-3 lg:w-[380px]">
        {Array.from({ length: 5 }, (_, index) => (
          <div key={index} className="flex gap-3">
            <Skeleton className="h-3.5 w-28" />
            <Skeleton className="h-3.5 flex-1 opacity-70" />
          </div>
        ))}
      </div>
    </div>
  )
}

function PlatformAnswer({
  detail,
  platform,
  index,
  onIndex,
}: {
  detail: PromptDetail
  platform: PromptDetailPlatform
  index: number
  onIndex: (index: number) => void
}) {
  const traits = platform.traits ?? []
  const sources = sortedSources(platform.links)
  const shownSources = sources.slice(0, MAX_SOURCES)
  const segments = platform.answer_text ? answerSegments(platform) : []
  const previous = detail.platforms[index - 1]
  const next = detail.platforms[index + 1]

  return (
    <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
      <div className="min-w-0 flex-1 rounded-lg bg-[#f9fafb] px-4 py-3.5 dark:bg-muted/50">
        {platform.answer_text ? (
          <p className="max-h-[480px] overflow-y-auto text-[13px] leading-relaxed whitespace-pre-wrap break-words text-[#344054] dark:text-foreground/90">
            {segments.map((segment, segmentIndex) =>
              segment.marked ? (
                <mark
                  key={segmentIndex}
                  className="rounded-md bg-[#e0e7ff] px-1 py-0.5 text-foreground box-decoration-clone dark:bg-indigo-500/25"
                >
                  {segment.text}
                </mark>
              ) : (
                <span key={segmentIndex}>{segment.text}</span>
              )
            )}
          </p>
        ) : (
          <p className="text-[13px] text-muted-foreground">
            Er is geen antwoordtekst van {platform.label} opgeslagen voor deze prompt.
          </p>
        )}
      </div>

      <div className="flex shrink-0 flex-col gap-3 lg:w-[380px]">
        <dl className="flex flex-col gap-3">
          <DetailRow label="Positie">
            <Position platform={platform} />
          </DetailRow>
          <DetailRow label="Sentiment">
            {platform.analyzed ? (
              <SentimentBadge sentiment={platform.sentiment} />
            ) : (
              <span className="font-normal text-muted-foreground">nog niet gelezen door Claude</span>
            )}
          </DetailRow>
          <DetailRow label="Eigenschappen">
            {traits.length > 0 ? (
              traits.join(" · ")
            ) : (
              <span className="font-normal text-muted-foreground">—</span>
            )}
          </DetailRow>
          <DetailRow label="Geciteerde bronnen">
            {shownSources.length === 0 ? (
              <span className="font-normal text-muted-foreground">Geen bronnen</span>
            ) : (
              <ul className="flex flex-col gap-0.5">
                {shownSources.map((link) => (
                  <li key={link.url} className="min-w-0">
                    <a
                      href={link.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={link.title ?? link.url}
                      className="block truncate underline-offset-2 hover:underline"
                    >
                      {shortUrl(link.url)}
                    </a>
                  </li>
                ))}
                {sources.length > shownSources.length && (
                  <li className="font-normal text-muted-foreground">
                    en nog {sources.length - shownSources.length}
                  </li>
                )}
              </ul>
            )}
          </DetailRow>
          <DetailRow label="Eerdere metingen">
            <EarlierMeasurements platform={platform} />
          </DetailRow>
        </dl>
        {detail.platforms.length > 1 && (
          <div className="flex flex-wrap gap-3">
            <Button
              variant="outline"
              className="font-semibold"
              disabled={!previous}
              onClick={() => onIndex(index - 1)}
              title={previous ? previous.label : undefined}
            >
              <ArrowLeft aria-hidden="true" />
              Vorig platform
            </Button>
            <Button
              variant="outline"
              className="font-semibold"
              disabled={!next}
              onClick={() => onIndex(index + 1)}
              title={next ? next.label : undefined}
            >
              Volgend platform
              <ArrowRight aria-hidden="true" />
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}

/**
 * Kaart "Vermelding in detail" (Figma 74:4186): het antwoord van één platform op de gekozen prompt,
 * met de vermelding gemarkeerd, en rechts positie en sentiment (uit de Claude-analyse), eigenschappen,
 * bronnen en de eerdere metingen van ProRankTracker op dit platform.
 * Haalt de antwoorden zelf op; de ouder geeft een `key` per prompt (en per run) mee.
 */
export function MentionDetail({ customerId, promptId }: { customerId: string; promptId: number }) {
  const [detail, setDetail] = useState<PromptDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [index, setIndex] = useState<number | null>(null)

  useEffect(() => {
    let ignore = false
    fetchPromptDetail(customerId, promptId)
      .then((next) => {
        if (ignore) return
        setDetail(next)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setError(err instanceof Error && err.message ? err.message : "Er ging iets mis.")
      })
    return () => {
      ignore = true
    }
  }, [customerId, promptId, attempt])

  // Standaard het eerste platform dat de klant noemt, anders het eerste.
  const defaultIndex = detail ? Math.max(0, detail.platforms.findIndex((platform) => platform.mentioned)) : 0
  const current = index ?? defaultIndex
  const platform = detail?.platforms[current] ?? null
  const fetchedAt = formatShortDate(detail?.fetched_at)

  const description = detail ? (
    <>
      “{detail.prompt}”
      {platform && <> · {platform.label}</>}
      {fetchedAt && <> · bijgewerkt {fetchedAt}</>}
    </>
  ) : undefined

  return (
    <ResultCard id="ai-vermelding" title="Vermelding in detail" description={description}>
      {error && !detail ? (
        <Notice
          tone="red"
          action={
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setError(null)
                setAttempt((value) => value + 1)
              }}
            >
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          Het antwoord kon niet worden opgehaald: {error}
        </Notice>
      ) : !detail ? (
        <DetailSkeleton />
      ) : !platform ? (
        <p className="text-[13px] text-muted-foreground">Er zijn voor deze prompt geen antwoorden opgeslagen.</p>
      ) : (
        <PlatformAnswer detail={detail} platform={platform} index={current} onIndex={setIndex} />
      )}
    </ResultCard>
  )
}

"use client"

import { useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { ArrowRight, Loader2, Plus, RotateCcw, Search, Sparkles, X } from "lucide-react"

import { formatInt } from "@/components/klanten/analyses/result-parts"
import { errorMessage, formatDollars } from "@/components/klanten/monitoring/monitor-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { fieldClassName } from "@/components/settings/SettingsSection"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { customerHref } from "@/lib/active-customer"
import {
  KEYWORD_MAX_CHARS,
  fetchMonitorKeywords,
  keywordKey,
  monthlyCostUsd,
  saveMonitorSettings,
  type MonitorKeyword,
  type MonitorKeywords,
  type Priority,
  type ResearchOption,
} from "@/lib/competitor-monitor"
import { PRIORITY_LABELS, PRIORITY_PILL } from "@/lib/keyword-research"

const SOURCE_LABELS: Record<MonitorKeyword["source"], string> = {
  research: "Onderzoek",
  manual: "Handmatig",
}

function PriorityPill({ priority }: { priority: Priority | null }) {
  if (!priority) return null
  const pill = PRIORITY_PILL[priority]
  return (
    <Pill tone={pill.tone} className={pill.className}>
      {PRIORITY_LABELS[priority]}
    </Pill>
  )
}

function volumeLabel(volume: number | null | undefined) {
  return volume == null ? null : `${formatInt(volume)} /mnd`
}

/** Kop + inhoud van een deel van het paneel. */
function Part({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  )
}

/**
 * Zijpaneel "Zoekwoorden kiezen" met drie delen: Gevolgd (de lijst die wordt opgeslagen),
 * Handmatig toevoegen (één zoekwoord per regel) en Uit zoekwoordonderzoek (per groep, met vinkje).
 * Opslaan stuurt de volledige lijst; daarna laadt de view het overzicht opnieuw.
 */
export function KeywordPicker({
  open,
  onOpenChange,
  customerId,
  onSaved,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  customerId: string
  onSaved: () => void
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-full gap-0 sm:max-w-xl">
        {/* De inhoud wordt bij elke opening opnieuw opgebouwd (Radix ontkoppelt hem bij sluiten), met een verse lijst. */}
        <PickerBody customerId={customerId} onClose={() => onOpenChange(false)} onSaved={onSaved} />
      </SheetContent>
    </Sheet>
  )
}

function PickerBody({
  customerId,
  onClose,
  onSaved,
}: {
  customerId: string
  onClose: () => void
  onSaved: () => void
}) {
  const [data, setData] = useState<MonitorKeywords | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [draft, setDraft] = useState<MonitorKeyword[]>([])
  const [manualText, setManualText] = useState("")
  const [manualInfo, setManualInfo] = useState<string | null>(null)
  const [query, setQuery] = useState("")
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    fetchMonitorKeywords(customerId)
      .then((next) => {
        if (ignore) return
        setData(next)
        setDraft(next.selected.map(({ keyword, source }) => ({ keyword, source })))
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  const draftKeys = useMemo(() => new Set(draft.map((item) => keywordKey(item.keyword))), [draft])

  // Volume en prioriteit per zoekwoord, uit de opgeslagen lijst en het onderzoek.
  const facts = useMemo(() => {
    const map = new Map<string, { volume: number | null; priority: Priority | null }>()
    for (const option of data?.research ?? []) {
      map.set(keywordKey(option.keyword), { volume: option.volume, priority: option.priority })
    }
    for (const item of data?.selected ?? []) {
      const key = keywordKey(item.keyword)
      if (!map.has(key)) map.set(key, { volume: item.volume, priority: item.priority })
    }
    return map
  }, [data])

  // Onderzoek per groep, in de volgorde van de backend; het zoekveld filtert op het zoekwoord.
  const groups = useMemo(() => {
    const needle = keywordKey(query)
    const byGroup = new Map<string, ResearchOption[]>()
    for (const option of data?.research ?? []) {
      if (needle && !keywordKey(option.keyword).includes(needle)) continue
      const list = byGroup.get(option.group) ?? []
      list.push(option)
      byGroup.set(option.group, list)
    }
    return [...byGroup.entries()]
  }, [data, query])

  function remove(keyword: string) {
    const key = keywordKey(keyword)
    setDraft((current) => current.filter((item) => keywordKey(item.keyword) !== key))
  }

  function toggleResearch(option: ResearchOption) {
    if (draftKeys.has(keywordKey(option.keyword))) {
      remove(option.keyword)
    } else {
      setDraft((current) => [...current, { keyword: option.keyword, source: "research" }])
    }
  }

  function addSuggested() {
    if (!data) return
    const seen = new Set(draftKeys)
    const additions: MonitorKeyword[] = []
    for (const option of data.research) {
      const key = keywordKey(option.keyword)
      if (!option.suggested || seen.has(key)) continue
      seen.add(key)
      additions.push({ keyword: option.keyword, source: "research" })
    }
    setDraft((current) => [...current, ...additions])
    setManualInfo(null)
  }

  function addManual() {
    const seen = new Set(draftKeys)
    const additions: MonitorKeyword[] = []
    let duplicates = 0
    let tooLong = 0
    for (const raw of manualText.split(/\r?\n/)) {
      const keyword = raw.trim().replace(/\s+/g, " ")
      if (!keyword) continue
      if (keyword.length > KEYWORD_MAX_CHARS) {
        tooLong += 1
        continue
      }
      const key = keywordKey(keyword)
      if (seen.has(key)) {
        duplicates += 1
        continue
      }
      seen.add(key)
      additions.push({ keyword, source: "manual" })
    }
    setDraft((current) => [...current, ...additions])
    const parts = [`${formatInt(additions.length)} toegevoegd`]
    if (duplicates > 0) parts.push(`${formatInt(duplicates)} al in de lijst`)
    if (tooLong > 0) parts.push(`${formatInt(tooLong)} te lang (max. ${KEYWORD_MAX_CHARS} tekens)`)
    setManualInfo(parts.join(" · "))
    // Te lange regels blijven staan, zodat je ze kunt inkorten.
    setManualText(
      manualText
        .split(/\r?\n/)
        .filter((raw) => raw.trim().replace(/\s+/g, " ").length > KEYWORD_MAX_CHARS)
        .join("\n")
    )
  }

  async function save() {
    setSaving(true)
    setSaveError(null)
    try {
      await saveMonitorSettings(customerId, { keywords: draft })
      onSaved()
      onClose()
    } catch (err) {
      setSaveError(errorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  const max = data?.max_keywords ?? 0
  const overMax = data !== null && draft.length > max
  const cost = data ? monthlyCostUsd(draft.length, data.frequency, data.cost_per_serp_usd) : 0
  const suggestedCount = data?.research.filter((option) => option.suggested).length ?? 0
  const suggestedMissing = data?.research.some((option) => option.suggested && !draftKeys.has(keywordKey(option.keyword)))

  return (
    <>
      <SheetHeader className="border-b pr-10">
        <SheetTitle>Zoekwoorden kiezen</SheetTitle>
        <SheetDescription>
          Voor deze zoekwoorden wordt de top 10 gecontroleerd. Elk zoekwoord is één zoekopdracht per run.
        </SheetDescription>
      </SheetHeader>

      <div className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-4 py-4">
        {loadError && !data ? (
          <Notice
            tone="red"
            action={
              <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
                <RotateCcw aria-hidden="true" />
                Opnieuw proberen
              </Button>
            }
          >
            De zoekwoorden konden niet worden opgehaald: {loadError}
          </Notice>
        ) : !data ? (
          <div className="space-y-3" aria-busy="true" aria-label="Zoekwoorden laden">
            <Skeleton className="h-4 w-24" />
            {Array.from({ length: 6 }, (_, index) => (
              <Skeleton key={index} className="h-9 w-full opacity-70" />
            ))}
          </div>
        ) : (
          <>
            <Part title={`Gevolgd (${formatInt(draft.length)})`}>
              {draft.length === 0 ? (
                <p className="text-[13px] text-muted-foreground">
                  Nog geen zoekwoorden. Voeg ze hieronder handmatig toe of neem ze over uit het zoekwoordonderzoek.
                </p>
              ) : (
                <ul className="divide-y rounded-lg border">
                  {draft.map((item) => {
                    const fact = facts.get(keywordKey(item.keyword))
                    const volume = volumeLabel(fact?.volume)
                    return (
                      <li key={keywordKey(item.keyword)} className="flex items-center gap-2 py-1 pr-1 pl-3 text-[13px]">
                        <span className="min-w-0 flex-1 break-words">{item.keyword}</span>
                        <Pill tone={item.source === "research" ? "blue" : "muted"}>{SOURCE_LABELS[item.source]}</Pill>
                        {volume && <span className="w-20 shrink-0 text-right text-xs text-muted-foreground tabular-nums">{volume}</span>}
                        <Button
                          size="icon-sm"
                          variant="ghost"
                          onClick={() => remove(item.keyword)}
                          aria-label={`Verwijder “${item.keyword}”`}
                          title="Verwijderen"
                        >
                          <X aria-hidden="true" />
                        </Button>
                      </li>
                    )
                  })}
                </ul>
              )}
            </Part>

            <Part title="Handmatig toevoegen">
              <label className="sr-only" htmlFor="monitoring-handmatig">
                Zoekwoorden, één per regel
              </label>
              <textarea
                id="monitoring-handmatig"
                rows={3}
                value={manualText}
                placeholder={"Eén zoekwoord per regel, bijv.\nseo bureau harderwijk"}
                onChange={(event) => {
                  setManualText(event.target.value)
                  setManualInfo(null)
                }}
                className={`${fieldClassName} min-h-20 resize-y`}
              />
              <div className="flex flex-wrap items-center gap-3">
                <Button size="sm" variant="outline" onClick={addManual} disabled={!manualText.trim()}>
                  <Plus aria-hidden="true" />
                  Toevoegen
                </Button>
                {manualInfo && (
                  <p role="status" className="text-xs text-muted-foreground">
                    {manualInfo}
                  </p>
                )}
              </div>
            </Part>

            <Part
              title="Uit zoekwoordonderzoek"
              aside={
                data.has_research && suggestedCount > 0 ? (
                  <Button size="sm" variant="outline" onClick={addSuggested} disabled={!suggestedMissing}>
                    <Sparkles aria-hidden="true" />
                    Voorstel overnemen (top {formatInt(data.default_count)})
                  </Button>
                ) : undefined
              }
            >
              {!data.has_research ? (
                <div className="space-y-2 rounded-lg border border-dashed px-4 py-3 text-[13px]">
                  <p className="text-muted-foreground">
                    Deze klant heeft nog geen afgerond zoekwoordonderzoek. Met een onderzoek stelt dit paneel de
                    belangrijkste zoekwoorden voor.
                  </p>
                  <Button asChild size="sm" variant="outline">
                    <Link href={customerHref("zoekwoordOnderzoek", customerId)}>
                      Naar Zoekwoordonderzoek
                      <ArrowRight aria-hidden="true" />
                    </Link>
                  </Button>
                </div>
              ) : data.research.length === 0 ? (
                <p className="text-[13px] text-muted-foreground">Het zoekwoordonderzoek heeft geen zoekwoorden.</p>
              ) : (
                <>
                  <div className="relative">
                    <Search
                      className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
                      aria-hidden="true"
                    />
                    <Input
                      type="search"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder="Zoek in het onderzoek"
                      aria-label="Zoek in het zoekwoordonderzoek"
                      className="pl-8"
                    />
                  </div>
                  {groups.length === 0 ? (
                    <p className="text-[13px] text-muted-foreground">Geen zoekwoorden gevonden voor “{query}”.</p>
                  ) : (
                    <div className="flex flex-col gap-4">
                      {groups.map(([group, options]) => (
                        <fieldset key={group} className="flex flex-col gap-0.5">
                          <legend className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                            {group}
                          </legend>
                          {options.map((option) => (
                            <label
                              key={keywordKey(option.keyword)}
                              className="flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-1.5 hover:bg-muted/60"
                            >
                              <input
                                type="checkbox"
                                className="size-4 shrink-0 accent-primary"
                                checked={draftKeys.has(keywordKey(option.keyword))}
                                onChange={() => toggleResearch(option)}
                              />
                              <span className="min-w-0 flex-1 text-[13px] break-words">{option.keyword}</span>
                              {option.suggested && <Pill>Voorstel</Pill>}
                              <PriorityPill priority={option.priority} />
                              <span className="w-20 shrink-0 text-right text-xs text-muted-foreground tabular-nums">
                                {volumeLabel(option.volume) ?? "—"}
                              </span>
                            </label>
                          ))}
                        </fieldset>
                      ))}
                    </div>
                  )}
                </>
              )}
            </Part>
          </>
        )}
      </div>

      <SheetFooter className="gap-3 border-t">
        {data && (
          <p className={overMax ? "text-[13px] font-medium text-red-700 dark:text-red-400" : "text-[13px] text-muted-foreground"}>
            {formatInt(draft.length)} van maximaal {formatInt(max)} zoekwoorden ·{" "}
            {data.frequency === "off"
              ? "geen kosten zolang de frequentie op Uit staat"
              : `±${formatDollars(cost)} per maand`}
          </p>
        )}
        {overMax && (
          <Notice tone="red">
            Dat zijn er {formatInt(draft.length - max)} te veel. Verwijder zoekwoorden om op te slaan.
          </Notice>
        )}
        {saveError && <Notice tone="red">{saveError}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={saving}>
            Annuleren
          </Button>
          <Button onClick={() => void save()} disabled={!data || overMax || saving} className="font-semibold">
            {saving && <Loader2 className="animate-spin" aria-hidden="true" />}
            Opslaan
          </Button>
        </div>
      </SheetFooter>
    </>
  )
}

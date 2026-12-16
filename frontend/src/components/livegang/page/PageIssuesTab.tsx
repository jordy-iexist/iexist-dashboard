"use client"

import { ArrowRight, Check, ChevronRight, Copy, Loader2, Sparkles } from "lucide-react"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { ChangesLink } from "@/components/livegang/ChangesWorkspace"
import { keywordSourceText } from "@/components/livegang/page/PageRegel"
import { copyText, plural, type ContentItemInfo } from "@/components/livegang/scan/content-logic"
import {
  issueSuggestions,
  ItemCard,
  openSuggestionsText,
  splitIssueKeys,
} from "@/components/livegang/scan/content-page-parts"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { Card, CardHeader } from "@/components/livegang/scan/ui"
import type { ContentPageFull } from "@/lib/content-page"
import { formatCount, type ContentSuggestion } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/**
 * Tab Verbeterpunten (S39): de punten van de regelcontrole met de AI-voorstellen (overnemen, afwijzen,
 * kopiëren), rechts de kaart Pagina en een tip over Aanpassingen. `focusItem` (`?punt=`) staat bovenaan en open.
 */
export function PageIssuesTab({
  detail,
  items,
  focusItem,
  analysing,
  starting,
  scanBusy,
  customerId,
  onAnalyse,
  onSuggestionChanged,
}: {
  detail: ContentPageFull
  items: ContentItemInfo[]
  focusItem: string | null
  analysing: boolean
  starting: boolean
  scanBusy: boolean
  customerId: string
  onAnalyse: () => void
  onSuggestionChanged: (next: ContentSuggestion) => void
}) {
  const info = new Map(items.map((i) => [i.key, i]))
  const { todo, fine, suggestionsOf } = splitIssueKeys(detail, items, focusItem)
  const suggestions = issueSuggestions(detail)
  const openCount = suggestions.filter((s) => s.status === "open").length
  const takenCount = suggestions.filter((s) => s.status === "overgenomen").length
  const itemApprovals = detail.item_approvals ?? {}
  // Punten waar de klant akkoord op gaf (via een voorstel of als actiepunt).
  const approvedCount = todo.filter(
    (key) => !!itemApprovals[key] || suggestionsOf(key).some((s) => s.client_approval)
  ).length
  const analysed = detail.analysis_status === "done"

  // Open punten: het punt uit het adres, anders het eerste.
  const [openKeys, setOpenKeys] = useState<Set<string>>(() => {
    const first = focusItem && todo.includes(focusItem) ? focusItem : todo[0]
    return new Set(first ? [first] : [])
  })
  const [showFine, setShowFine] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Vanuit de checklist: het punt in beeld brengen.
  useEffect(() => {
    if (!focusItem) return
    document.getElementById(`punt-${focusItem}`)?.scrollIntoView({ block: "start", behavior: "smooth" })
  }, [focusItem])

  async function copyAll() {
    if (await copyText(openSuggestionsText(suggestions, items))) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  const blocked = !detail.is_latest || (scanBusy && !analysing)

  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
      <div className="min-w-0 space-y-3">
        {!analysed && (
          <Card className="space-y-3">
            <div className="space-y-1">
              <h3 className="text-[15px] font-semibold">
                {analysing ? "AI-analyse loopt…" : detail.analysis_status === "failed" ? "AI-analyse mislukt" : "Nog niet door AI geanalyseerd"}
              </h3>
              <p className="text-[13px] text-muted-foreground">
                {analysing
                  ? "De AI-agents doen voorstellen voor meta, tekst, vertrouwen en links. Dit duurt ongeveer 1 minuut; de voorstellen verschijnen hier vanzelf."
                  : `De regelcontrole vond ${plural(todo.length, "verbeterpunt", "verbeterpunten")}. Laat de AI-agents voorstellen doen voor meta, tekst, vertrouwen en links (ongeveer 1 minuut).`}
              </p>
            </div>
            {!analysing && (
              <Button
                onClick={onAnalyse}
                disabled={starting || blocked}
                title={!detail.is_latest ? "Deze pagina hoort bij een oudere scan." : blocked ? "Er loopt al een scan of analyse." : undefined}
              >
                {starting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
                {detail.analysis_status === "failed" ? "Opnieuw proberen" : "Analyseer met AI"}
              </Button>
            )}
          </Card>
        )}

        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 pt-1">
          <h2 className="text-[15px] font-semibold">Verbeterpunten ({todo.length})</h2>
          {analysed && (
            <span className="text-[13px] text-muted-foreground">
              {[
                plural(openCount, "voorstel open", "voorstellen open"),
                takenCount > 0 ? `${takenCount} overgenomen` : null,
                approvedCount > 0 ? `${approvedCount} akkoord klant` : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          )}
        </div>

        {todo.length === 0 ? (
          <Card>
            <p className="text-[13px] text-muted-foreground">Geen verbeterpunten of voorstellen voor deze pagina.</p>
          </Card>
        ) : (
          <div className="space-y-3">
            {todo.map((key) => (
              <ItemCard
                key={key}
                itemKey={key}
                info={info.get(key)}
                check={detail.checks[key]}
                suggestions={suggestionsOf(key)}
                analysed={analysed}
                open={openKeys.has(key)}
                onOpenChange={(open) =>
                  setOpenKeys((current) => {
                    const next = new Set(current)
                    if (open) next.add(key)
                    else next.delete(key)
                    return next
                  })
                }
                onSuggestionChanged={onSuggestionChanged}
                approval={itemApprovals[key] ?? null}
                pageUrl={detail.url}
                customerId={customerId}
              />
            ))}
          </div>
        )}

        {fine.length > 0 && (
          <Collapsible open={showFine} onOpenChange={setShowFine} className="space-y-2 pt-1">
            <CollapsibleTrigger className="flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
              <ChevronRight className={cn("size-4 transition-transform", showFine && "rotate-90")} aria-hidden="true" />
              {plural(fine.length, "punt", "punten")} zonder verbeterpunt
            </CollapsibleTrigger>
            <CollapsibleContent>
              <ul className="divide-y rounded-xl border bg-card text-[13px]">
                {fine.map((key) => (
                  <li key={key} className="flex items-start gap-3 px-5 py-2.5">
                    <span className="w-10 shrink-0 text-muted-foreground tabular-nums">{info.get(key)?.code ?? ""}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block">{info.get(key)?.label ?? key}</span>
                      {detail.checks[key].message && (
                        <span className="block text-xs text-muted-foreground">{detail.checks[key].message}</span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </CollapsibleContent>
          </Collapsible>
        )}
      </div>

      <div className="min-w-0 space-y-5">
        <Card flush className="text-[13px] [overflow-wrap:anywhere]">
          <CardHeader
            title="Pagina"
            aside={
              detail.analyzed_at ? (
                <span className="text-[13px] text-muted-foreground">Geanalyseerd {shortDate(detail.analyzed_at)}</span>
              ) : undefined
            }
          />
          <dl className="divide-y">
            <Field label="Meta titel">{detail.title || "—"}</Field>
            <Field label="Meta description">{detail.meta_description || "—"}</Field>
            <Field label="Focuszoekwoord">
              {detail.focus_keyword
                ? [detail.focus_keyword, keywordSourceText(detail.keyword_source)].filter(Boolean).join(" · ")
                : "Nog niet bepaald"}
            </Field>
            {detail.intent && <Field label="Zoekintentie">{detail.intent}</Field>}
            {detail.readability && <Field label="Leesbaarheid">{detail.readability}</Field>}
            <Field label="Inhoud">
              {[
                detail.own_word_count != null && detail.own_word_count !== (detail.word_count ?? 0)
                  ? `${formatCount(detail.own_word_count)} woorden eigen tekst`
                  : `${formatCount(detail.word_count ?? 0)} woorden`,
                detail.headings ? plural(detail.headings.filter((h) => h.level === 2).length, "H2", "H2's") : null,
                plural(detail.images_total, "afbeelding", "afbeeldingen"),
                plural(detail.links_total, "interne link", "interne links"),
              ]
                .filter(Boolean)
                .join(" · ")}
            </Field>
          </dl>
          {openCount > 0 && (
            <div className="border-t px-5 py-4">
              <Button variant="outline" onClick={() => void copyAll()}>
                {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
                {copied ? "Gekopieerd" : "Kopieer alle voorstellen"}
              </Button>
              {error && <p className="mt-2 text-xs text-red-700 dark:text-red-400">{error}</p>}
            </div>
          )}
        </Card>

        <Card className="space-y-2 text-[13px]">
          <p className="text-muted-foreground">
            Overgenomen voorstellen komen in Aanpassingen. Daar keur je ze goed, voer je ze door in WordPress en controleert
            de monitor of ze live staan.
          </p>
          <span className="inline-flex items-center gap-1.5">
            <ChangesLink url={detail.url} customerId={customerId} className="text-[13px] font-medium text-foreground" />
            <ArrowRight className="size-4" aria-hidden="true" />
          </span>
        </Card>
      </div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-0.5 px-5 py-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  )
}

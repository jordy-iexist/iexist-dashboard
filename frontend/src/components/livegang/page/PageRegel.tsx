"use client"

import { ArrowLeft, ExternalLink, KanbanSquare, ListChecks, Loader2, Sparkles } from "lucide-react"
import Link from "next/link"

import { Button } from "@/components/ui/button"
import { dateTime, focusSourceLabel } from "@/components/livegang/page/page-logic"
import { KeywordEditor, textButton } from "@/components/livegang/scan/content-page-parts"
import { ActionMenu } from "@/components/livegang/scan/ui"
import type { ContentPageFull, PagePerformance } from "@/lib/content-page"
import { formatCount, PAGE_TYPE_LABELS, type ContentPageDetail } from "@/lib/launch-checklist"
import { seoGeoSectionHref } from "@/lib/seo-geo-sections"
import { changesHref } from "@/lib/site-changes"
import { STATUS_LABELS, workBoardHref, type WorkStatus } from "@/lib/work-queue"

/** Bron van het focuszoekwoord in de paginaregel ("automatisch (AI)"). */
export function keywordSourceText(source: string | null): string | null {
  if (!source) return null
  if (source === "manual") return "handmatig"
  if (source === "ai") return "automatisch (AI)"
  if (source === "ahrefs") return "automatisch (Ahrefs)"
  return source
}

/** Positie en volume van het focuszoekwoord: positie uit PRT/Monitoring (anders Ahrefs), volume uit Ahrefs. */
export function focusFacts(detail: ContentPageDetail, performance: PagePerformance | null) {
  const keyword = detail.focus_keyword
  const focus = performance?.focus && performance.focus.keyword === keyword ? performance.focus : null
  const ahrefs = detail.ahrefs_keyword && detail.ahrefs_keyword.keyword === keyword ? detail.ahrefs_keyword : null
  return {
    position: focus?.position ?? ahrefs?.position ?? null,
    positionSource: focus?.position != null ? focusSourceLabel(focus.source) : ahrefs?.position != null ? "Ahrefs" : null,
    volume: ahrefs?.volume ?? null,
  }
}

/**
 * Paginaregel onder de fasebalk (in plaats van de scanregel): focuszoekwoord met bron, positie en volume en
 * "Wijzigen"; daaronder type, meta title en de datum van de analyse. Rechts opnieuw analyseren en "Meer".
 */
export function PageRegel({
  detail,
  performance,
  analysing,
  starting,
  scanBusy,
  error,
  customerId,
  onKeywordSaved,
  onAnalyse,
}: {
  detail: ContentPageFull
  performance: PagePerformance | null
  /** De AI-analyse van deze pagina loopt. */
  analysing: boolean
  starting: boolean
  /** Er loopt een scan of analyse in fase 3 (andere pagina's). */
  scanBusy: boolean
  error: string | null
  customerId: string
  onKeywordSaved: (next: ContentPageDetail) => void
  onAnalyse: () => void
}) {
  const facts = focusFacts(detail, performance)
  const typeLabel = PAGE_TYPE_LABELS[detail.page_type ?? "overig"] ?? detail.page_type
  const analysed =
    analysing
      ? "analyse loopt"
      : detail.analysis_status === "done" && detail.analyzed_at
        ? `geanalyseerd op ${dateTime(detail.analyzed_at)}`
        : detail.analysis_status === "failed"
          ? "analyse mislukt"
          : "nog niet geanalyseerd"
  const blocked = !detail.is_latest
    ? "Deze pagina hoort bij een oudere scan; analyseer de nieuwste versie."
    : scanBusy && !analysing
      ? "Er loopt al een scan of analyse in fase 3."
      : undefined
  const contentHref = seoGeoSectionHref(customerId, "content")

  return (
    <section className="min-w-0 rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
        <div className="min-w-0 flex-1 basis-80 space-y-1 text-[13px]">
          <KeywordEditor
            scanId={detail.scan_id}
            detail={detail}
            onSaved={onKeywordSaved}
            view={(startEdit, changed) => (
              <>
                <p className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                  <span className="text-muted-foreground">Focuszoekwoord</span>
                  {detail.focus_keyword ? (
                    <>
                      <span className="text-[15px] font-semibold">{detail.focus_keyword}</span>
                      <span className="text-muted-foreground">
                        {[
                          keywordSourceText(detail.keyword_source),
                          facts.position != null ? `positie ${facts.position}` : null,
                          facts.volume != null ? `${formatCount(facts.volume)} zoekopdrachten per maand` : null,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </>
                  ) : (
                    <span className="text-muted-foreground">nog niet bepaald; de AI leidt het af bij de analyse</span>
                  )}
                  <button type="button" className={textButton} onClick={startEdit}>
                    {detail.focus_keyword ? "Wijzigen" : "Instellen"}
                  </button>
                </p>
                {changed && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">
                    Zoekwoord gewijzigd: analyseer deze pagina opnieuw om de voorstellen hierop te baseren.
                  </p>
                )}
              </>
            )}
          />
          <p className="truncate text-muted-foreground" title={detail.title ?? undefined}>
            {[typeLabel, detail.title || "geen meta title", analysed].filter(Boolean).join(" · ")}
          </p>
          {detail.analysis_error && !analysing && (
            <p className="text-red-700 dark:text-red-400">AI-analyse mislukt: {detail.analysis_error}</p>
          )}
          {error && (
            <p role="alert" className="text-red-700 dark:text-red-400">
              {error}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" disabled={analysing || starting || !!blocked} title={blocked} onClick={onAnalyse}>
            {analysing || starting ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : detail.analysis_status === "done" ? null : (
              <Sparkles aria-hidden="true" />
            )}
            {analysing ? "Analyse loopt…" : detail.analysis_status === "done" ? "Opnieuw analyseren" : "Analyseer met AI"}
          </Button>
          {detail.work_item_id && (
            <Button variant="outline" asChild>
              <Link
                href={workBoardHref({ customerId, cardId: detail.work_item_id })}
                title="Open de kaart van deze pagina in de werkvoorraad"
              >
                <KanbanSquare aria-hidden="true" />
                Werkvoorraad
                {detail.work_item_status && detail.work_item_status in STATUS_LABELS && (
                  <span className="text-muted-foreground">
                    · {STATUS_LABELS[detail.work_item_status as WorkStatus]}
                  </span>
                )}
              </Link>
            </Button>
          )}
          <ActionMenu
            label="Meer"
            items={[
              { label: "Bekijk in Aanpassingen", icon: <ListChecks aria-hidden="true" />, href: changesHref(customerId, detail.url) },
              { label: "Open pagina", icon: <ExternalLink aria-hidden="true" />, href: detail.url, newTab: true },
              { separator: true },
              { label: "Terug naar Pagina's", icon: <ArrowLeft aria-hidden="true" />, href: `${contentHref}?tab=pages` },
            ]}
          />
        </div>
      </div>
    </section>
  )
}

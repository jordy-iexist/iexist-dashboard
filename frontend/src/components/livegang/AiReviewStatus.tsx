"use client"

import { Loader2, Sparkles } from "lucide-react"

import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { formatCount, type AiReview } from "@/lib/launch-checklist"

/** De AI-beoordeling loopt nog (of wacht op een plek in de wachtrij): het scherm blijft verversen. */
export function isAiReviewActive(review: AiReview | null | undefined): boolean {
  return review?.status === "pending" || review?.status === "running"
}

function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

/**
 * Regel over de laatste AI-beoordeling van een nulmeting: voortgang of uitkomst. Starten gaat vanuit de
 * Inventaris (pagina's aanvinken), daarom hier geen knop.
 */
export function AiReviewStatus({ review }: { review: AiReview }) {
  if (isAiReviewActive(review)) return <AiReviewProgress review={review} />
  if (review.status === "completed") {
    return (
      <span className="flex items-center gap-2 text-muted-foreground">
        <Sparkles className="size-4 shrink-0" aria-hidden="true" />
        <span>
          AI-beoordeling klaar: {pagesLabel(review.total)}
          {review.failed_pages > 0 && ` · ${formatCount(review.failed_pages)} mislukt`}
        </span>
      </span>
    )
  }
  // failed
  return (
    <Notice tone="amber">
      {/* Punt van de foutzin weg: we zetten er zelf een achter. */}
      AI-beoordeling mislukt: {review.error?.trim().replace(/\.+$/, "") || "onbekende fout"}.{" "}
      {review.total > 0 &&
        `${formatCount(Math.max(0, review.done - review.failed_pages))} van ${pagesLabel(review.total)} wel beoordeeld.`}
    </Notice>
  )
}

function AiReviewProgress({ review }: { review: AiReview }) {
  // Zolang het aantal pagina's nog niet bekend is (wachtrij), zonder waarde: een onbepaalde balk.
  const known = review.total > 0
  const done = Math.min(review.done, review.total)
  const pct = known ? Math.round((done / review.total) * 100) : 0
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2 font-medium">
        <Loader2 className="size-4 animate-spin text-primary" aria-hidden="true" />
        AI-beoordeling:
        <span className="font-normal text-muted-foreground">
          {known ? `${formatCount(done)} van ${pagesLabel(review.total)}` : "wacht op start…"}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label="Voortgang AI-beoordeling"
        aria-valuemin={0}
        aria-valuemax={known ? review.total : undefined}
        aria-valuenow={known ? done : undefined}
        className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${known ? pct : 15}%` }} />
      </div>
      <p className="text-xs text-muted-foreground">
        Claude beoordeelt de tekst van de gekozen pagina&apos;s. De actiepunten daarvan komen erbij zodra de
        beoordeling klaar is.
      </p>
    </div>
  )
}

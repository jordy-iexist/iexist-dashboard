"use client"

import {
  CheckLine,
  ICON_FAILED,
  ICON_IDLE,
  ICON_OK,
  ICON_RUNNING,
  InlineAction,
  InlineProgress,
} from "@/components/livegang/BrowserCheckStatus"
import { formatCount, type AiReview } from "@/lib/launch-checklist"

/** De AI-beoordeling loopt nog (of wacht op een plek in de wachtrij): het scherm blijft verversen. */
export function isAiReviewActive(review: AiReview | null | undefined): boolean {
  return review?.status === "pending" || review?.status === "running"
}

function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

/**
 * Compacte regel over de laatste AI-beoordeling van een nulmeting (in de scanregel onder "Aanvullende
 * controles"). Starten gaat vanuit de tab Pagina's (pagina's aanvinken); "Pagina's kiezen" springt daarheen.
 * `review` null = nooit gestart. `available` false = er is op de server geen Claude-sleutel ingesteld.
 */
export function AiReviewStatus({
  review,
  available = true,
  onChoosePages,
}: {
  review: AiReview | null
  available?: boolean
  onChoosePages: () => void
}) {
  const choose = <InlineAction onClick={onChoosePages}>Pagina&apos;s kiezen</InlineAction>

  if (review === null) {
    return (
      <CheckLine icon={ICON_IDLE}>
        {available ? (
          <>
            <span>AI-beoordeling: nog geen pagina&apos;s beoordeeld</span>
            {choose}
          </>
        ) : (
          <span className="text-muted-foreground">AI-beoordeling: niet beschikbaar (geen Claude-sleutel ingesteld)</span>
        )}
      </CheckLine>
    )
  }

  if (isAiReviewActive(review)) {
    const known = review.total > 0
    return (
      <CheckLine
        icon={ICON_RUNNING}
        title="Claude beoordeelt de tekst van de gekozen pagina's. De actiepunten daarvan komen erbij zodra de beoordeling klaar is."
      >
        <span>
          AI-beoordeling loopt ·{" "}
          {known ? `${formatCount(Math.min(review.done, review.total))} van ${pagesLabel(review.total)}` : "wacht op start…"}
        </span>
        <InlineProgress done={review.done} total={review.total} label="Voortgang AI-beoordeling" />
      </CheckLine>
    )
  }

  if (review.status === "completed") {
    return (
      <CheckLine icon={ICON_OK}>
        <span>
          AI-beoordeling: {pagesLabel(review.total)} beoordeeld
          {review.failed_pages > 0 && ` (${formatCount(review.failed_pages)} mislukt)`}
        </span>
        {available && choose}
      </CheckLine>
    )
  }

  // failed
  return (
    <CheckLine icon={ICON_FAILED} tone="error">
      <span>
        {/* Punt van de foutzin weg: we zetten er zelf een achter. */}
        AI-beoordeling mislukt: {review.error?.trim().replace(/\.+$/, "") || "onbekende fout"}.
        {review.total > 0 &&
          ` ${formatCount(Math.max(0, review.done - review.failed_pages))} van ${pagesLabel(review.total)} wel beoordeeld.`}
      </span>
      {available && choose}
    </CheckLine>
  )
}

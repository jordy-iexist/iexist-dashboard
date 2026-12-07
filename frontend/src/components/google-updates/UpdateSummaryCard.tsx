import { ChevronRight, ExternalLink, Sparkles } from "lucide-react"

import { ResultCard, shortUrl } from "@/components/klanten/analyses/result-parts"
import {
  formatDateTime,
  splitNoteText,
  type UpdateNote,
  type UpdateSummary,
} from "@/lib/google-updates"

const linkClass =
  "rounded-sm break-all text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"

/** Melding als er (nog) geen samenvatting is, per toestand. */
function SummaryMessage({ summary }: { summary: UpdateSummary }) {
  let title: string
  let sentence: string
  switch (summary.state) {
    case "not_configured":
      title = "Niet ingesteld"
      sentence = "De AI-samenvatting is niet ingesteld, dus er is geen samenvatting geschreven."
      break
    case "error":
      title = "Niet beschikbaar"
      sentence = summary.message?.trim() || "De samenvatting kon niet worden geschreven."
      break
    default:
      title = "Nog geen samenvatting"
      sentence = "Die wordt bij de volgende dagelijkse ronde gemaakt."
  }
  return (
    <div className="rounded-lg border border-dashed px-4 py-5 text-sm">
      <p className="font-medium">{title}</p>
      <p className="mt-1 text-[13px] text-muted-foreground">{sentence}</p>
    </div>
  )
}

/** Tekst van Google met klikbare links, zonder HTML in te voegen. */
function NoteText({ text }: { text: string }) {
  return (
    <p className="text-[13px] leading-relaxed break-words whitespace-pre-line" lang="en">
      {splitNoteText(text).map((part, index) =>
        part.type === "link" ? (
          <a key={index} href={part.href} target="_blank" rel="noopener noreferrer" className={linkClass}>
            {part.href}
          </a>
        ) : (
          <span key={index}>{part.text}</span>
        )
      )}
    </p>
  )
}

/** Originele Engelse notities van Google, nieuwste eerst; uitgeklapt als er geen samenvatting is. */
function OriginalNotes({ notes, open }: { notes: UpdateNote[]; open: boolean }) {
  return (
    <details open={open} className="group rounded-lg bg-[#f9fafb] px-4 py-3 dark:bg-muted/50">
      <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded-sm text-[13px] font-semibold outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 shrink-0 transition-transform group-open:rotate-90" aria-hidden="true" />
        Originele melding van Google
        <span className="font-normal text-muted-foreground">(Engels)</span>
      </summary>
      {notes.length === 0 ? (
        <p className="mt-3 text-[13px] text-muted-foreground">Google heeft bij deze update geen notities geplaatst.</p>
      ) : (
        <ol className="mt-3 space-y-3">
          {notes.map((note, index) => {
            const when = formatDateTime(note.when)
            return (
              <li key={`${note.when ?? ""}-${index}`} className="space-y-0.5">
                {when && <p className="text-xs font-medium text-muted-foreground">{when}</p>}
                <NoteText text={note.text} />
              </li>
            )
          })}
        </ol>
      )}
    </details>
  )
}

/** Kaart "Samenvatting (AI)": wat Google zelf over de update zegt, en altijd de originele melding. */
export function UpdateSummaryCard({ summary, notes }: { summary: UpdateSummary; notes: UpdateNote[] }) {
  const about = summary.about?.trim() || null
  const filled = summary.state === "ok" && (about || summary.guidance.length > 0)

  return (
    <ResultCard
      id="google-update-samenvatting"
      title="Samenvatting (AI)"
      description="Door AI samengevat uit de melding van Google en de pagina van Google Search Central. Er staat alleen in wat Google zelf zegt."
    >
      {filled ? (
        <>
          {about && (
            <div className="rounded-lg bg-indigo-50 px-4 py-3 dark:bg-indigo-950/40">
              <h3 className="flex items-center gap-1.5 text-xs font-semibold text-indigo-900 dark:text-indigo-200">
                <Sparkles className="size-3.5" aria-hidden="true" />
                Over deze update
              </h3>
              <p className="mt-1.5 text-[13px] leading-relaxed text-indigo-950 dark:text-indigo-100">{about}</p>
            </div>
          )}
          {summary.guidance.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-[13px] font-semibold">Algemeen advies van Google</h3>
              <ul className="space-y-2.5 text-[13px] leading-relaxed">
                {summary.guidance.map((point, index) => (
                  <li key={index} className="flex gap-2">
                    <span aria-hidden="true" className="shrink-0 font-semibold text-muted-foreground">
                      →
                    </span>
                    <span className="min-w-0">{point}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {summary.sources.length > 0 && (
            <div className="space-y-1">
              <h3 className="text-xs font-semibold text-muted-foreground">Bronnen</h3>
              <ul className="space-y-1 text-[13px]">
                {summary.sources.map((source) => (
                  <li key={source}>
                    <a
                      href={source}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={`${linkClass} inline-flex items-center gap-1`}
                    >
                      {shortUrl(source)}
                      <ExternalLink className="size-3.5 shrink-0" aria-hidden="true" />
                      <span className="sr-only">(opent in een nieuw tabblad)</span>
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      ) : (
        <SummaryMessage summary={summary} />
      )}

      <OriginalNotes notes={notes} open={!filled} />
    </ResultCard>
  )
}

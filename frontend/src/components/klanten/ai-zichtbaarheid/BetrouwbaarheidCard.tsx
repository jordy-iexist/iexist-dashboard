import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { formatPoints, type AiVisibilityReliability } from "@/lib/ai-visibility"

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <dt className="w-[92px] shrink-0 text-[13px] text-muted-foreground">{label}</dt>
      <dd className="min-w-0 flex-1 text-[13px] font-semibold break-words">{children}</dd>
    </div>
  )
}

/** "20 prompts × 6 platforms × dagelijks = 840 antwoorden per week". */
function sampleText({ prompts, platforms, cells, per_week }: AiVisibilityReliability["sample"]) {
  const promptText = `${formatInt(prompts)} ${prompts === 1 ? "prompt" : "prompts"}`
  const platformText = `${formatInt(platforms)} ${platforms === 1 ? "platform" : "platforms"}`
  const total = `${formatInt(per_week)} antwoorden per week`
  // Niet elke prompt op elk platform gevolgd: dan klopt prompts × platforms niet.
  if (cells !== prompts * platforms) {
    return `${promptText} op ${platformText} (${formatInt(cells)} combinaties) × dagelijks = ${total}`
  }
  return `${promptText} × ${platformText} × dagelijks = ${total}`
}

/**
 * Kaart "Betrouwbaarheid meting" (Figma 74:3953): steekproef, meetmarge en instellingen, met
 * een leeszin of een verandering echt is. Bij minder dan 14 dagen gegevens alleen de melding.
 */
export function BetrouwbaarheidCard({
  reliability,
  message,
}: {
  reliability: AiVisibilityReliability | null
  message: string | null
}) {
  return (
    <ResultCard id="ai-betrouwbaarheid" title="Betrouwbaarheid meting" description="Zie je een echte verandering of toeval?">
      {!reliability ? (
        <p className="rounded-lg bg-muted/60 px-4 py-3 text-[13px] text-muted-foreground">
          {message ?? "De meetmarge is voor deze meting nog niet berekend. Klik op Vernieuwen om hem te berekenen."}
        </p>
      ) : (
        <>
          <dl className="flex flex-col gap-3">
            <Row label="Steekproef">{sampleText(reliability.sample)}</Row>
            <Row label="Meetmarge">± {formatPoints(reliability.margin)} punt genoemd (weekgemiddelde)</Row>
            <Row label="Instellingen">{reliability.settings ?? "–"}</Row>
          </dl>
          <div className="rounded-lg bg-muted/60 px-4 py-3">
            <p className="text-xs font-semibold">Hoe lees je dit?</p>
            <p className="mt-1 text-[13px] text-muted-foreground">{reliability.reading}</p>
          </div>
        </>
      )}
    </ResultCard>
  )
}

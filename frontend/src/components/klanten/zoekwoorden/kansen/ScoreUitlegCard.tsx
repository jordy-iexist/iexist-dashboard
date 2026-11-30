import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { WEIGHT_LABELS, type ScoreWeights } from "@/lib/keyword-opportunities"

/** Kaart "Hoe de score werkt": de drie delen met de gewichten van de klant. */
export function ScoreUitlegCard({
  weights,
  customerName,
  customerDr,
}: {
  weights: ScoreWeights
  customerName: string
  customerDr: number | null
}) {
  const rows: { key: keyof ScoreWeights; text: React.ReactNode }[] = [
    {
      key: "traffic",
      text: "Ahrefs traffic potential: verkeer van de nummer 1 op álle varianten van het zoekwoord, niet alleen het volume",
    },
    {
      key: "feasibility",
      text: `KD tegenover de DR van ${customerName}${customerDr != null ? ` (${formatInt(customerDr)})` : ""}, huidige positie en of er al een passende pagina is`,
    },
    {
      key: "value",
      text: (
        <>
          CPC en of het zoekwoord bij een dienst uit het klantprofiel hoort
          <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs font-normal text-muted-foreground">
            <Pill>Binnenkort</Pill>
            marge per dienst en conversie uit het CRM
          </span>
        </>
      ),
    },
  ]

  return (
    <ResultCard id="score-uitleg" title="Hoe de score werkt" description="Gewichten zijn per klant aan te passen.">
      <dl className="grid gap-x-6 gap-y-4 text-[13px] sm:grid-cols-[180px_minmax(0,1fr)]">
        {rows.map((row) => (
          <div key={row.key} className="contents">
            <dt className="text-muted-foreground">
              {WEIGHT_LABELS[row.key]} · {formatInt(weights[row.key])}%
            </dt>
            <dd className="font-semibold">{row.text}</dd>
          </div>
        ))}
      </dl>
    </ResultCard>
  )
}

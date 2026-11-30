import { Sparkles } from "lucide-react"

import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { INTENT_LABELS, type KeywordDetailData } from "@/lib/keyword-detail"

const dash = <span className="text-muted-foreground/60">—</span>

/** Ja/Nee; null = onbekend ("—"). */
function yesNo(value: boolean | null | undefined, yes: string = "Ja") {
  if (value == null) return dash
  return value ? yes : "Nee"
}

/** Rij met een label links en de waarde rechts, zoals in de schets. */
export function InfoRow({ label, children, title }: { label: string; children: React.ReactNode; title?: string }) {
  return (
    <div className="grid grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)] gap-x-4 sm:grid-cols-[minmax(0,10rem)_minmax(0,1fr)]">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 font-semibold break-words" title={title}>
        {children}
      </dd>
    </div>
  )
}

/** Kaart "Intentie & zoekresultaat": intentie, SERP-onderdelen en de GEO-kans van Claude. */
export function IntentCard({ data, customerName }: { data: KeywordDetailData; customerName: string }) {
  const { intent, serp, ai } = data
  const intentText = intent.primary ? INTENT_LABELS[intent.primary] ?? intent.primary : null
  const paa = serp.paa_questions.length

  let aiOverview: React.ReactNode = yesNo(serp.ai_overview)
  if (serp.ai_overview) {
    const parts = ["Ja"]
    if (serp.ai_overview_cites_top5 != null) parts.push(`citeert ${formatInt(serp.ai_overview_cites_top5)} van de top 5`)
    aiOverview = parts.join(" – ")
    if (serp.own_cited) aiOverview = `${aiOverview} · ${customerName} wordt geciteerd`
  }

  return (
    <ResultCard id="intentie-zoekresultaat" title="Intentie & zoekresultaat">
      <dl className="space-y-3 text-[13px]">
        <InfoRow label="Zoekintentie" title={intent.all.length > 1 ? `Ahrefs: ${intent.all.join(", ")}` : undefined}>
          {intentText ? (
            <>
              {intentText}
              {intent.nuance && ` – ${intent.nuance}`}
            </>
          ) : (
            dash
          )}
        </InfoRow>
        <InfoRow
          label="AI Overview"
          title={
            serp.ai_overview_sources.length > 0
              ? `Bronnen: ${serp.ai_overview_sources.map((source) => source.domain).join(", ")}`
              : undefined
          }
        >
          {aiOverview}
        </InfoRow>
        <InfoRow label="Mensen vragen ook" title={paa > 0 ? serp.paa_questions.join("\n") : undefined}>
          {paa > 0 ? `Ja – ${formatInt(paa)} ${paa === 1 ? "vraag" : "vragen"}` : serp.date ? "Nee" : dash}
        </InfoRow>
        <InfoRow label="Advertenties">
          {serp.ads_top == null ? dash : serp.ads_top === 0 ? "Geen" : `${formatInt(serp.ads_top)} bovenaan`}
        </InfoRow>
        <InfoRow label="Local pack">{yesNo(serp.local_pack)}</InfoRow>
      </dl>

      {ai.geo_opportunity && (
        <div className="rounded-lg bg-indigo-50 px-4 py-3 dark:bg-indigo-950/40">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-indigo-900 dark:text-indigo-200">
            <Sparkles className="size-3.5" aria-hidden="true" />
            GEO-kans
          </p>
          <p className="mt-1.5 text-[13px] leading-relaxed text-indigo-950 dark:text-indigo-100">
            {ai.geo_opportunity}
          </p>
        </div>
      )}
    </ResultCard>
  )
}

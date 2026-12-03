import {
  formatDecimal,
  formatEuro,
  formatGain,
  formatNumber,
  formatPercent,
  labels,
  type PotentialExample,
} from "@/lib/keyword-potential"

const arrow = (
  <span className="mx-1 text-muted-foreground" aria-hidden="true">
    →
  </span>
)

/**
 * De som uitgeschreven voor de bovenste rij, met de CTR's die echt gebruikt zijn:
 * volume × (CTR doel − CTR nu) = bezoek → × bezoek→aanvraag = aanvragen → × aanvraag→klant ×
 * waarde = € per maand (÷ uren = € per uur werk). Bij een webshop: … = bestellingen → ×
 * gemiddelde orderwaarde (zonder de stap aanvraag → klant, die telt als 100%).
 */
export function BerekeningCard({ example }: { example: PotentialExample }) {
  const text = labels(example.business_model)
  const webshop = example.business_model === "webshop"
  const now =
    example.position == null
      ? "geen positie: 0%"
      : `CTR positie ${example.position}: ${formatPercent(example.ctr_now)}`
  return (
    <div className="rounded-lg bg-muted px-4 py-3 text-[13px]">
      <p className="font-semibold">Berekening (voorbeeld “{example.keyword}”)</p>
      <p className="mt-1 leading-relaxed text-foreground/90 tabular-nums">
        {formatNumber(example.volume)} zoekopdrachten × (CTR positie {example.target}:{" "}
        {formatPercent(example.ctr_target)} − {now}) = {formatGain(example.visits)} bezoekers
        {arrow}× {formatPercent(example.visit_to_lead, 2)} = {formatDecimal(example.leads)} {text.leads}
        {arrow}× {!webshop && <>{formatPercent(example.lead_to_client, 2)} × </>}
        {example.client_value_eur == null ? (
          <>
            {text.value.toLowerCase()} <span className="text-muted-foreground">(nog niet ingevuld)</span>
          </>
        ) : (
          <>
            {formatEuro(example.client_value_eur)} = {formatEuro(example.value_eur)} per maand
            {example.per_hour_eur != null && (
              <>
                {" "}
                <span className="text-muted-foreground">
                  · ÷ {formatDecimal(example.hours)} uur = {formatEuro(example.per_hour_eur)} per uur werk
                </span>
              </>
            )}
          </>
        )}
      </p>
    </div>
  )
}

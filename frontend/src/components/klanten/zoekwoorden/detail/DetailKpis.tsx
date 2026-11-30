import { formatEur, formatInt } from "@/components/klanten/analyses/result-parts"
import { KpiCard, type KpiTone } from "@/components/klanten/dashboard/KpiCard"
import { monthName, type KeywordDetailData } from "@/lib/keyword-detail"

/** KD-labels waarbij het zoekwoord haalbaar heet (Ahrefs-schaal tot en met 50). */
const FEASIBLE_KD_LABELS = new Set(["heel makkelijk", "makkelijk", "gemiddeld"])

const KD_TONES: Record<string, KpiTone> = {
  "heel makkelijk": "good",
  makkelijk: "good",
  gemiddeld: "warn",
  moeilijk: "bad",
  "zeer moeilijk": "bad",
}

/** "↑ 12% t.o.v. vorig jaar · piek januari"; delen zonder gegevens vallen weg. */
function volumeHint(data: KeywordDetailData): { text: string | null; tone: KpiTone } {
  const parts: string[] = []
  const yoy = data.metrics.volume_yoy_pct
  let tone: KpiTone = "muted"
  if (yoy != null) {
    const rounded = Math.round(yoy)
    const arrow = rounded > 0 ? "↑" : rounded < 0 ? "↓" : "="
    parts.push(`${arrow} ${formatInt(Math.abs(rounded))}% t.o.v. vorig jaar`)
    tone = rounded > 0 ? "good" : rounded < 0 ? "warn" : "muted"
  }
  const peak = monthName(data.season.peak_months[0])
  if (peak) parts.push(`piek ${peak}`)
  return { text: parts.length ? parts.join(" · ") : null, tone }
}

/** "makkelijk – haalbaar met DR 34"; bij een moeilijk zoekwoord de DR van de klant zonder oordeel. */
function kdHint(data: KeywordDetailData, customerName: string): string | null {
  const label = data.metrics.kd_label
  const dr = data.feasibility.customer_dr
  if (!label) return dr == null ? null : `${customerName} heeft DR ${formatInt(dr)}`
  if (dr == null) return label
  return FEASIBLE_KD_LABELS.has(label)
    ? `${label} – haalbaar met DR ${formatInt(dr)}`
    : `${label} – ${customerName} heeft DR ${formatInt(dr)}`
}

/** De vier tegels: Zoekvolume, Keyword Difficulty, Verkeerspotentieel en CPC. */
export function DetailKpis({ data, customerName }: { data: KeywordDetailData; customerName: string }) {
  const { metrics } = data
  const volume = volumeHint(data)
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard
        label="Zoekvolume"
        value={metrics.volume == null ? "—" : `${formatInt(metrics.volume)} /mnd`}
        hint={volume.text}
        tone={volume.tone}
      />
      <KpiCard
        label="Keyword Difficulty"
        value={formatInt(metrics.kd)}
        hint={kdHint(data, customerName)}
        tone={(metrics.kd_label && KD_TONES[metrics.kd_label]) || "muted"}
      />
      <KpiCard
        label="Verkeerspotentieel"
        value={formatInt(metrics.traffic_potential)}
        hint={metrics.parent_topic ? `parent topic: “${metrics.parent_topic}”` : null}
        tone="accent"
      />
      <KpiCard
        label="CPC"
        value={metrics.cpc_eur == null ? "—" : formatEur(metrics.cpc_eur)}
        hint={metrics.cpc_label}
        tone={metrics.cpc_label === "veel adverteerders" ? "warn" : "muted"}
      />
    </div>
  )
}

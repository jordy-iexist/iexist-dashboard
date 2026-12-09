// Klantpagina van het maandrapport (stijl: Figma "Klant – voortgangsoverzicht", 139:5580).
//
// Bewust zonder "use client": de openbare pagina rendert dit als servercomponent. Alleen de
// interactieve delen (grafieken, tabel, uitklapbare vragen, PDF-knop) zijn clientcomponenten.
// Breedtes gaan via container queries (`@container`): op het interne scherm staat de pagina in een
// smallere kolom dan op de openbare pagina.

import { ArrowRight, Check } from "lucide-react"

import {
  METRIC_ORDER,
  monthLabel,
  monthName,
  periodLabel,
  shiftMonth,
  type AiSection,
  type ClientItem,
  type ClientMonthlyReport as ClientMonthlyReportData,
  type ClientTile,
  type MetricKey,
  type Positions,
} from "@/lib/monthly-report"

import { AiVisibility } from "./AiVisibility"
import { ClicksTrend } from "./ClicksTrend"
import { dayMonth, isHiddenState, longDate, nl, signed, trendOf } from "./format"
import { Card, Dot, Section, StateLine, TrendText } from "./parts"
import { PdfButton } from "./PdfButton"
import { PositionsTable } from "./PositionsTable"

/**
 * Print-CSS (A4), naar `CLIENT_PRINT_CSS` van de klantversie van het zoekwoordonderzoek: de
 * dashboard-chrome verdwijnt, kaarten en tabelrijen breken niet over twee pagina's, kleuren blijven
 * staan en de grafieken schalen mee met de paginabreedte (Recharts tekent op schermbreedte).
 */
export const MONTHLY_CLIENT_PRINT_CSS = `
@media print {
  @page { size: A4; margin: 12mm; }
  html, body { background: #fff !important; }
  .client-report, .client-report * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  [data-slot="sidebar"], [data-slot="sidebar-gap"], [data-slot="sidebar-container"], main > header { display: none !important; }
  [data-slot="sidebar-inset"] { margin: 0 !important; border-radius: 0 !important; box-shadow: none !important; background: #fff !important; }
  main > div { padding: 0 !important; }
  .client-report { background: #fff !important; }
  .client-keep, .client-report tr, .client-row { break-inside: avoid; }
  .client-keep-with-next, .client-report h2, .client-report h3 { break-after: avoid; }
  .client-report .recharts-responsive-container > div, .client-report .recharts-wrapper, .client-report .recharts-surface { width: 100% !important; height: auto !important; }
  .client-report .recharts-tooltip-wrapper { display: none !important; }
}
`

const TILE_COLORS: Record<MetricKey, string> = {
  clicks: "var(--chart-1)",
  top10: "var(--chart-3)",
  leads: "var(--chart-2)",
  ai_mentions: "var(--chart-5)",
}

const TILE_SUBLINES: Record<MetricKey, (tile: ClientTile) => string | null> = {
  clicks: () => "bezoekers via Google",
  top10: (tile) => (tile.total != null ? `van ${nl(tile.total)} gevolgde ${tile.total_label || "zoekwoorden"}` : null),
  leads: () => "aanvragen via de website",
  ai_mentions: (tile) => {
    if (tile.total == null) return "keer genoemd door AI-assistenten"
    return tile.total_label === "vragen"
      ? `van ${nl(tile.total)} vragen aan AI-assistenten`
      : `van ${nl(tile.total)} AI-antwoorden`
  },
}

// --- Kop en tegels --------------------------------------------------------------------------

function TopBar({ month }: { month: string }) {
  return (
    <div className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-[1088px] items-center justify-between gap-4 px-6 py-4">
        <p className="flex items-baseline gap-3">
          <span className="text-lg font-bold tracking-tight text-slate-900">iExist</span>
          <span className="text-[13px] text-slate-500">Maandrapport</span>
        </p>
        <p className="rounded-md bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700">
          Periode: {monthLabel(month)}
        </p>
      </div>
    </div>
  )
}

function TileDelta({ tile, against }: { tile: ClientTile; against: string }) {
  const diff = tile.delta ?? (tile.previous != null ? tile.value - tile.previous : null)
  if (tile.key === "clicks" && tile.delta_pct != null) {
    const pct = Math.round(tile.delta_pct)
    const trend = trendOf(pct) ?? "flat"
    return <TrendText trend={trend}>{pct === 0 ? `gelijk aan ${against}` : `${signed(pct, "%")} t.o.v. ${against}`}</TrendText>
  }
  if (diff == null) return null
  const trend = trendOf(diff) ?? "flat"
  return <TrendText trend={trend}>{diff === 0 ? `gelijk aan ${against}` : `${signed(diff)} t.o.v. ${against}`}</TrendText>
}

function Tiles({ tiles, month }: { tiles: ClientTile[]; month: string }) {
  const ordered = METRIC_ORDER.map((key) => tiles.find((tile) => tile.key === key)).filter(
    (tile): tile is ClientTile => tile != null
  )
  if (ordered.length === 0) return null
  const against = monthName(shiftMonth(month, -1))
  return (
    <div className="client-keep mt-8 grid grid-cols-2 gap-4 @3xl:grid-cols-4">
      {ordered.map((tile) => {
        const sub = TILE_SUBLINES[tile.key](tile)
        return (
          <Card key={tile.key} className="flex min-w-0 flex-col px-4 py-4">
            <p className="flex items-center gap-2 text-[13px] text-slate-600">
              <Dot color={TILE_COLORS[tile.key]} />
              <span className="min-w-0 truncate" title={tile.label}>
                {tile.label}
              </span>
            </p>
            <p className="mt-2 text-[28px] leading-tight font-bold tracking-tight text-slate-900 tabular-nums">
              {nl(tile.value)}
            </p>
            {sub && <p className="mt-0.5 text-xs text-slate-500">{sub}</p>}
            <p className="mt-2 text-xs">
              <TileDelta tile={tile} against={against} />
            </p>
          </Card>
        )
      })}
    </div>
  )
}

// --- Posities -------------------------------------------------------------------------------

function Counter({ label, value, tone }: { label: string; value: string; tone?: "up" | "down" }) {
  return (
    <Card className="px-4 py-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p
        className={
          tone === "up"
            ? "mt-0.5 text-xl font-bold text-green-700 tabular-nums"
            : tone === "down"
              ? "mt-0.5 text-xl font-bold text-red-700 tabular-nums"
              : "mt-0.5 text-xl font-bold text-slate-900 tabular-nums"
        }
      >
        {value}
      </p>
    </Card>
  )
}

function positionsSource(positions: Positions) {
  const measured = dayMonth(positions.captured_at)
  if (positions.source === "monitor") {
    const compared = dayMonth(positions.compared_to)
    return [
      "Posities: Monitoring, onze eigen controle van de top 10 in Google",
      measured ? `, gemeten op ${measured}` : "",
      compared ? ` en vergeleken met ${compared}` : "",
      ". Lager dan plek 10 meten we niet; daar staat “niet in de top 10”.",
    ].join("")
  }
  if (positions.source === "prt") {
    return `Posities: ProRankTracker${measured ? `, gemeten op ${measured}` : ""} en vergeleken met een maand eerder.`
  }
  return null
}

function PositionsSection({
  positions,
  domain,
  periodText,
}: {
  positions: Positions
  domain: string
  periodText: string
}) {
  const description = `Waar ${domain || "de website"} in Google staat op de zoekwoorden die we volgen, en hoeveel bezoekers die opleveren.`
  if (positions.state !== "ok") {
    return (
      <Section id="client-positions" title="Posities & klikken" description={description}>
        <StateLine>{positions.message?.trim() || "De posities zijn voor deze maand nog niet beschikbaar."}</StateLine>
      </Section>
    )
  }

  const counts = positions.counts
  const maxPosition = positions.max_position ?? (positions.source === "monitor" ? 10 : 100)
  const source = positionsSource(positions)
  const clicksNote =
    positions.clicks_state === "ok"
      ? `Klikken: Google Search Console, ${periodText}.`
      : positions.clicks_state && !isHiddenState(positions.clicks_state)
        ? "Klikken per zoekwoord zijn deze maand niet beschikbaar."
        : null

  return (
    <Section id="client-positions" title="Posities & klikken" description={description}>
      {counts && (
        <div className="client-keep mb-4 grid grid-cols-2 gap-3 @2xl:grid-cols-4">
          <Counter label="In de top 3" value={nl(counts.top3)} />
          <Counter
            label={positions.total > 0 ? `In de top 10 (van ${nl(positions.total)})` : "In de top 10"}
            value={nl(counts.top10)}
          />
          <Counter label="Gestegen" value={nl(counts.improved)} tone="up" />
          <Counter label="Gedaald" value={nl(counts.declined)} tone="down" />
        </div>
      )}
      {positions.keywords.length > 0 && (
        <PositionsTable keywords={positions.keywords} source={positions.source} maxPosition={maxPosition} />
      )}
      {(source || clicksNote) && (
        <p className="mt-3 text-xs leading-relaxed text-slate-400">
          {source} {clicksNote}
        </p>
      )}
    </Section>
  )
}

// --- AI -------------------------------------------------------------------------------------

function AiSectionBlock({ ai, domain, month }: { ai: AiSection; domain: string; month: string }) {
  const description = `Hoe vaak AI-assistenten zoals ChatGPT en Google AI ${domain || "de website"} noemen als we ze vragen stellen over het vakgebied.`
  return (
    <Section id="client-ai" title="AI-zichtbaarheid" description={description}>
      {ai.state === "ok" ? (
        <AiVisibility ai={ai} domain={domain} month={month} />
      ) : (
        <StateLine>{ai.message?.trim() || "De AI-zichtbaarheid is voor deze maand nog niet gemeten."}</StateLine>
      )}
    </Section>
  )
}

// --- Lijsten --------------------------------------------------------------------------------

function ItemRows({ items, icon }: { items: ClientItem[]; icon: "check" | "arrow" }) {
  return (
    <Card className="overflow-hidden">
      <ul>
        {items.map((item, index) => (
          <li
            key={index}
            className="client-row flex items-start gap-4 border-b border-slate-100 px-5 py-4 last:border-b-0"
          >
            {icon === "check" ? (
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-green-50 text-green-600">
                <Check className="size-4" strokeWidth={2.5} aria-hidden="true" />
              </span>
            ) : (
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
                <ArrowRight className="size-4" strokeWidth={2.5} aria-hidden="true" />
              </span>
            )}
            <p className="min-w-0 pt-1 text-sm leading-relaxed text-slate-800">{item.text}</p>
          </li>
        ))}
      </ul>
    </Card>
  )
}

// --- Pagina ---------------------------------------------------------------------------------

/**
 * De klantpagina, van boven naar beneden: bovenbalk, kop, "In het kort", de tegels, bezoekers per
 * maand, posities & klikken, AI-zichtbaarheid, wat we deden, volgende maand, het donkere slotblok
 * en de bronnen. Een onderdeel zonder gekoppelde bron valt weg; zonder cijfers deze maand staat er
 * één korte regel.
 */
export function ClientMonthlyReport({ report }: { report: ClientMonthlyReportData }) {
  const { month, domain } = report
  const site = domain || report.customer_name
  const generated = longDate(report.generated_at)
  const preparedName = report.prepared_by?.trim() || null
  // `prepared_by` is het deel van het e-mailadres vóór de @ ("sanne"): met een hoofdletter tonen.
  const preparedBy = preparedName ? preparedName.charAt(0).toLocaleUpperCase("nl-NL") + preparedName.slice(1) : null
  const period = report.period
  const partialEnd = period && !period.complete ? dayMonth(period.end) : null
  const periodText = periodLabel(period, month)
  const summary = report.summary.filter((paragraph) => paragraph.trim() !== "")
  const trend = report.clicks_trend ?? []
  const showTrend = trend.filter((point) => point.clicks != null).length > 0
  const positions = report.positions && !isHiddenState(report.positions.state) ? report.positions : null
  const ai = report.ai && !isHiddenState(report.ai.state) ? report.ai : null
  const nextMonthName = monthName(shiftMonth(month, 1))

  const meta = [
    `Opgesteld door ${preparedBy ?? "iExist"}`,
    generated,
    partialEnd ? `cijfers t/m ${partialEnd}` : null,
  ]
    .filter(Boolean)
    .join(" · ")

  return (
    <article className="client-report @container w-full bg-slate-50 font-sans text-slate-900">
      <TopBar month={month} />

      <div className="mx-auto max-w-[1088px] px-6 pt-10 pb-12 @3xl:pt-12">
        <header className="client-keep">
          <p className="text-[11px] font-semibold tracking-wider text-indigo-600 uppercase">
            SEO &amp; GEO · {monthLabel(month)}
          </p>
          <h1 className="mt-2 text-[28px] leading-tight font-bold tracking-tight break-words @3xl:text-[34px]">
            Zo ging het in {monthName(month)} met {site}
          </h1>
          <p className="mt-2 text-[13px] text-slate-500">{meta}</p>
        </header>

        {summary.length > 0 && (
          <Card className="client-keep mt-6 px-5 py-4">
            <p className="text-xs font-semibold text-indigo-600">In het kort</p>
            <div className="mt-1.5 space-y-2 text-[15px] leading-relaxed text-slate-800">
              {summary.map((paragraph, index) => (
                <p key={index}>{paragraph}</p>
              ))}
            </div>
          </Card>
        )}

        <Tiles tiles={report.tiles} month={month} />

        <div className="mt-12 space-y-12">
          {showTrend && (
            <Section
              id="client-visitors"
              title="Bezoekers uit Google"
              description="Hoeveel mensen via Google op de website kwamen, over de laatste zes maanden."
            >
              <ClicksTrend month={month} points={trend} period={period} />
            </Section>
          )}

          {positions && <PositionsSection positions={positions} domain={site} periodText={periodText} />}

          {ai && <AiSectionBlock ai={ai} domain={site} month={month} />}

          {report.work_done.length > 0 && (
            <Section
              id="client-work-done"
              title="Wat we deden"
              description={`De belangrijkste werkzaamheden van ${monthName(month)}.`}
            >
              <ItemRows items={report.work_done} icon="check" />
            </Section>
          )}

          {report.next_month.length > 0 && (
            <Section
              id="client-next-month"
              title="Volgende maand"
              description={`Waar we in ${nextMonthName} mee verdergaan.`}
            >
              <ItemRows items={report.next_month} icon="arrow" />
            </Section>
          )}
        </div>

        <section aria-labelledby="client-questions" className="client-keep mt-12 rounded-2xl bg-slate-900 px-6 py-6 text-white @3xl:px-8">
          <h2 id="client-questions" className="text-xl font-bold tracking-tight">
            Vragen over dit rapport?
          </h2>
          <p className="mt-2 text-sm leading-relaxed text-slate-300">
            Neem gerust contact op met {preparedBy ?? "ons"}. We lopen de resultaten graag samen door.
          </p>
          <div className="mt-5 flex flex-wrap gap-3 print:hidden">
            <PdfButton />
          </div>
        </section>

        <p className="mt-8 text-xs leading-relaxed text-slate-400">
          {report.sources.length > 0 && <>Bronnen: {report.sources.join(", ")}. </>}
          Cijfers over {periodText}. Bezoekers zijn klikken vanuit de zoekresultaten van Google; de laatste dagen
          kunnen nog iets bijgewerkt worden.
        </p>
      </div>
    </article>
  )
}

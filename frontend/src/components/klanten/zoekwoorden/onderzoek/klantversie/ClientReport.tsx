// Klantversie van het zoekwoordonderzoek (Figma 50 · Zoekwoordonderzoek – klantversie).
//
// Bewust zonder "use client": de openbare pagina rendert dit als servercomponent (alleen-lezen).
// Op het interne scherm komen de teksten in invoervelden (`EditableText`, een clientcomponent).

import { EditableText } from "@/components/klanten/zoekwoorden/onderzoek/klantversie/EditableText"
import { Pill } from "@/components/livegang/shared"
import { PRIORITY_LABELS, PRIORITY_PILL } from "@/lib/keyword-research"
import {
  countryName,
  formatLongDate,
  formatMonthYear,
  formatVolume,
  positionLabel,
  positionTone,
  top10Fraction,
  top10Tone,
  type ClientGroup,
  type ClientReport as ClientReportData,
  type ClientTextsPatch,
  type PositionTone
} from "@/lib/keyword-research-client"
import { cn } from "@/lib/utils"

export { PrintButton } from "@/components/klanten/zoekwoorden/onderzoek/klantversie/PrintButton"

/**
 * Print-CSS (A4): de dashboard-chrome verdwijnt, een groep breekt niet over twee pagina's en
 * de achtergrondkleuren (KPI's, voorstel, volgende stap) blijven staan.
 */
export const CLIENT_PRINT_CSS = `
@media print {
  @page { size: A4; margin: 14mm; }
  html, body { background: #fff !important; }
  .client-report, .client-report * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  [data-slot="sidebar"], [data-slot="sidebar-gap"], [data-slot="sidebar-container"], main > header { display: none !important; }
  [data-slot="sidebar-inset"] { margin: 0 !important; border-radius: 0 !important; box-shadow: none !important; background: #fff !important; }
  main > div { padding: 0 !important; }
  .client-group, .client-keep { break-inside: avoid-page; }
  .client-report tr { break-inside: avoid; }
  .client-report h2 { break-after: avoid; }
}
`

const POSITION_CLASSES: Record<PositionTone, string> = {
  green: "text-green-700",
  orange: "text-orange-600",
  red: "text-red-700"
}

const BADGE_CLASSES: Record<PositionTone, string> = {
  green: "bg-green-50 text-green-700",
  orange: "bg-orange-50 text-orange-700",
  red: "bg-red-50 text-red-700"
}

const th = "px-2 py-2 text-left text-[11px] font-medium text-slate-500"
const td = "border-b border-slate-100 px-2 py-2.5 align-top"

type Props = {
  report: ClientReportData
  /** Teksten als invoervelden; elke wijziging gaat bij het verlaten van het veld naar `onChange`. */
  editable?: boolean
  onChange?: (patch: ClientTextsPatch) => void
}

/** Tekst die op het interne scherm een invoerveld is en anders gewone tekst (leeg = niets). */
function Text({
  value,
  editable,
  onSave,
  className,
  placeholder,
  label,
  singleLine,
  as: Tag = "p"
}: {
  value: string
  editable: boolean
  onSave: (value: string) => void
  className?: string
  placeholder: string
  label: string
  singleLine?: boolean
  as?: "p" | "span"
}) {
  if (editable) {
    return (
      <EditableText
        value={value}
        onSave={onSave}
        className={className}
        placeholder={placeholder}
        label={label}
        singleLine={singleLine}
      />
    )
  }
  if (!value.trim()) return null
  return <Tag className={cn("whitespace-pre-line", className)}>{value}</Tag>
}

function Kpi({ value, label }: { value: React.ReactNode; label: React.ReactNode }) {
  return (
    <div className="client-keep min-w-0 rounded-xl bg-indigo-50 px-4 py-3.5">
      <div className="text-2xl leading-tight font-bold tracking-tight text-indigo-800">{value}</div>
      <div className="mt-1 text-xs leading-snug text-slate-600">{label}</div>
    </div>
  )
}

function OverviewTable({ groups }: { groups: ClientGroup[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[520px] text-[13px]">
        <thead>
          <tr className="bg-slate-50">
            <th scope="col" className={cn(th, "rounded-l-md")}>
              Groep
            </th>
            <th scope="col" className={cn(th, "w-28")}>
              Per maand
            </th>
            <th scope="col" className={cn(th, "w-32")}>
              Nu op pagina 1
            </th>
            <th scope="col" className={cn(th, "w-24 rounded-r-md")}>
              Prioriteit
            </th>
          </tr>
        </thead>
        <tbody>
          {groups.map((group) => {
            const priority = group.priority ? PRIORITY_PILL[group.priority] : null
            return (
              <tr key={group.id}>
                <td className={cn(td, "font-semibold text-slate-900")}>{group.name}</td>
                <td className={cn(td, "text-slate-700 tabular-nums")}>{formatVolume(group.volume)}</td>
                <td className={td}>
                  <Pill className={BADGE_CLASSES[top10Tone(group.top10, group.count)]}>
                    {group.top10.toLocaleString("nl-NL")} van {group.count.toLocaleString("nl-NL")}
                  </Pill>
                </td>
                <td className={td}>
                  {group.priority && priority ? (
                    <Pill tone={priority.tone} className={priority.className}>
                      {PRIORITY_LABELS[group.priority]}
                    </Pill>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function GroupCard({
  group,
  customerName,
  editable,
  onChange
}: {
  group: ClientGroup
  customerName: string
  editable: boolean
  onChange: (patch: ClientTextsPatch) => void
}) {
  const save = (edit: NonNullable<ClientTextsPatch["groups"]>[string]) => onChange({ groups: { [group.id]: edit } })
  const showProposal = editable || group.proposal.trim() !== ""

  return (
    <section
      aria-labelledby={`client-group-${group.id}`}
      className="client-group rounded-2xl border border-slate-200 bg-white px-5 py-5 sm:px-6"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Pill className="bg-indigo-100 text-indigo-700">Groep {group.number}</Pill>
        <h3 id={`client-group-${group.id}`} className="text-lg font-bold tracking-tight text-slate-900">
          {group.name}
        </h3>
      </div>

      <div className="mt-3">
        <Text
          value={group.description}
          editable={editable}
          onSave={(description) => save({ description })}
          className="text-sm leading-relaxed text-slate-600"
          placeholder="Uitleg over deze groep: waar zoeken mensen op en hoe staat de klant ervoor?"
          label={`Uitleg bij ${group.name}`}
        />
      </div>

      {group.keywords.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[460px] text-[13px]">
            <thead>
              <tr className="bg-slate-50">
                <th scope="col" className={cn(th, "rounded-l-md")}>
                  Waar mensen op zoeken
                </th>
                <th scope="col" className={cn(th, "w-28")}>
                  Per maand
                </th>
                <th scope="col" className={cn(th, "w-36 rounded-r-md")}>
                  {customerName} nu
                </th>
              </tr>
            </thead>
            <tbody>
              {group.keywords.map((keyword, index) => (
                <tr key={`${keyword.keyword}-${index}`}>
                  <td className={cn(td, "text-slate-800")}>{keyword.keyword}</td>
                  <td className={cn(td, "text-slate-700 tabular-nums")}>{formatVolume(keyword.volume)}</td>
                  <td className={cn(td, "font-semibold", POSITION_CLASSES[positionTone(keyword.position)])}>
                    {positionLabel(keyword.position)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {group.more_count > 0 && (
            <p className="mt-2 px-2 text-xs text-slate-500">
              + {group.more_count.toLocaleString("nl-NL")} meer {group.more_count === 1 ? "zoekwoord" : "zoekwoorden"}
            </p>
          )}
        </div>
      )}

      {/* Alleen concurrenten uit de top 5 van de scan zijn bekend: zonder treffer het blok weglaten. */}
      <div
        className={cn(
          "mt-5 grid gap-5",
          showProposal && group.competitors.length > 0 && "sm:grid-cols-2 print:grid-cols-2"
        )}
      >
        {group.competitors.length > 0 && (
          <div className="min-w-0">
            <h4 className="text-sm font-semibold text-slate-900">Wie staat er nu bovenaan?</h4>
            <ul className="mt-1.5 space-y-1 text-[13px] text-slate-600">
              {group.competitors.map((competitor) =>
                editable ? (
                  <li key={competitor.domain} className="flex items-start gap-1.5">
                    <span className="shrink-0 py-0.5">{competitor.domain} –</span>
                    <div className="min-w-0 flex-1">
                      <EditableText
                        value={competitor.note}
                        onSave={(note) =>
                          save({
                            competitor_notes: { [competitor.domain]: note }
                          })
                        }
                        className="text-[13px] text-slate-600"
                        placeholder="korte toelichting"
                        label={`Toelichting bij ${competitor.domain}`}
                        singleLine
                      />
                    </div>
                  </li>
                ) : (
                  <li key={competitor.domain}>
                    {competitor.domain}
                    {competitor.note.trim() && ` – ${competitor.note}`}
                  </li>
                )
              )}
            </ul>
          </div>
        )}

        {showProposal && (
          <div className="min-w-0 rounded-xl bg-indigo-50 px-4 py-3.5">
            <h4 className="text-sm font-semibold text-indigo-700">Ons voorstel</h4>
            <div className="mt-1.5">
              <Text
                value={group.proposal}
                editable={editable}
                onSave={(proposal) => save({ proposal })}
                className="text-[13px] leading-relaxed text-slate-700"
                placeholder="Wat stellen we voor in deze groep?"
                label={`Voorstel bij ${group.name}`}
              />
            </div>
          </div>
        )}
      </div>
    </section>
  )
}

/**
 * De klantversie: kop, intro, drie KPI's, het overzicht van de groepen, een kaart per groep,
 * "Volgende stap" en de voetnoot. Geen KD, DR, CPC of units. Akkoord en opmerkingen per groep
 * komen later.
 */
export function ClientReport({ report, editable = false, onChange }: Props) {
  const change = (patch: ClientTextsPatch) => onChange?.(patch)
  const formal = report.form_of_address === "u"
  const month = formatMonthYear(report.prepared_at)
  const measuredAt = formatLongDate(report.positions_measured_at)
  const country = countryName(report.country)
  const groupCount = report.groups.length
  const showChance = editable || report.chance.title.trim() !== "" || report.chance.text.trim() !== ""
  const contact = report.prepared_by?.trim() || "ons"

  const meta = [
    `Voor: ${report.customer_name}`,
    month,
    report.prepared_by ? `opgesteld door ${report.prepared_by}` : null
  ]
    .filter(Boolean)
    .join(" · ")

  return (
    <article className="client-report mx-auto w-full max-w-[880px] font-sans text-slate-900">
      <header>
        <p className="text-xl font-bold tracking-tight">iExist</p>
        <p className="mt-10 text-xs font-semibold tracking-wide text-indigo-600 uppercase">Zoekwoordonderzoek</p>
        <h1 className="mt-2 text-3xl leading-tight font-bold tracking-tight sm:text-[40px]">
          Waar zoeken {formal ? "uw" : "jouw"} klanten op?
        </h1>
        <p className="mt-2 text-sm text-slate-500">{meta}</p>
      </header>

      <div className="mt-8">
        <Text
          value={report.intro}
          editable={editable}
          onSave={(intro) => change({ intro })}
          className="text-[15px] leading-relaxed text-slate-700"
          placeholder="Inleiding: wat hebben we onderzocht en wat vind je hieronder?"
          label="Inleiding"
        />
      </div>

      <div
        className={cn(
          "client-keep mt-8 grid gap-4",
          showChance ? "sm:grid-cols-3 print:grid-cols-3" : "sm:grid-cols-2 print:grid-cols-2"
        )}
      >
        <Kpi
          value={formatVolume(report.kpis.volume)}
          label={`zoekopdrachten per maand in ${groupCount === 1 ? "deze groep" : `deze ${groupCount} groepen`}`}
        />
        <Kpi
          value={top10Fraction(report.kpis.top10, report.kpis.keywords)}
          label={`zoekwoorden waarop ${report.customer_name} nu op pagina 1 staat`}
        />
        {showChance && (
          <Kpi
            value={
              <Text
                as="span"
                value={report.chance.title}
                editable={editable}
                onSave={(title) => change({ chance_title: title })}
                className="text-2xl leading-tight font-bold tracking-tight text-indigo-800"
                placeholder="Grootste kans"
                label="Titel van de grootste kans"
                singleLine
              />
            }
            label={
              <Text
                as="span"
                value={report.chance.text}
                editable={editable}
                onSave={(text) => change({ chance_text: text })}
                className="text-xs leading-snug text-slate-600"
                placeholder="Waarom is dit de grootste kans?"
                label="Toelichting bij de grootste kans"
              />
            }
          />
        )}
      </div>

      {groupCount > 0 && (
        <section aria-labelledby="client-overview" className="client-keep mt-10">
          <h2 id="client-overview" className="mb-3 text-xl font-bold tracking-tight">
            Overzicht van de groepen
          </h2>
          <OverviewTable groups={report.groups} />
        </section>
      )}

      <div className="mt-10 space-y-8">
        {report.groups.map((group) => (
          <GroupCard
            key={group.id}
            group={group}
            customerName={report.customer_name}
            editable={editable}
            onChange={change}
          />
        ))}
      </div>

      <section className="client-keep mt-10 rounded-2xl bg-slate-900 px-6 py-6 text-white">
        <h2 className="text-xl font-bold tracking-tight">Volgende stap</h2>
        <p className="mt-2 text-sm leading-relaxed text-slate-300">
          {formal
            ? `Wilt u iets aanpassen of heeft u vragen? Laat het ${contact} weten.`
            : `Wil je iets aanpassen of heb je vragen? Laat het ${contact} weten.`}
        </p>
      </section>

      <p className="mt-8 text-xs leading-relaxed text-slate-400">
        Zoekvolumes zijn gemiddelden per maand en schattingen op basis van Ahrefs. Posities gemeten
        {measuredAt ? ` op ${measuredAt}` : ""}
        {country ? ` in ${country}` : ""}. &ldquo;Pagina 1&rdquo; = de eerste 10 resultaten in Google.
      </p>
    </article>
  )
}

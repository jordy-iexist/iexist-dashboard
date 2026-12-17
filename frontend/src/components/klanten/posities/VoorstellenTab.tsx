"use client"

import { ArrowRight, Loader2, RotateCcw } from "lucide-react"
import { useState } from "react"

import { EmptyState, SoftPill, StatusCard, plural } from "@/components/klanten/posities/parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Card } from "@/components/livegang/scan/ui"
import { PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { formatMoment, type Suggestion, type SuggestionsResponse } from "@/lib/positions"
import { cn } from "@/lib/utils"

/** Vaste volgorde van de herkomstlabels in de uitlegregel. */
const SOURCE_ORDER = [
  "Search Console",
  "Ahrefs",
  "Concurrentmonitoring",
  "Content gap",
  "Zoekwoordkansen",
  "Zoekwoordonderzoek",
  "Concurrenten",
]

/** Eerst zoveel voorstellen per groep; daarna "Alle n tonen". */
const FIRST_ROWS = 6

/** "a, b en c". */
function joinLabels(labels: string[]) {
  if (labels.length <= 1) return labels.join("")
  return `${labels.slice(0, -1).join(", ")} en ${labels[labels.length - 1]}`
}

function usedSources(data: SuggestionsResponse) {
  const seen = new Set([...data.found, ...data.opportunities].flatMap((s) => s.sources))
  const ordered = SOURCE_ORDER.filter((s) => seen.has(s))
  const rest = [...seen].filter((s) => !SOURCE_ORDER.includes(s)).sort()
  const all = [...ordered, ...rest]
  return all.length ? all : SOURCE_ORDER
}

// Vaste breedte voor de actiekolom: elke rij is een eigen grid, dus met `auto` zou de kop
// (zonder knoppen) andere kolombreedtes krijgen dan de rijen en lijnen de koppen niet uit.
const GRID = "grid grid-cols-[20px_minmax(0,1fr)_120px_200px_64px_96px_160px] items-center gap-x-4 px-5"

function Checkbox({
  checked,
  indeterminate = false,
  onChange,
  label,
}: {
  checked: boolean
  indeterminate?: boolean
  onChange: (checked: boolean) => void
  label: string
}) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      checked={checked}
      ref={(el) => {
        if (el) el.indeterminate = indeterminate
      }}
      onChange={(e) => onChange(e.target.checked)}
      className="size-4 cursor-pointer rounded border-neutral-300 accent-foreground"
    />
  )
}

function SuggestionGroup({
  title,
  description,
  items,
  moreLabel,
  selected,
  busy,
  onToggle,
  onToggleAll,
  onAdd,
  onDismiss,
}: {
  title: string
  description: string
  items: Suggestion[]
  /** "Nog 5 voorstellen met lage prioriteit" / "Nog 8 kansen". */
  moreLabel: (hidden: Suggestion[]) => string
  selected: Set<string>
  busy: boolean
  onToggle: (id: string, checked: boolean) => void
  onToggleAll: (ids: string[], checked: boolean) => void
  onAdd: (items: Suggestion[]) => void
  onDismiss: (ids: string[]) => void
}) {
  const [showAll, setShowAll] = useState(false)
  if (items.length === 0) return null
  const visible = showAll ? items : items.slice(0, FIRST_ROWS)
  const hidden = items.slice(visible.length)
  const ids = items.map((s) => s.id)
  const selectedCount = ids.filter((id) => selected.has(id)).length

  return (
    <Card flush>
      <div className="border-b px-5 py-4">
        <h3 className="text-[15px] font-semibold">
          {title} · {items.length.toLocaleString("nl-NL")}
        </h3>
        <p className="mt-0.5 text-[13px] text-muted-foreground">{description}</p>
      </div>
      <div className="overflow-x-auto">
        <div className="min-w-[920px]">
          <div
            className={cn(
              GRID,
              "border-b bg-[#f9fafb] py-2.5 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase dark:bg-muted/40"
            )}
          >
            <Checkbox
              label={`Alle ${title.toLowerCase()} selecteren`}
              checked={selectedCount === ids.length}
              indeterminate={selectedCount > 0 && selectedCount < ids.length}
              onChange={(checked) => onToggleAll(ids, checked)}
            />
            <span>Zoekwoord · waarom (Claude)</span>
            <span>Dienst</span>
            <span>Herkomst</span>
            <span className="text-right">Volume</span>
            <span className="text-right">Positie nu</span>
            {/* Lege cel (geen sr-only: die valt uit het grid); voorlezers krijgen de knopteksten zelf. */}
            <span aria-hidden="true" />
          </div>
          {visible.map((item) => {
            const isSelected = selected.has(item.id)
            return (
              <div
                key={item.id}
                className={cn(GRID, "border-b py-3 last:border-b-0", isSelected && "bg-[#f9fafb] dark:bg-muted/30")}
              >
                <Checkbox
                  label={`${item.keyword} selecteren`}
                  checked={isSelected}
                  onChange={(checked) => onToggle(item.id, checked)}
                />
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{item.keyword}</p>
                  {item.reason && <p className="line-clamp-2 text-[13px] text-muted-foreground">{item.reason}</p>}
                </div>
                <span className="truncate text-[13px]">{item.service || "—"}</span>
                <span className="flex flex-wrap gap-1">
                  {item.sources.map((source) => (
                    <SoftPill key={source}>{source}</SoftPill>
                  ))}
                </span>
                <span className="text-right text-[13px] text-muted-foreground tabular-nums">
                  {item.volume != null ? item.volume.toLocaleString("nl-NL") : "—"}
                </span>
                <span className="text-right">
                  {item.position != null ? (
                    <>
                      <span className="block text-[15px] font-semibold tabular-nums">{item.position}</span>
                      {item.position_source && (
                        <span className="block text-[11px] text-muted-foreground">{item.position_source}</span>
                      )}
                    </>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </span>
                <span className="flex items-center justify-end gap-3 whitespace-nowrap">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onDismiss([item.id])}
                    className="text-[13px] text-muted-foreground hover:text-foreground disabled:opacity-50"
                  >
                    Niet volgen
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onAdd([item])}
                    className="text-[13px] font-semibold hover:underline disabled:opacity-50"
                  >
                    Toevoegen
                  </button>
                </span>
              </div>
            )
          })}
        </div>
      </div>
      {(hidden.length > 0 || showAll) && items.length > FIRST_ROWS && (
        <div className="flex items-center justify-between gap-3 border-t bg-[#f9fafb] px-5 py-3 text-xs text-muted-foreground dark:bg-muted/40">
          <p>{hidden.length > 0 ? moreLabel(hidden) : `Alle ${items.length.toLocaleString("nl-NL")} getoond`}</p>
          {hidden.length > 0 && (
            <button
              type="button"
              onClick={() => setShowAll(true)}
              className="inline-flex items-center gap-1 text-[13px] font-semibold text-foreground underline-offset-4 hover:underline"
            >
              Alle {items.length.toLocaleString("nl-NL")} tonen
              <ArrowRight className="size-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      )}
    </Card>
  )
}

/**
 * Tab Voorstellen (Figma P4): wat Claude uit de bronnen heeft geordend, in twee groepen (Al gevonden en
 * Kansen). Er wordt niets vanzelf toegevoegd: vink aan en kies "Toevoegen…" (venster P5) of "Niet volgen".
 */
export function VoorstellenTab({
  data,
  loadError,
  refreshing,
  dismissing,
  pollingFailed,
  onRefresh,
  onRetryLoad,
  onAdd,
  onDismiss,
}: {
  data: SuggestionsResponse | null
  loadError: string | null
  refreshing: boolean
  dismissing: boolean
  pollingFailed: boolean
  onRefresh: () => void
  onRetryLoad: () => void
  onAdd: (items: Suggestion[]) => void
  onDismiss: (ids: string[]) => Promise<boolean>
}) {
  const [selected, setSelected] = useState<Set<string>>(new Set())

  if (!data) {
    if (loadError) {
      return (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={onRetryLoad}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De voorstellen konden niet worden opgehaald: {loadError}
        </Notice>
      )
    }
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Voorstellen laden">
        <Skeleton className="h-20 rounded-xl" />
        <Skeleton className="h-96 rounded-xl" />
      </div>
    )
  }

  const running = data.state === "running"
  const all = [...data.found, ...data.opportunities]
  // Alleen ids die nog in de lijst staan tellen mee (na Niet volgen of Vernieuwen).
  const selectedItems = all.filter((s) => selected.has(s.id))
  const selectedFound = data.found.filter((s) => selected.has(s.id)).length
  const selectedOpportunities = selectedItems.length - selectedFound

  function toggle(id: string, checked: boolean) {
    setSelected((previous) => {
      const next = new Set(previous)
      if (checked) next.add(id)
      else next.delete(id)
      return next
    })
  }

  function toggleAll(ids: string[], checked: boolean) {
    setSelected((previous) => {
      const next = new Set(previous)
      for (const id of ids) {
        if (checked) next.add(id)
        else next.delete(id)
      }
      return next
    })
  }

  async function dismiss(ids: string[]) {
    if (await onDismiss(ids)) {
      setSelected((previous) => new Set([...previous].filter((id) => !ids.includes(id))))
    }
  }

  const refreshButton = (variant: "outline" | "default") => (
    <Button variant={variant} onClick={onRefresh} disabled={running || refreshing} className="font-semibold">
      {(running || refreshing) && <Loader2 className="animate-spin" aria-hidden="true" />}
      {running || refreshing ? "Bezig…" : "Vernieuwen"}
    </Button>
  )

  const updated = formatMoment(data.generated_at)
  const sources = joinLabels(usedSources(data))
  const total = data.counts.total
  const title = data.ai
    ? `Claude heeft ${plural(total, "voorstel", "voorstellen")} geordend`
    : `${plural(total, "voorstel", "voorstellen")}, niet geordend door Claude`

  let header: React.ReactNode
  if (running) {
    header = (
      <StatusCard tone="blue" title="Voorstellen verzamelen…" action={refreshButton("outline")}>
        {data.message ||
          `Uit ${sources}; daarna ordent Claude ze. De lijst ververst vanzelf zodra het klaar is.`}
      </StatusCard>
    )
  } else if (data.state === "error") {
    header = (
      <StatusCard tone="red" title="Voorstellen ophalen mislukt" action={refreshButton("default")}>
        {data.message || "Er ging iets mis bij het verzamelen van de voorstellen."}
      </StatusCard>
    )
  } else if (data.state === "never") {
    header = (
      <StatusCard tone="muted" title="Nog geen voorstellen verzameld" action={refreshButton("default")}>
        Verzamel zoekwoorden waarop de site al gevonden wordt (Search Console, Ahrefs, Concurrentmonitoring) en kansen
        uit het zoekwoordwerk; Claude ordent ze per dienst.
      </StatusCard>
    )
  } else if (data.warnings.length > 0) {
    header = (
      <StatusCard
        tone="red"
        title={`${title} · ${data.warnings.map((w) => `${w.source} niet bereikbaar`).join(" · ")}`}
        action={refreshButton("default")}
      >
        {data.warnings.map((w) => w.message).join(" ")}
        {!data.ai && " Lukt Claude niet, dan staan de voorstellen er ongeordend, zonder reden."}
      </StatusCard>
    )
  } else {
    header = (
      <StatusCard tone="green" title={title} action={refreshButton("outline")}>
        {[updated ? `Bijgewerkt ${updated}` : null, `uit ${sources}`, "al gevolgde en uitgesloten zoekwoorden staan er niet in"]
          .filter(Boolean)
          .join(" · ")}
      </StatusCard>
    )
  }

  const busy = dismissing

  return (
    <div className={cn("space-y-6", selectedItems.length > 0 && "pb-20")}>
      {header}
      <PollingFailedNotice failing={pollingFailed} />

      {data.state !== "never" && (
        <p className="text-[13px] text-muted-foreground">
          Er wordt niets vanzelf toegevoegd: vink aan wat je wilt volgen en kies daarna hoe (ProRankTracker na akkoord,
          of DataForSEO / Ahrefs). &quot;Niet volgen&quot; haalt een voorstel weg; het komt niet terug.
        </p>
      )}

      {all.length === 0 && (data.state === "empty" || data.state === "ok") && (
        <Card>
          <EmptyState title="Geen nieuwe voorstellen">
            Alles uit Search Console, Ahrefs, Concurrentmonitoring en het zoekwoordwerk wordt al gevolgd of is
            uitgesloten. Na een nieuwe Content gap of Zoekwoordkansen-run kunnen er nieuwe bijkomen.
          </EmptyState>
        </Card>
      )}

      <div className={cn("space-y-6", running && "opacity-60 transition-opacity")}>
        <SuggestionGroup
          title="Al gevonden"
          description="De site staat hier al op. Volgen laat zien of het stijgt of daalt."
          items={data.found}
          moreLabel={(hidden) =>
            hidden.every((s) => s.priority === "low")
              ? `Nog ${plural(hidden.length, "voorstel", "voorstellen")} met lage prioriteit`
              : `Nog ${plural(hidden.length, "voorstel", "voorstellen")}`
          }
          selected={selected}
          busy={busy}
          onToggle={toggle}
          onToggleAll={toggleAll}
          onAdd={onAdd}
          onDismiss={(ids) => void dismiss(ids)}
        />
        <SuggestionGroup
          title="Kansen"
          description="Nog geen of een lage positie; uit het zoekwoordwerk voor deze klant."
          items={data.opportunities}
          moreLabel={(hidden) => `Nog ${plural(hidden.length, "kans", "kansen")}`}
          selected={selected}
          busy={busy}
          onToggle={toggle}
          onToggleAll={toggleAll}
          onAdd={onAdd}
          onDismiss={(ids) => void dismiss(ids)}
        />
      </div>

      {selectedItems.length > 0 && (
        <div className="sticky bottom-4 z-20 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-[#1d2433] px-5 py-3 text-white shadow-lg">
          <p className="min-w-0 flex-1 text-sm font-medium">
            {selectedItems.length.toLocaleString("nl-NL")} geselecteerd
            <span className="mx-2 opacity-60" aria-hidden="true">
              ·
            </span>
            {[
              selectedFound > 0 ? `${selectedFound} al gevonden` : null,
              selectedOpportunities > 0 ? plural(selectedOpportunities, "kans", "kansen") : null,
            ]
              .filter(Boolean)
              .join(", ")}
          </p>
          <button
            type="button"
            onClick={() => setSelected(new Set())}
            className="text-[13px] text-white/70 hover:text-white"
          >
            Selectie wissen
          </button>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => void dismiss(selectedItems.map((s) => s.id))}
            className="border-white bg-white font-semibold text-black hover:bg-neutral-100"
          >
            Niet volgen
          </Button>
          <Button
            variant="outline"
            onClick={() => onAdd(selectedItems)}
            className="border-white bg-white font-semibold text-black hover:bg-neutral-100"
          >
            {selectedItems.length.toLocaleString("nl-NL")} toevoegen…
          </Button>
        </div>
      )}
    </div>
  )
}

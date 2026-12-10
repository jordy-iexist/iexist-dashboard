"use client"

import { ArrowRight, Check, ChevronDown, Circle, ExternalLink, Loader2, Minus, Send } from "lucide-react"
import Link from "next/link"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { itemKind, itemSeverity } from "@/components/livegang/scan/checklist-logic"
import { formatDate } from "@/components/livegang/scan/issues-logic"
import { SeverityDot } from "@/components/livegang/scan/ui"
import { formatDateTime, MANUAL_STATUS_LABELS, type ChecklistItem, type ManualStatus } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

// Paneel rechts van de gedeelde Checklist, plus de kleine bouwstenen die lijst en paneel delen.

/** Verwijzing vanuit een checklistpunt naar de plek waar de details staan (ander tabblad). */
export type ChecklistItemAction = { label: string; onClick: () => void }

/** Keuze in de statuslijst: een handmatige status, of "auto" = terug naar wat de scan zegt (null). */
export type ChecklistStatusChoice = ManualStatus | "auto"

const EFFECTIVE_TO_STATUS: Record<ChecklistItem["effective"], ManualStatus> = {
  open: "open",
  done: "afgerond",
  nvt: "nvt",
}

/** Huidige status zoals de lijst hem toont (Open / Afgerond / N.v.t.). */
export function shownStatus(item: ChecklistItem): ManualStatus {
  return EFFECTIVE_TO_STATUS[item.effective]
}

/**
 * Status van een checklistpunt als keuzelijst ("Open ▾"), in de opmaak van `StatusSelect` van fase 1.
 * "Automatisch" staat er alleen bij een automatisch of hint-punt met een handmatige status: die zet de status
 * terug op wat de scan zegt.
 */
export function ChecklistStatusSelect({
  item,
  onChange,
  disabled = false,
  prefix,
  outline = false,
  className,
}: {
  item: ChecklistItem
  onChange: (choice: ChecklistStatusChoice) => void
  disabled?: boolean
  prefix?: string
  outline?: boolean
  className?: string
}) {
  const value = shownStatus(item)
  const canReset = itemKind(item) !== "handmatig" && item.manual_status !== null
  return (
    <label
      title={item.manual_status === null && itemKind(item) !== "handmatig" ? "Bepaald door de scan" : undefined}
      className={cn(
        "relative inline-flex shrink-0 items-center gap-1 rounded-md text-[13px] whitespace-nowrap focus-within:ring-[3px] focus-within:ring-ring/50",
        outline ? "h-9 border bg-card pr-8 pl-3 font-medium" : "h-7 pr-5 pl-1.5 hover:bg-muted",
        disabled && "opacity-60",
        className
      )}
    >
      {prefix && <span className="text-muted-foreground">{prefix}:</span>}
      <span>{MANUAL_STATUS_LABELS[value]}</span>
      <ChevronDown
        className={cn("pointer-events-none absolute size-3.5 text-muted-foreground", outline ? "right-2.5 size-4" : "right-0.5")}
        aria-hidden="true"
      />
      <select
        aria-label={`Status van ${item.label}`}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as ChecklistStatusChoice)}
        className="absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
      >
        <option value="open">Open</option>
        <option value="afgerond">Afgerond</option>
        <option value="nvt">N.v.t.</option>
        {canReset && <option value="auto">Automatisch (wat de scan zegt)</option>}
      </select>
    </label>
  )
}

/** Holle grijze stip met een woord, voor punten zonder ernst ("Hint", "Handmatig"). */
function HollowDot({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 text-[13px] whitespace-nowrap", className)}>
      <span aria-hidden="true" className="inline-block size-2 shrink-0 rounded-full border border-[#98a2b3]" />
      {children}
    </span>
  )
}

/** Ernst of soort van een punt: SeverityDot, of grijs "Hint" / "Handmatig" / "In orde" / "N.v.t.". */
export function ItemSeverity({ item, long = false, className }: { item: ChecklistItem; long?: boolean; className?: string }) {
  const severity = itemSeverity(item)
  if (severity) return <SeverityDot severity={severity} className={className} />
  if (item.effective === "done") {
    return (
      <span className={cn("inline-flex items-center gap-1.5 text-[13px] whitespace-nowrap text-muted-foreground", className)}>
        <Check className="size-3.5" aria-hidden="true" />
        In orde
      </span>
    )
  }
  if (item.effective === "nvt") {
    return (
      <span className={cn("inline-flex items-center gap-1.5 text-[13px] whitespace-nowrap text-muted-foreground", className)}>
        <Minus className="size-3.5" aria-hidden="true" />
        N.v.t.
      </span>
    )
  }
  const kind = itemKind(item)
  if (kind === "hint") return <HollowDot className={className}>{long ? "Hint · zelf bevestigen" : "Hint"}</HollowDot>
  if (kind === "handmatig") return <HollowDot className={className}>{long ? "Handmatig · zelf controleren" : "Handmatig"}</HollowDot>
  const unscanned = !item.auto || item.auto.status === "unknown"
  return <HollowDot className={className}>{unscanned ? "Niet gescand" : "Controleren"}</HollowDot>
}

/** Aantal pagina's (URL's) in de evidence van een punt. */
export function evidencePages(item: ChecklistItem): number {
  return (item.auto?.evidence ?? []).filter((value) => /https?:\/\//.test(value)).length
}

/** Omvang van een punt: "n pagina's", "Sitebreed", "Bevestigen" (hint) of "Zelf controleren" (handmatig). */
export function itemExtent(item: ChecklistItem): string {
  const kind = itemKind(item)
  if (kind === "hint") return "Bevestigen"
  if (kind === "handmatig") return "Zelf controleren"
  const pages = evidencePages(item)
  if (pages) return pages === 1 ? "1 pagina" : `${pages} pagina's`
  return "Sitebreed"
}

/** Status als icoon (voor de printversie). */
export function EffectiveIcon({ item }: { item: ChecklistItem }) {
  if (item.effective === "done") {
    return (
      <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-green-600 text-white">
        <Check className="size-3.5" />
      </span>
    )
  }
  if (item.effective === "nvt") {
    return (
      <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <Minus className="size-3.5" />
      </span>
    )
  }
  const bad = item.auto?.status === "error"
  return <Circle className={cn("size-6 shrink-0", bad ? "text-red-500" : "text-muted-foreground/60")} />
}

/** Eenvoudige lijst met evidence-regels; URL's worden links. */
export function Evidence({ values }: { values: string[] }) {
  if (!values.length) return null
  return (
    <ul className="space-y-0.5 text-xs">
      {values.map((value, index) => {
        const url = value.match(/https?:\/\/\S+/)?.[0]
        if (url) {
          const label = value.replace(url, "").trim()
          return (
            <li key={index} className="flex min-w-0 items-center gap-1">
              {label && <span className="shrink-0 text-muted-foreground">{label}</span>}
              <a href={url} target="_blank" rel="noreferrer noopener" className="inline-flex min-w-0 items-center gap-1 text-primary hover:underline">
                <span className="truncate">{url}</span>
                <ExternalLink className="size-3 shrink-0" />
              </a>
            </li>
          )
        }
        return (
          <li key={index} className="break-words text-muted-foreground">
            {value}
          </li>
        )
      })}
    </ul>
  )
}

/** Pad van een URL voor in een lijst ("/blog/wat-is-geo"); de homepage als "/". */
function shortUrl(url: string): string {
  try {
    const parsed = new URL(url)
    return `${parsed.pathname}${parsed.search}` || "/"
  } catch {
    return url
  }
}

const EVIDENCE_LIMIT = 10

/** Evidence als kaart met regels (zoals de paginalijst in het paneel van fase 1). */
function EvidenceCard({ values }: { values: string[] }) {
  const [all, setAll] = useState(false)
  if (!values.length) return null
  const shown = all ? values : values.slice(0, EVIDENCE_LIMIT)
  const pages = values.filter((v) => /https?:\/\//.test(v)).length
  return (
    <div className="space-y-2">
      <h3 className="text-[13px] font-semibold">
        {pages === values.length ? "Pagina's" : "Gevonden"} ({values.length})
      </h3>
      <ul className="divide-y rounded-xl border bg-card">
        {shown.map((value, index) => {
          const url = value.match(/https?:\/\/\S+/)?.[0]
          const rest = url ? value.replace(url, "").replace(/^[\s:–-]+|[\s:–-]+$/g, "") : value
          return (
            <li key={index} className="flex items-start gap-3 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                {url ? (
                  <a
                    href={url}
                    target="_blank"
                    rel="noreferrer noopener"
                    title={`${url} openen in een nieuw tabblad`}
                    className="text-[13px] font-medium break-all hover:text-primary hover:underline"
                  >
                    {shortUrl(url)}
                  </a>
                ) : (
                  <p className="text-[13px] break-words">{value}</p>
                )}
                {url && rest && <p className="mt-0.5 text-xs break-words text-muted-foreground">{rest}</p>}
              </div>
              {url && (
                <a
                  href={url}
                  target="_blank"
                  rel="noreferrer noopener"
                  aria-label="Pagina openen"
                  title="Pagina openen"
                  className="mt-0.5 shrink-0 text-muted-foreground hover:text-primary"
                >
                  <ExternalLink className="size-3.5" aria-hidden="true" />
                </a>
              )}
            </li>
          )
        })}
      </ul>
      {values.length > EVIDENCE_LIMIT && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          className="text-[13px] text-foreground hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          {all ? "Minder tonen" : `Nog ${values.length - EVIDENCE_LIMIT} tonen`}
        </button>
      )}
    </div>
  )
}

export type ChecklistSheetProps = {
  /** Punt dat open staat (de actuele versie uit de checklist); null = dicht. */
  item: ChecklistItem | null
  /** Label van de sectie (blok) van het punt. */
  sectionLabel: string | null
  /** Moment van de scan waar de checklist op gebaseerd is, als bekend. */
  scannedAt?: string | null
  busy: boolean
  /** Voortgang van doorzetten naar Monday ("1 / 1"), of null. */
  pushing: string | null
  error: string | null
  action: ChecklistItemAction | null
  details?: React.ReactNode
  phase1Href?: (group: string) => string | null
  onClose: () => void
  onStatus: (choice: ChecklistStatusChoice) => void
  onNote: (note: string) => void
  onPush: () => void
}

/** Paneel rechts met één checklistpunt: wat de scan zag, aanpak, bewijs, notitie en status. */
export function ChecklistSheet(props: ChecklistSheetProps) {
  const { item, onClose } = props
  return (
    <Sheet open={item !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 p-0 sm:max-w-[480px]">
        {item && <SheetBody key={item.key} {...props} item={item} />}
      </SheetContent>
    </Sheet>
  )
}

function SheetBody({
  item,
  sectionLabel,
  scannedAt,
  busy,
  pushing,
  error,
  action,
  details,
  phase1Href,
  onClose,
  onStatus,
  onNote,
  onPush,
}: ChecklistSheetProps & { item: ChecklistItem }) {
  const [note, setNote] = useState(item.note ?? "")
  const [savedNote, setSavedNote] = useState(item.note)
  // Notitieveld laten meelopen als de opgeslagen notitie verandert (na herladen).
  if (savedNote !== item.note) {
    setSavedNote(item.note)
    setNote(item.note ?? "")
  }

  const kind = itemKind(item)
  const code = item.code ?? null
  const group = item.group ?? null
  const groupText = group ? `${group}${item.group_label ? ` ${item.group_label}` : ""}` : null
  const crumbs = [code, sectionLabel, groupText && groupText !== code ? groupText : null].filter(Boolean).join(" · ")
  const pages = evidencePages(item)
  const extent = kind === "auto" || pages ? (pages ? (pages === 1 ? "1 pagina" : `${pages} pagina's`) : "Sitebreed") : null
  const scanned = kind !== "handmatig" ? formatDate(scannedAt) : null
  const f1Groups = item.f1_groups ?? []
  const evidence = item.auto?.evidence ?? []

  return (
    <>
      <SheetHeader className="gap-1 border-b px-6 pt-5 pb-4">
        {crumbs && <p className="pr-8 text-xs text-muted-foreground">{crumbs}</p>}
        <SheetTitle className="pr-8 text-lg leading-snug">{item.label}</SheetTitle>
        <SheetDescription asChild>
          <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
            <ItemSeverity item={item} long className="text-foreground" />
            {itemSeverity(item) && kind !== "auto" && <span>{kind === "hint" ? "Hint" : "Handmatig"}</span>}
            {extent && <span className="tabular-nums">{extent}</span>}
            {scanned && <span>Gescand op {scanned}</span>}
          </div>
        </SheetDescription>
      </SheetHeader>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-5">
        <div className="space-y-4">
          <div className="space-y-1">
            <h3 className="text-[13px] font-semibold">Wat de scan zag</h3>
            <p className="text-[13px] leading-relaxed text-foreground/90">
              {item.auto?.message ||
                (kind === "handmatig" ? "Dit punt controleer je zelf; de scan kijkt er niet naar." : "Nog niet gescand.")}
            </p>
          </div>
          {item.description && (
            <div className="rounded-lg border bg-muted/40 px-4 py-3">
              <h3 className="text-[13px] font-semibold">Aanpak</h3>
              <p className="mt-1 text-[13px] leading-relaxed text-foreground/90">{item.description}</p>
            </div>
          )}
        </div>

        {details ? <div className="text-[13px]">{details}</div> : <EvidenceCard values={evidence} />}

        {f1Groups.length > 0 && phase1Href && (
          <p className="text-[13px]">
            <span className="text-muted-foreground">Details per pagina in fase 1: </span>
            {f1Groups.map((g, index) => {
              const href = phase1Href(g)
              return (
                <span key={g}>
                  {index > 0 && ", "}
                  {href ? (
                    <Link href={href} className="font-medium text-primary hover:underline">
                      {g}
                    </Link>
                  ) : (
                    g
                  )}
                </span>
              )
            })}
          </p>
        )}

        <label className="block space-y-1.5">
          <span className="text-[13px] font-semibold">Notitie</span>
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            onBlur={() => {
              if ((item.note ?? "") !== note.trim()) onNote(note)
            }}
            rows={3}
            placeholder="Bijv. wat er gecontroleerd is, door wie, of waarom n.v.t."
            className="w-full rounded-lg border bg-card px-3 py-2 text-[13px] focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          />
          <span className="block text-xs text-muted-foreground">
            Laatst bijgewerkt: {item.updated_at ? formatDateTime(item.updated_at) : "nog niet"}.
          </span>
        </label>

        {error && <p className="text-[13px] text-red-700 dark:text-red-400">{error}</p>}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t px-6 py-4">
        {action && (
          <Button
            variant="outline"
            onClick={() => {
              onClose()
              action.onClick()
            }}
          >
            {action.label} <ArrowRight aria-hidden="true" />
          </Button>
        )}
        {item.external_url ? (
          <a
            href={item.external_url}
            target="_blank"
            rel="noreferrer noopener"
            title="Item in Monday openen"
            className="inline-flex h-9 items-center gap-1 px-1 text-[13px] text-primary hover:underline"
          >
            Open in Monday <ExternalLink className="size-3.5" aria-hidden="true" />
          </a>
        ) : (
          <Button variant="outline" disabled={busy} onClick={onPush}>
            {pushing ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
            {pushing ? `Doorzetten… ${pushing}` : "Naar Monday"}
          </Button>
        )}
        <ChecklistStatusSelect
          item={item}
          outline
          prefix="Status"
          disabled={busy}
          onChange={onStatus}
          className="ml-auto"
        />
      </div>
    </>
  )
}

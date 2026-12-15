"use client"

// Paneel rechts over het bord met de details van één kaart: velden om te wijzigen, de gebundelde
// bevindingen, een link naar de bron en verwijderen. De kop komt direct uit de bordkaart; de rest
// (notitie, punten, bronlink) haalt het paneel zelf op met `fetchCard`.

import { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowRight, FileText, Loader2, MessageCircleQuestionMark } from "lucide-react"

import { ErrorNote } from "@/components/analytics/states"
import { fieldClassName } from "@/components/settings/SettingsSection"
import { selectClass } from "@/components/klanten/analyses/form-controls"
import { shortUrl } from "@/components/klanten/analyses/result-parts"
import { Pill, SeverityBadge } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { AssigneeAvatar, KindBadge } from "@/components/werkvoorraad/parts"
import type { DeleteResult } from "@/components/werkvoorraad/use-work-board"
import type { IssueSeverity } from "@/lib/launch-checklist"
import { PROPOSAL_STATUS_LABELS, proposalHref } from "@/lib/proposals"
import {
  contentPageHrefOf,
  EFFORT_LABELS,
  EFFORTS,
  fetchCard,
  groupPoints,
  POINT_GROUP_LABELS,
  formatDayMonth,
  KINDS,
  scoreOf,
  SEVERITIES,
  SEVERITY_LABELS,
  SOURCE_LABELS,
  sourceHref,
  STATUS_LABELS,
  STATUS_ORDER,
  WorkQueueError,
  type WorkBoardUser,
  type WorkCard,
  type WorkCardDetail,
  type WorkCardItem,
  type WorkCardPatch,
  type WorkCardProposal,
  type WorkEffort,
  type WorkKind,
  type WorkSeverity,
  type WorkSource,
  type WorkStatus,
} from "@/lib/work-queue"
import { cn } from "@/lib/utils"

type WorkItemSheetProps = {
  cardId: string | null
  card: WorkCard | null
  users: WorkBoardUser[]
  onClose: () => void
  onPatch: (id: string, patch: WorkCardPatch) => Promise<WorkCardDetail | null>
  onMove: (id: string, toStatus: WorkStatus) => Promise<boolean>
  onDelete: (id: string) => Promise<DeleteResult>
  /**
   * Maakt een voorstel van alleen deze kaart en opent het (de pagina wisselt). Geeft een
   * foutmelding terug als het niet lukt. Zonder deze functie toont het paneel de oude stap
   * "Naar In voorstel".
   */
  onPropose?: (card: WorkCard) => Promise<string | null>
  /** Sluit het paneel en start op het bord het kiezen van kaarten, met deze kaart al gekozen. */
  onPickMore?: (card: WorkCard) => void
}

/** Aantal bevindingen dat zonder "meer tonen" zichtbaar is. */
const ITEMS_PAGE = 50

const labelClass = "text-xs font-semibold text-muted-foreground"

/** Knoppen naar de volgende stap: de eerste is de hoofdactie. */
const NEXT_STEPS: Partial<Record<WorkStatus, { status: WorkStatus; label: string }[]>> = {
  kans: [
    { status: "voorstel", label: "Naar In voorstel" },
    { status: "todo", label: "Direct inplannen" },
  ],
  voorstel: [
    { status: "todo", label: "Inplannen" },
    { status: "kans", label: "Terug naar Kans" },
  ],
}

export function WorkItemSheet({
  cardId,
  card,
  users,
  onClose,
  onPatch,
  onMove,
  onDelete,
  onPropose,
  onPickMore,
}: WorkItemSheetProps) {
  // Het laatst geopende id blijft staan tijdens de sluitanimatie, zodat de inhoud niet wegspringt.
  const [shownId, setShownId] = useState(cardId)
  if (cardId && cardId !== shownId) setShownId(cardId)

  return (
    <Sheet open={cardId !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        {shownId ? (
          <SheetBody
            key={shownId}
            id={shownId}
            card={card && card.id === shownId ? card : null}
            users={users}
            onClose={onClose}
            onPatch={onPatch}
            onMove={onMove}
            onDelete={onDelete}
            onPropose={onPropose}
            onPickMore={onPickMore}
          />
        ) : (
          <SheetHeader>
            <SheetTitle className="sr-only">Taak</SheetTitle>
          </SheetHeader>
        )}
      </SheetContent>
    </Sheet>
  )
}

type LoadState = "loading" | "ready" | "not_found" | "error"

function SheetBody({
  id,
  card,
  users,
  onClose,
  onPatch,
  onMove,
  onDelete,
  onPropose,
  onPickMore,
}: Omit<WorkItemSheetProps, "cardId"> & { id: string }) {
  const [detail, setDetail] = useState<WorkCardDetail | null>(null)
  const [loadState, setLoadState] = useState<LoadState>("loading")
  const [loadError, setLoadError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    fetchCard(id, controller.signal)
      .then((result) => {
        setDetail(result)
        setLoadState("ready")
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof WorkQueueError && error.status === 404) {
          setLoadState("not_found")
          return
        }
        setLoadError(error instanceof Error ? error.message : "Er ging iets mis.")
        setLoadState("error")
      })
    return () => controller.abort()
  }, [id, reloadKey])

  // Kop: meteen uit de bordkaart, of uit het detail als de kaart niet op het bord staat.
  const view: WorkCard | null = detail ?? card

  if (loadState === "not_found") {
    return (
      <>
        <SheetHeader>
          <SheetTitle>{view?.title ?? "Taak"}</SheetTitle>
          <SheetDescription>Deze taak bestaat niet meer.</SheetDescription>
        </SheetHeader>
        <div className="px-4">
          <Button variant="outline" onClick={onClose}>
            Sluiten
          </Button>
        </div>
      </>
    )
  }

  return (
    <>
      <SheetHeader className="gap-2 pr-10">
        {view ? (
          <>
            <SheetTitle className="text-lg leading-snug break-words">{view.title}</SheetTitle>
            <SheetDescription>
              {view.customer_name} · {SOURCE_LABELS[view.source]}
            </SheetDescription>
          </>
        ) : (
          <>
            <SheetTitle className="sr-only">Taak laden</SheetTitle>
            <Skeleton className="h-6 w-3/4" />
            <Skeleton className="h-4 w-1/2" />
          </>
        )}
      </SheetHeader>

      <div className="flex flex-col gap-6 px-4 pb-4">
        {loadState === "error" && (
          <div className="space-y-2">
            <ErrorNote>{loadError ?? "Laden mislukt."}</ErrorNote>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setLoadState("loading")
                setReloadKey((key) => key + 1)
              }}
            >
              Opnieuw proberen
            </Button>
          </div>
        )}

        {view && (
          <CardFields
            id={id}
            view={view}
            loaded={detail !== null}
            users={users}
            onPatch={onPatch}
            onMove={onMove}
            onSaved={setDetail}
            onMoved={(status) => setDetail((current) => (current ? { ...current, status } : current))}
            onPropose={onPropose}
            onPickMore={onPickMore}
          />
        )}

        {view?.proposal && <ProposalSection proposal={view.proposal} />}

        {detail?.resolved_by_source && (
          <p className="text-sm text-muted-foreground">Vanzelf afgerond: de bron heeft niets meer open staan.</p>
        )}

        {detail && <DoneLine detail={detail} />}

        {detail ? (
          <NoteField id={id} detail={detail} onPatch={onPatch} onSaved={setDetail} />
        ) : (
          loadState === "loading" && (
            <div className="space-y-2">
              <Skeleton className="h-4 w-20" />
              <Skeleton className="h-20 w-full" />
            </div>
          )
        )}

        {detail && detail.points ? (
          <PageCardSection detail={detail} />
        ) : detail ? (
          <ItemsSection detail={detail} />
        ) : (
          loadState === "loading" && (
            <div className="space-y-2">
              <Skeleton className="h-4 w-32" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          )
        )}

        {detail && !detail.points && <SourceSection detail={detail} />}
      </div>

      {view && (
        <DeleteFooter
          id={id}
          source={view.source}
          itemCount={view.item_count}
          inProposal={Boolean(view.proposal)}
          onDelete={onDelete}
          onClose={onClose}
        />
      )}
    </>
  )
}

// --- Velden -----------------------------------------------------------------------------------

function CardFields({
  id,
  view,
  loaded,
  users,
  onPatch,
  onMove,
  onSaved,
  onMoved,
  onPropose,
  onPickMore,
}: {
  id: string
  view: WorkCard
  loaded: boolean
  users: WorkBoardUser[]
  onPatch: WorkItemSheetProps["onPatch"]
  onMove: WorkItemSheetProps["onMove"]
  onSaved: (detail: WorkCardDetail) => void
  onMoved: (status: WorkStatus) => void
  onPropose?: WorkItemSheetProps["onPropose"]
  onPickMore?: WorkItemSheetProps["onPickMore"]
}) {
  const manual = view.source === "manual"
  // Tijdelijke waarden tijdens het opslaan; daarna (of bij een fout) geldt weer de kaart.
  const [pendingStatus, setPendingStatus] = useState<WorkStatus | null>(null)
  const [pendingAssignee, setPendingAssignee] = useState<string | null | undefined>(undefined)
  const [pendingKind, setPendingKind] = useState<WorkKind | null>(null)
  const [pendingEffort, setPendingEffort] = useState<WorkEffort | null>(null)
  const [pendingSeverity, setPendingSeverity] = useState<WorkSeverity | null>(null)
  const [error, setError] = useState<string | null>(null)

  const status = pendingStatus ?? view.status
  const assignee = pendingAssignee !== undefined ? pendingAssignee : view.assignee_id
  const kind = pendingKind ?? view.kind
  const effort = pendingEffort ?? view.effort
  const severity = pendingSeverity ?? view.severity
  // Een kans gaat via een echt voorstel naar In voorstel; alleen verschuiven zou een kaart In
  // voorstel zetten zonder voorstel.
  const canPropose = Boolean(onPropose) && status === "kans" && !view.proposal
  const nextSteps = (NEXT_STEPS[status] ?? []).filter((step) => !(canPropose && step.status === "voorstel"))
  const [proposing, setProposing] = useState(false)
  const assigneeKnown = !view.assignee_id || users.some((user) => user.id === view.assignee_id)

  async function changeStatus(next: WorkStatus) {
    if (next === view.status) return
    setError(null)
    setPendingStatus(next)
    const ok = await onMove(id, next)
    setPendingStatus(null)
    if (ok) onMoved(next)
    else setError("Verplaatsen mislukt")
  }

  async function propose() {
    if (!onPropose || proposing) return
    setError(null)
    setProposing(true)
    const message = await onPropose(view)
    // Gelukt: de pagina wisselt naar het voorstel; "bezig" blijft tot dan staan.
    if (message) {
      setError(message)
      setProposing(false)
    }
  }

  async function changeAssignee(value: string) {
    const next = value || null
    if (next === view.assignee_id) return
    setError(null)
    setPendingAssignee(next)
    const result = await onPatch(id, { assignee_id: next })
    setPendingAssignee(undefined)
    if (result) onSaved(result)
    else setError("Opslaan mislukt")
  }

  async function changeKind(next: WorkKind) {
    if (next === view.kind) return
    setError(null)
    setPendingKind(next)
    const result = await onPatch(id, { kind: next })
    setPendingKind(null)
    if (result) onSaved(result)
    else setError("Opslaan mislukt")
  }

  async function changeEffort(next: WorkEffort) {
    if (next === view.effort) return
    setError(null)
    setPendingEffort(next)
    const result = await onPatch(id, { effort: next })
    setPendingEffort(null)
    if (result) onSaved(result)
    else setError("Opslaan mislukt")
  }

  async function changeSeverity(next: WorkSeverity) {
    if (next === view.severity) return
    setError(null)
    setPendingSeverity(next)
    const result = await onPatch(id, { severity: next })
    setPendingSeverity(null)
    if (result) onSaved(result)
    else setError("Opslaan mislukt")
  }

  return (
    <div className="space-y-4">
      {manual && <TitleField id={id} title={view.title} onPatch={onPatch} onSaved={onSaved} />}

      {(canPropose || nextSteps.length > 0) && (
        <div className="flex flex-wrap items-center gap-2">
          {canPropose && (
            <>
              <Button
                size="sm"
                className="font-semibold"
                disabled={proposing || pendingStatus !== null || !loaded}
                onClick={() => void propose()}
              >
                {proposing ? <Loader2 className="animate-spin" aria-hidden="true" /> : <FileText aria-hidden="true" />}
                {proposing ? "Voorstel wordt gemaakt…" : "Voorstel maken"}
              </Button>
              {onPickMore && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-muted-foreground"
                  disabled={proposing}
                  title="Kies op het bord meer kansen van deze klant voor hetzelfde voorstel"
                  onClick={() => onPickMore(view)}
                >
                  Meer kaarten kiezen
                </Button>
              )}
            </>
          )}
          {nextSteps.map((step, index) => {
            const primary = index === 0 && !canPropose
            return (
              <Button
                key={step.status}
                size="sm"
                variant={primary ? "default" : "ghost"}
                className={primary ? "font-semibold" : "text-muted-foreground"}
                disabled={pendingStatus !== null || !loaded || proposing}
                onClick={() => void changeStatus(step.status)}
              >
                {step.label}
                {primary && <ArrowRight aria-hidden="true" />}
              </Button>
            )
          })}
        </div>
      )}

      <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <dt className={labelClass}>Klant</dt>
          <dd className="text-sm">{view.customer_name}</dd>
        </div>
        <div className="space-y-1.5">
          <dt className={labelClass}>
            {manual ? <label htmlFor={`${id}-kind`}>Soort</label> : "Soort"}
          </dt>
          <dd>
            {manual ? (
              <select
                id={`${id}-kind`}
                className={selectClass}
                value={kind}
                disabled={pendingKind !== null}
                onChange={(event) => void changeKind(event.target.value as WorkKind)}
              >
                {KINDS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            ) : (
              <KindBadge kind={view.kind} />
            )}
          </dd>
        </div>
        <div className="space-y-1.5">
          <dt className={labelClass}>
            <label htmlFor={`${id}-status`}>Status</label>
          </dt>
          <dd>
            <select
              id={`${id}-status`}
              className={selectClass}
              value={status}
              disabled={pendingStatus !== null || !loaded}
              onChange={(event) => void changeStatus(event.target.value as WorkStatus)}
            >
              {STATUS_ORDER.map((option) => (
                <option key={option} value={option}>
                  {STATUS_LABELS[option]}
                </option>
              ))}
            </select>
          </dd>
        </div>
        <div className="space-y-1.5">
          <dt className={labelClass}>
            <label htmlFor={`${id}-assignee`}>Medewerker</label>
          </dt>
          <dd className="flex items-center gap-2">
            <AssigneeAvatar
              userId={assignee}
              name={users.find((user) => user.id === assignee)?.name ?? (assignee ? view.assignee_name : null)}
              className="shrink-0"
            />
            <select
              id={`${id}-assignee`}
              className={selectClass}
              value={assignee ?? ""}
              disabled={pendingAssignee !== undefined}
              onChange={(event) => void changeAssignee(event.target.value)}
            >
              <option value="">Niet toegewezen</option>
              {!assigneeKnown && view.assignee_id && (
                <option value={view.assignee_id}>{view.assignee_name ?? "Onbekende medewerker"}</option>
              )}
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.name}
                </option>
              ))}
            </select>
          </dd>
        </div>
        {status !== "done" && (
          <>
            <div className="space-y-1.5">
              <dt className={labelClass} id={`${id}-effort`}>
                Moeite
              </dt>
              <dd className="flex flex-wrap items-center gap-2">
                <ChoiceGroup
                  labelledBy={`${id}-effort`}
                  options={EFFORTS}
                  labels={EFFORT_LABELS}
                  value={effort}
                  disabled={pendingEffort !== null}
                  onChange={(next) => void changeEffort(next)}
                />
                <span className="text-xs text-muted-foreground" title="Impact × gemak, van 1 tot 9">
                  Score{" "}
                  <span className="font-semibold text-foreground tabular-nums">{scoreOf(severity, effort)}</span>
                </span>
              </dd>
            </div>
            <div className="space-y-1.5">
              <dt className={labelClass} id={`${id}-impact`}>
                Impact
              </dt>
              <dd>
                {manual ? (
                  <ChoiceGroup
                    labelledBy={`${id}-impact`}
                    options={SEVERITIES}
                    labels={SEVERITY_LABELS}
                    value={severity}
                    disabled={pendingSeverity !== null}
                    onChange={(next) => void changeSeverity(next)}
                  />
                ) : (
                  <span className="inline-flex h-8 items-center gap-2 text-xs text-muted-foreground">
                    <SeverityBadge severity={view.severity} />
                    uit de bron
                  </span>
                )}
              </dd>
            </div>
          </>
        )}
      </dl>

      {error && <InlineError>{error}</InlineError>}
    </div>
  )
}

/** Drie knoppen naast elkaar waarvan er één gekozen is (moeite, impact). */
function ChoiceGroup<T extends string>({
  labelledBy,
  options,
  labels,
  value,
  disabled,
  onChange,
}: {
  labelledBy: string
  options: readonly T[]
  labels: Record<T, string>
  value: T
  disabled: boolean
  onChange: (value: T) => void
}) {
  return (
    <div
      role="group"
      aria-labelledby={labelledBy}
      className="inline-flex max-w-full items-center gap-0.5 rounded-full border bg-card p-0.5"
    >
      {options.map((option) => {
        const active = option === value
        return (
          <button
            key={option}
            type="button"
            aria-pressed={active}
            disabled={disabled}
            onClick={() => onChange(option)}
            className={cn(
              "inline-flex h-7 items-center rounded-full px-3 text-xs font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-60",
              active ? "bg-foreground text-background" : "text-muted-foreground hover:bg-muted hover:text-foreground"
            )}
          >
            {labels[option]}
          </button>
        )
      })}
    </div>
  )
}

/** Titel van een eigen taak; opslaan bij blur of Enter. */
function TitleField({
  id,
  title,
  onPatch,
  onSaved,
}: {
  id: string
  title: string
  onPatch: WorkItemSheetProps["onPatch"]
  onSaved: (detail: WorkCardDetail) => void
}) {
  // `null` = niet aangeraakt: dan volgt het veld de kaart.
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [state, setState] = useState<"saved" | "error" | "empty" | null>(null)

  async function save() {
    if (draft === null || saving) return
    const next = draft.trim()
    if (next === title) {
      setDraft(null)
      return
    }
    if (!next) {
      setState("empty")
      return
    }
    setSaving(true)
    const result = await onPatch(id, { title: next })
    setSaving(false)
    if (result) {
      onSaved(result)
      setDraft(null)
      setState("saved")
    } else {
      setState("error")
    }
  }

  return (
    <div className="space-y-1.5">
      <label htmlFor={`${id}-title`} className={labelClass}>
        Titel
      </label>
      <Input
        id={`${id}-title`}
        value={draft ?? title}
        maxLength={300}
        disabled={saving}
        aria-invalid={state === "empty" || undefined}
        onChange={(event) => {
          setDraft(event.target.value)
          setState(null)
        }}
        onBlur={() => void save()}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault()
            void save()
          }
        }}
      />
      {state === "saved" && <p className="text-xs text-muted-foreground">Opgeslagen</p>}
      {state === "error" && <InlineError>Opslaan mislukt</InlineError>}
      {state === "empty" && <InlineError>Een titel is verplicht</InlineError>}
    </div>
  )
}

/** Notitie; opslaan bij blur. */
function NoteField({
  id,
  detail,
  onPatch,
  onSaved,
}: {
  id: string
  detail: WorkCardDetail
  onPatch: WorkItemSheetProps["onPatch"]
  onSaved: (detail: WorkCardDetail) => void
}) {
  const saved = detail.note ?? ""
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [state, setState] = useState<"saved" | "error" | null>(null)

  async function save() {
    if (draft === null || saving) return
    if (draft.trim() === saved.trim()) {
      setDraft(null)
      return
    }
    setSaving(true)
    const result = await onPatch(id, { note: draft.trim() || null })
    setSaving(false)
    if (result) {
      onSaved(result)
      setDraft(null)
      setState("saved")
    } else {
      setState("error")
    }
  }

  return (
    <div className="space-y-1.5">
      <label htmlFor={`${id}-note`} className={labelClass}>
        Notitie
      </label>
      <textarea
        id={`${id}-note`}
        rows={4}
        className={cn(fieldClassName, "resize-y")}
        placeholder="Voeg een notitie toe"
        value={draft ?? saved}
        disabled={saving}
        onChange={(event) => {
          setDraft(event.target.value)
          setState(null)
        }}
        onBlur={() => void save()}
      />
      {state === "saved" && <p className="text-xs text-muted-foreground">Opgeslagen</p>}
      {state === "error" && <InlineError>Opslaan mislukt</InlineError>}
    </div>
  )
}

function DoneLine({ detail }: { detail: WorkCardDetail }) {
  const parts: string[] = []
  if (detail.source === "manual" && detail.created_by_name) {
    parts.push(`Aangemaakt door ${detail.created_by_name} op ${formatDayMonth(detail.created_at)}`)
  }
  if (detail.status === "done" && !detail.resolved_by_source) {
    const day = formatDayMonth(detail.done_at)
    const by = detail.done_by_name ? ` door ${detail.done_by_name}` : ""
    parts.push(`Afgerond${by}${day ? ` op ${day}` : ""}`)
  }
  if (parts.length === 0) return null
  return <p className="text-xs text-muted-foreground">{parts.join(" · ")}</p>
}

// --- Bevindingen en bron ----------------------------------------------------------------------

function isIssueSeverity(value: string | null): value is IssueSeverity {
  return value === "hoog" || value === "middel" || value === "laag"
}

function ItemsSection({ detail }: { detail: WorkCardDetail }) {
  const [visible, setVisible] = useState(ITEMS_PAGE)
  const items = detail.items
  if (items.length === 0) {
    if (detail.source === "manual") return null
    return (
      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Bevindingen (0)</h3>
        <p className="text-sm text-muted-foreground">Er staan geen bevindingen meer open.</p>
      </section>
    )
  }
  const hidden = Math.max(0, items.length - visible)

  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold">
        Bevindingen ({items.length.toLocaleString("nl-NL")})
      </h3>
      <ul className="divide-y rounded-lg border">
        {items.slice(0, visible).map((item) => (
          <ItemRow key={item.key} item={item} />
        ))}
      </ul>
      {hidden > 0 && (
        <div className="flex justify-center">
          <Button
            variant="ghost"
            size="sm"
            className="font-medium text-muted-foreground"
            onClick={() => setVisible((count) => count + ITEMS_PAGE)}
          >
            Meer tonen ({hidden.toLocaleString("nl-NL")})
          </Button>
        </div>
      )}
    </section>
  )
}

function ItemRow({ item }: { item: WorkCardItem }) {
  const location = item.path || (item.url ? shortUrl(item.url) : null)
  return (
    <li className="flex items-start gap-3 px-3 py-2.5">
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className="text-sm break-words">{item.title}</p>
        {location &&
          (item.url ? (
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer noopener"
              title={item.url}
              className="block truncate text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            >
              {location}
            </a>
          ) : (
            <p className="truncate text-xs text-muted-foreground" title={location}>
              {location}
            </p>
          ))}
      </div>
      {isIssueSeverity(item.severity) && (
        <span className="shrink-0">
          <SeverityBadge severity={item.severity} />
        </span>
      )}
    </li>
  )
}

function SourceSection({ detail }: { detail: WorkCardDetail }) {
  const href = sourceHref(detail.source_link)
  const showLink = href !== null && href.startsWith("/dashboard/")
  const siteChanges = detail.source === "site_changes"
  if (!showLink && !siteChanges) return null
  return (
    <section className="space-y-2">
      {showLink && (
        <Button asChild variant="outline">
          <Link href={href}>
            Open in {SOURCE_LABELS[detail.source]}
            <ArrowRight aria-hidden="true" />
          </Link>
        </Button>
      )}
      {siteChanges && (
        <p className="text-sm text-muted-foreground">
          Afronden gebeurt in Aanpassingen: deze kaart gaat vanzelf naar Klaar als alles op de pagina is
          doorgevoerd of afgewezen, ook als hij nog in Kans of In voorstel staat.
        </p>
      )}
    </section>
  )
}

// --- Paginakaart -----------------------------------------------------------------------------

/** Kop boven de gekozen punten, naar de stand van de kaart. */
function scopedHeading(status: WorkStatus): string {
  if (status === "kans") return "Gekozen punten"
  if (status === "voorstel") return "Punten in het voorstel"
  return "Punten in het akkoord"
}

/**
 * Paginakaart ("Content verbeteren /pad"): de knoppen naar de contentpagina en Aanpassingen, de
 * punten in drie groepjes en hoe de kaart afgerond wordt. Met een scope (uit een voorstel) staan
 * de overige punten grijs in "Niet in het voorstel" (In voorstel) of, na het akkoord van de klant,
 * "Niet in het akkoord" (niet gekozen of door de klant afgewezen): die komen na Klaar terug als kans.
 */
function PageCardSection({ detail }: { detail: WorkCardDetail }) {
  const pageHref = contentPageHrefOf(detail.source_link)
  const changesHref = sourceHref(detail.source_link)
  const scope = detail.scope_keys && detail.scope_keys.length > 0 ? new Set(detail.scope_keys) : null
  const inScope = scope ? detail.items.filter((item) => scope.has(item.key)) : detail.items
  const outOfScope = scope ? detail.items.filter((item) => !scope.has(item.key)) : []
  const scoped = outOfScope.length > 0
  const heading = scoped ? scopedHeading(detail.status) : "Punten op deze pagina"
  // Na het voorstel: punten die niet gekozen zijn of waarmee de klant niet akkoord ging.
  const outOfScopeLabel =
    detail.status === "kans" || detail.status === "voorstel" ? "Niet in het voorstel" : "Niet in het akkoord"
  const done = detail.status === "done"

  return (
    <>
      {(pageHref || changesHref) && (
        <div className="flex flex-wrap gap-2">
          {pageHref && (
            <Button asChild className="font-semibold">
              <Link href={pageHref}>Open contentpagina</Link>
            </Button>
          )}
          {changesHref?.startsWith("/dashboard/") && (
            <Button asChild variant="outline">
              <Link href={changesHref}>Bekijk in Aanpassingen</Link>
            </Button>
          )}
        </div>
      )}

      <section className="space-y-3 border-t pt-4">
        <h3 className="text-sm font-semibold">
          {heading} ({inScope.length.toLocaleString("nl-NL")})
        </h3>
        {inScope.length === 0 ? (
          <p className="text-sm text-muted-foreground">Er staan geen punten meer open.</p>
        ) : (
          groupPoints(inScope).map((group) => (
            <div key={group.group ?? "overig"} className="space-y-1.5">
              <p className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                {group.group ? POINT_GROUP_LABELS[group.group] : "Overige punten"} · {group.items.length}
              </p>
              <ul className="space-y-1">
                {group.items.map((item) => (
                  <li key={item.key} className="flex items-start gap-3 rounded-md bg-muted/60 px-3 py-2">
                    <p className="min-w-0 flex-1 text-sm break-words">{item.title}</p>
                    {isIssueSeverity(item.severity) && (
                      <span className="shrink-0">
                        <SeverityBadge severity={item.severity} />
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))
        )}

        {scoped && (
          <div className="space-y-1.5 pt-1">
            <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-muted-foreground">
              {outOfScopeLabel} ({outOfScope.length.toLocaleString("nl-NL")})
              <Pill tone="muted">komen terug als kans</Pill>
            </p>
            <ul className="space-y-0.5 text-[13px] text-muted-foreground">
              {outOfScope.map((item) => (
                <li key={item.key} className="flex gap-2">
                  <span aria-hidden="true">–</span>
                  <span className="min-w-0 break-words">{item.title}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {!done && (
        <section aria-label="Afronden" className="space-y-1 rounded-lg bg-muted/60 px-3 py-2.5">
          <h3 className="text-sm font-semibold">Afronden</h3>
          <p className="text-[13px] text-muted-foreground">
            {scoped
              ? `Rond de punten af op de contentpagina of in Aanpassingen. De kaart gaat vanzelf naar Klaar zodra ${
                  inScope.length === 1 ? "dit punt af is" : `deze ${inScope.length} punten af zijn`
                }. ${
                  outOfScope.length === 1
                    ? "Het andere punt houdt dat niet tegen."
                    : `De ${outOfScope.length} andere punten houden dat niet tegen.`
                }`
              : "Rond de punten af op de contentpagina of in Aanpassingen. Staat er niets meer open, dan gaat de kaart vanzelf naar Klaar. Zelf naar Klaar slepen kan pas als alles af is."}
          </p>
        </section>
      )}
    </>
  )
}

// --- Voorstel --------------------------------------------------------------------------------

/** "Zit in voorstel →" met de status, en bij een open vraag de melding dat de klant iets vraagt. */
function ProposalSection({ proposal }: { proposal: WorkCardProposal }) {
  return (
    <section className="space-y-2" aria-label="Voorstel">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        <Link
          href={proposalHref(proposal.id)}
          className="rounded-sm font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
        >
          Zit in voorstel →
        </Link>
        <span className="text-muted-foreground">{PROPOSAL_STATUS_LABELS[proposal.status] ?? proposal.status}</span>
      </p>
      {proposal.open_question && (
        <p
          role="status"
          className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/50 dark:bg-amber-900/20 dark:text-amber-200"
        >
          <MessageCircleQuestionMark className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            De klant heeft een vraag over dit onderdeel. Neem contact op en leg in het voorstel vast wat het is
            geworden.
          </span>
        </p>
      )}
    </section>
  )
}

// --- Verwijderen ------------------------------------------------------------------------------

function deleteExplanation(source: WorkSource, itemCount: number): string {
  switch (source) {
    case "scan":
      return `De ${itemCount.toLocaleString("nl-NL")} bevindingen krijgen in de SEO/GEO-scan de status genegeerd. Deze kaart komt niet terug.`
    case "analysis":
      return "Dit zoekwoord komt niet meer terug op de werkvoorraad. De verbeterpunten blijven in de analyse staan."
    case "search_console":
      return "Deze pagina's komen niet meer terug op de werkvoorraad."
    case "site_changes":
      return "De voorstellen blijven open in Aanpassingen; ze verdwijnen alleen van de werkvoorraad."
    case "manual":
      return "De taak wordt verwijderd."
  }
}

function DeleteFooter({
  id,
  source,
  itemCount,
  inProposal,
  onDelete,
  onClose,
}: {
  id: string
  source: WorkSource
  itemCount: number
  inProposal: boolean
  onDelete: WorkItemSheetProps["onDelete"]
  onClose: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  // Foutzin van de backend (bijv. 409: de kaart zit in een voorstel), of null.
  const [failed, setFailed] = useState<string | null>(null)

  async function remove() {
    setDeleting(true)
    setFailed(null)
    const result = await onDelete(id)
    setDeleting(false)
    if (result.ok) onClose()
    else setFailed(result.message || "Verwijderen mislukt")
  }

  return (
    <div className="mt-auto border-t p-4">
      {confirming ? (
        <div className="space-y-3" role="group" aria-label="Verwijderen bevestigen">
          <p className="text-sm">{deleteExplanation(source, itemCount)}</p>
          {inProposal && (
            <p className="text-sm text-muted-foreground">
              Deze kaart zit in een voorstel. Haal hem daar eerst uit, anders lukt verwijderen niet.
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button variant="destructive" disabled={deleting} onClick={() => void remove()}>
              {deleting ? "Verwijderen…" : "Verwijderen"}
            </Button>
            <Button
              variant="outline"
              disabled={deleting}
              onClick={() => {
                setConfirming(false)
                setFailed(null)
              }}
            >
              Annuleren
            </Button>
          </div>
          {failed && <InlineError>{failed}</InlineError>}
        </div>
      ) : (
        <Button
          variant="ghost"
          className="text-red-700 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
          onClick={() => setConfirming(true)}
        >
          Verwijderen
        </Button>
      )}
    </div>
  )
}

function InlineError({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="text-xs text-red-700 dark:text-red-400">
      {children}
    </p>
  )
}

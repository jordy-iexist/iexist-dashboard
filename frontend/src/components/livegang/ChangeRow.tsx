"use client"

import { ArrowUpRight, Loader2 } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { ActionMenu, Dot, HollowDot, SeverityDot } from "@/components/livegang/scan/ui"
import {
  isIssueItem,
  shortDate,
  shortDateTime,
  sourceLabel,
  TOPIC_LABELS,
  updateChange,
  type ChangeAction,
  type ChangeItem,
  type Topic,
} from "@/lib/site-changes"
import { cn } from "@/lib/utils"

/** Onderwerpen waarbij de lengte ertoe doet; daar tonen we het aantal tekens. */
const LENGTH_TOPICS = new Set<Topic>(["meta_title", "meta_description"])

/** Grijze kaderstijl voor bevestigingen en de controle-uitkomst (rustig, geen gele waarschuwing). */
const GREY_BOX = "rounded-lg border bg-[#f9fafb] dark:bg-muted/40"

const LABEL = "pt-px text-xs text-muted-foreground"

function sizeInfo(topic: Topic, value: string | null) {
  return value && LENGTH_TOPICS.has(topic) ? `${value.length} tekens` : null
}

function topicLabel(topic: Topic) {
  return TOPIC_LABELS[topic] ?? topic
}

type OnChanged = (next: ChangeItem) => void

/** Eén actie (approve/reject/…) op een item uitvoeren, met laadtoestand en inline fout. */
function useChangeAction(customerId: string, item: ChangeItem, onChanged: OnChanged) {
  const [busy, setBusy] = useState<ChangeAction | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function run(action: ChangeAction, extra: { value?: string; note?: string } = {}) {
    setBusy(action)
    setError(null)
    try {
      onChanged(await updateChange(customerId, item, action, extra))
      return true
    } catch (err) {
      setError((err as Error).message)
      return false
    } finally {
      setBusy(null)
    }
  }

  return { busy, error, setError, run }
}

/** Tekstknop "Kopieer" → "Gekopieerd". */
function CopyButton({ value, onError }: { value: string; onError: (message: string) => void }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      onError("Kopiëren is niet gelukt.")
    }
  }

  return (
    <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void copy()}>
      {copied ? "Gekopieerd" : "Kopieer"}
    </Button>
  )
}

function RefLink({ href }: { href: string | null }) {
  if (!href || !/^https?:\/\//.test(href)) return null
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="inline-flex max-w-full items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline"
    >
      <span className="truncate">{href}</span>
      <ArrowUpRight className="size-3 shrink-0" aria-hidden="true" />
    </a>
  )
}

function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null
  return (
    <p role="alert" className="text-xs text-red-700 dark:text-red-400">
      {error}
    </p>
  )
}

function Spinner({ show }: { show: boolean }) {
  return show ? <Loader2 className="animate-spin" aria-hidden="true" /> : null
}

/** Inline editor van de voorgestelde tekst; opslaan = goedkeuren met deze waarde. */
function ValueEditor({
  topic,
  initial,
  onSave,
  onDone,
}: {
  topic: Topic
  initial: string
  onSave: (value: string) => Promise<boolean>
  onDone: () => void
}) {
  const [draft, setDraft] = useState(initial)
  const [saving, setSaving] = useState(false)
  const [confirmCancel, setConfirmCancel] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const dirty = draft !== initial
  const size = sizeInfo(topic, draft)

  useEffect(() => {
    textareaRef.current?.focus({ preventScroll: true })
  }, [])

  async function save() {
    if (!draft.trim() || saving) return
    setSaving(true)
    const ok = await onSave(draft.trim())
    // Bij succes verdwijnt de editor (het item is bijgewerkt); bij een fout blijft de tekst staan.
    if (ok) onDone()
    else setSaving(false)
  }

  function cancel() {
    if (dirty) setConfirmCancel(true)
    else onDone()
  }

  return (
    <div className="space-y-2">
      <textarea
        ref={textareaRef}
        value={draft}
        onChange={(ev) => {
          setDraft(ev.target.value)
          setConfirmCancel(false)
        }}
        onKeyDown={(ev) => {
          if (ev.key === "Escape") {
            ev.preventDefault()
            cancel()
          }
          if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) {
            ev.preventDefault()
            void save()
          }
        }}
        readOnly={saving}
        rows={Math.min(12, Math.max(2, draft.split("\n").length + 1))}
        aria-label="Voorstel bewerken"
        className={cn(
          "block w-full resize-y rounded-lg border border-foreground bg-card px-3 py-2.5 text-[13px] leading-relaxed outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
          saving && "opacity-70"
        )}
      />
      <p className="text-xs text-muted-foreground">
        {size ? `${size} · ` : ""}Opslaan keurt het voorstel goed met deze tekst. Esc annuleert, ⌘ + Enter slaat op.
      </p>
      {confirmCancel ? (
        <div className={cn(GREY_BOX, "space-y-1 px-4 py-3.5")}>
          <p className="text-[13px] font-semibold">Wijzigingen weggooien?</p>
          <p className="text-[13px] text-muted-foreground">Je aanpassing aan het voorstel gaat verloren.</p>
          <div className="flex flex-wrap gap-2 pt-2">
            <Button size="sm" variant="outline" onClick={() => setConfirmCancel(false)}>
              Verder bewerken
            </Button>
            <Button size="sm" onClick={onDone}>
              Wijzigingen weggooien
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" disabled={saving} onClick={cancel}>
            Annuleren
          </Button>
          <Button size="sm" disabled={saving || !draft.trim()} onClick={() => void save()}>
            <Spinner show={saving} /> Opslaan
          </Button>
        </div>
      )}
    </div>
  )
}

type ConfirmKind = "done" | "reject"

const CONFIRM_TEXT: Record<
  "done" | "reject-proposal" | "reject-issue",
  { title: string; text: string; button: string }
> = {
  done: {
    title: "Markeren als gedaan zonder controle?",
    text: "Het punt gaat naar Gedaan met de status “Zonder controle”. Dat is niet live teruggezien.",
    button: "Markeer als gedaan",
  },
  "reject-proposal": {
    title: "Voorstel afwijzen?",
    text: "Het voorstel gaat naar Afgewezen. Je kunt het daar heropenen.",
    button: "Afwijzen",
  },
  "reject-issue": {
    title: "Actiepunt negeren?",
    text: "Het actiepunt gaat naar Afgewezen. Je kunt het daar heropenen.",
    button: "Negeren",
  },
}

/** Grijze bevestiging in de rij met optionele notitie ("Gedaan zonder controle", "Afwijzen", "Negeren"). */
function ConfirmBox({
  kind,
  issue,
  busy,
  onConfirm,
  onCancel,
}: {
  kind: ConfirmKind
  issue: boolean
  busy: boolean
  onConfirm: (note: string) => void
  onCancel: () => void
}) {
  const [note, setNote] = useState("")
  const copy = CONFIRM_TEXT[kind === "done" ? "done" : issue ? "reject-issue" : "reject-proposal"]
  return (
    <form
      className={cn(GREY_BOX, "space-y-1 px-4 py-3.5")}
      onSubmit={(e) => {
        e.preventDefault()
        onConfirm(note.trim())
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape" && !busy) {
          e.preventDefault()
          onCancel()
        }
      }}
    >
      <p className="text-[13px] font-semibold">{copy.title}</p>
      <p className="text-[13px] text-muted-foreground">{copy.text}</p>
      <input
        autoFocus
        value={note}
        onChange={(e) => setNote(e.target.value)}
        maxLength={500}
        placeholder={kind === "done" ? "Notitie (optioneel)" : "Reden (optioneel)"}
        aria-label={kind === "done" ? "Notitie (optioneel)" : "Reden (optioneel)"}
        className="mt-2 h-9 w-full rounded-lg border bg-card px-3 text-[13px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
      />
      <div className="flex flex-wrap gap-2 pt-2">
        <Button size="sm" type="button" variant="outline" disabled={busy} onClick={onCancel}>
          Annuleren
        </Button>
        <Button size="sm" type="submit" disabled={busy}>
          <Spinner show={busy} /> {copy.button}
        </Button>
      </div>
    </form>
  )
}

/** Gecontroleerd maar niet (of nog wel) teruggezien op de live pagina: grijs kader met rode titel. */
function NotLiveBox({ item }: { item: ChangeItem }) {
  const detail = item.verify_detail
  if (!detail || item.verified !== false) return null
  const checked = shortDateTime(detail.checked_at)
  return (
    <div className={cn(GREY_BOX, "space-y-0.5 px-3.5 py-2.5 text-xs")}>
      <p className="font-medium text-[#d03b3b] dark:text-red-400">{detail.message || "Nog niet live teruggezien"}</p>
      {detail.live_value && (
        <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">Op de pagina staat nu: {detail.live_value}</p>
      )}
      {detail.missing.length > 0 && (
        <p className="[overflow-wrap:anywhere]">
          Ontbreekt nog: {detail.missing.map((line) => `“${line}”`).join(", ")}
        </p>
      )}
      <p className="text-muted-foreground">
        {checked ? `Gecontroleerd ${checked} · ` : ""}misschien staat de oude versie nog in de cache
      </p>
    </div>
  )
}

type RowProps = { customerId: string; item: ChangeItem; onChanged: OnChanged }

/**
 * Eén open of goedgekeurd punt: een voorstel (Huidig / Voorstel / Waarom) of een actiepunt uit
 * een scan (ernst, code, titel, aanpak). Gebruik binnen een `<ul>`.
 */
export function ChangeRow(props: RowProps) {
  return isIssueItem(props.item) ? <IssueRow {...props} /> : <ProposalRow {...props} />
}

/** Voorstel, open of goedgekeurd: labels Huidig / Voorstel (of Goedgekeurd) / Waarom met knoppen eronder. */
export function ProposalRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, setError, run } = useChangeAction(customerId, item, onChanged)
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmKind | null>(null)
  const approved = item.status === "goedgekeurd"
  const shownValue = approved ? item.approved_value ?? item.proposed_value : item.proposed_value
  const disabled = busy !== null
  const origin = sourceLabel(item)
  const status = editing ? "Bewerken" : approved ? `Goedgekeurd${item.edited ? " · bewerkt" : ""}` : origin
  const reviewedAt = shortDateTime(item.reviewed_at)

  const valueRow = (label: string, value: string | null, strong: boolean) => (
    <>
      <dt className={LABEL}>{label}</dt>
      <dd className={cn("min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]", strong ? "font-medium" : "text-foreground/80")}>
        {value}
      </dd>
      <dd className="text-right text-xs whitespace-nowrap text-muted-foreground">{sizeInfo(item.topic, value)}</dd>
    </>
  )

  return (
    <li className="space-y-2 px-5 py-4 text-[13px]">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <p className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">{item.title}</p>
        {status && <span className="text-xs text-muted-foreground">{status}</span>}
      </div>

      <dl className="grid grid-cols-[5.5rem_minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-2">
        {item.current_value && valueRow("Huidig", item.current_value, false)}
        {editing ? (
          <>
            <dt className={LABEL}>{approved ? "Goedgekeurd" : "Voorstel"}</dt>
            <dd className="col-span-2 min-w-0">
              <ValueEditor
                topic={item.topic}
                initial={shownValue ?? ""}
                onDone={() => setEditing(false)}
                onSave={(value) =>
                  // Ongewijzigd t.o.v. het voorstel: gewoon goedkeuren, zodat het niet als bewerkt telt.
                  run("approve", value === item.proposed_value ? {} : { value })
                }
              />
            </dd>
          </>
        ) : (
          valueRow(approved ? "Goedgekeurd" : "Voorstel", shownValue, true)
        )}
        {approved && item.edited && item.proposed_value && !editing && (
          <>
            <dt className={LABEL}>Voorstel</dt>
            <dd className="col-span-2 min-w-0 text-xs whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">
              {item.proposed_value}
            </dd>
          </>
        )}
        {item.rationale && !approved && !editing && (
          <>
            <dt className={LABEL}>Waarom</dt>
            <dd className="col-span-2 min-w-0 text-foreground/80">{item.rationale}</dd>
          </>
        )}
      </dl>

      {!editing && (
        <div className="space-y-2 pl-[calc(5.5rem+1rem)]">
          <RefLink href={item.ref} />
          {approved && <NotLiveBox item={item} />}
          {approved && !item.checkable && (
            <p className="text-xs text-muted-foreground">
              Niet automatisch te controleren; vink af met &ldquo;Gedaan zonder controle&rdquo;.
            </p>
          )}
          {approved && item.reviewed_by && (
            <p className="text-xs text-muted-foreground">
              Goedgekeurd door {item.reviewed_by}
              {reviewedAt ? ` op ${reviewedAt}` : ""}
            </p>
          )}
          {confirm ? (
            <ConfirmBox
              kind={confirm}
              issue={false}
              busy={busy !== null}
              onCancel={() => setConfirm(null)}
              onConfirm={(note) => {
                void run(confirm, note ? { note } : {}).then((ok) => {
                  if (ok) setConfirm(null)
                })
              }}
            />
          ) : (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              {approved ? (
                <>
                  <Button size="sm" variant="outline" disabled={disabled} onClick={() => setEditing(true)}>
                    Bewerken
                  </Button>
                  <Button size="sm" variant="outline" disabled={disabled} onClick={() => setConfirm("done")}>
                    Gedaan zonder controle
                  </Button>
                  <Button size="sm" variant="outline" disabled={disabled} onClick={() => void run("reopen")}>
                    <Spinner show={busy === "reopen"} /> Heropenen
                  </Button>
                </>
              ) : (
                <>
                  <Button size="sm" disabled={disabled} onClick={() => void run("approve")}>
                    <Spinner show={busy === "approve"} /> Goedkeuren
                  </Button>
                  <Button size="sm" variant="outline" disabled={disabled} onClick={() => setEditing(true)}>
                    Bewerken
                  </Button>
                  <Button size="sm" variant="outline" disabled={disabled} onClick={() => setConfirm("reject")}>
                    Afwijzen
                  </Button>
                </>
              )}
              {shownValue && <CopyButton value={shownValue} onError={setError} />}
            </div>
          )}
          <ErrorLine error={error} />
        </div>
      )}
      {editing && <ErrorLine error={error} />}
    </li>
  )
}

/** Actiepunt uit een scan: ernst, code, titel en aanpak; menu ⋯ met Gedaan zonder controle en Negeren. */
export function IssueRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, run } = useChangeAction(customerId, item, onChanged)
  const [confirm, setConfirm] = useState<ConfirmKind | null>(null)
  const origin = sourceLabel(item)

  return (
    <li className="flex items-start gap-4 px-5 py-4 text-[13px]">
      <span className="w-16 shrink-0">{item.severity && <SeverityDot severity={item.severity} />}</span>
      <span className="w-12 shrink-0 text-muted-foreground tabular-nums">{item.code ?? ""}</span>
      <div className="min-w-0 flex-1 space-y-1">
        <p className="[overflow-wrap:anywhere]">{item.title}</p>
        {item.description && (
          <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{item.description}</p>
        )}
        {item.rationale && (
          <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">Aanpak: {item.rationale}</p>
        )}
        {!item.checkable && (
          <p className="text-xs text-muted-foreground/80">
            Niet automatisch te controleren; vink af met &ldquo;Gedaan zonder controle&rdquo; in het menu ⋯.
          </p>
        )}
        <RefLink href={item.ref} />
        {item.verified === false && (
          <div className="pt-1">
            <NotLiveBox item={item} />
          </div>
        )}
        {confirm && (
          <div className="pt-2">
            <ConfirmBox
              kind={confirm}
              issue
              busy={busy !== null}
              onCancel={() => setConfirm(null)}
              onConfirm={(note) => {
                void run(confirm, note ? { note } : {}).then((ok) => {
                  if (ok) setConfirm(null)
                })
              }}
            />
          </div>
        )}
        <ErrorLine error={error} />
      </div>
      <div className="-mt-1.5 flex shrink-0 items-center gap-3">
        {origin && <span className="hidden text-xs text-muted-foreground sm:inline">{origin}</span>}
        <ActionMenu
          disabled={busy !== null || confirm !== null}
          className="w-56"
          items={[
            { label: "Gedaan zonder controle", onSelect: () => setConfirm("done") },
            { label: "Negeren", onSelect: () => setConfirm("reject") },
          ]}
        />
      </div>
    </li>
  )
}

/** Hoe een afgevinkt punt is afgerond (grijze regel in het logboek). */
function doneHow(item: ChangeItem): string[] {
  const issue = isIssueItem(item)
  const by = (prefix: string, name: string | null) => (name ? `${prefix} ${name}` : "")
  if (item.verified === true) {
    return issue
      ? [`Opgelost bij Controleer pagina${by(" ·", item.done_by)}`]
      : [`Goedgekeurd en doorgevoerd${by(" door", item.reviewed_by ?? item.done_by)}`]
  }
  if (item.verified === false) {
    const checked = shortDate(item.verify_detail?.checked_at)
    const message = item.verify_detail?.message || "niet teruggezien op de live pagina"
    const lines = [checked ? `Gecontroleerd ${checked}: ${message}` : `Gecontroleerd: ${message}`]
    if (item.reviewed_by) lines.push(`Goedgekeurd door ${item.reviewed_by}`)
    return lines
  }
  return [`Gedaan zonder controle${by(" ·", item.done_by)}`]
}

function DoneStatus({ verified }: { verified: boolean | null }) {
  return (
    <span className="inline-flex items-center gap-2 text-[13px] whitespace-nowrap">
      {verified === true ? <Dot tone="green" /> : verified === false ? <Dot tone="amber" /> : <HollowDot />}
      {verified === true ? "Live teruggezien" : verified === false ? "Niet teruggezien" : "Zonder controle"}
    </span>
  )
}

/** Regel in het logboek Gedaan: datum, onderwerp · titel, oud → nieuw, hoe het is gedaan en de status. */
export function DoneRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, run } = useChangeAction(customerId, item, onChanged)
  const newValue = item.approved_value ?? item.proposed_value
  const how = doneHow(item)

  return (
    <li className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-x-4 gap-y-2 px-5 py-4 text-[13px] sm:grid-cols-[4.5rem_minmax(0,1fr)_auto_auto]">
      <p className="text-muted-foreground">{shortDate(item.done_at) ?? "—"}</p>
      <div className="min-w-0 space-y-0.5">
        <p className="[overflow-wrap:anywhere]">
          {topicLabel(item.topic)} <span className="text-muted-foreground">·</span> {item.title}
        </p>
        {newValue && (
          <p className="flex flex-wrap items-baseline gap-x-2 text-xs [overflow-wrap:anywhere]">
            {item.current_value && (
              <>
                <span className="text-muted-foreground line-through">{item.current_value}</span>
                <span className="text-muted-foreground" aria-label="wordt">
                  →
                </span>
              </>
            )}
            <span className="min-w-0 whitespace-pre-wrap">{newValue}</span>
          </p>
        )}
        {item.note && <p className="text-xs">Notitie: {item.note}</p>}
        {how.map((line) => (
          <p key={line} className="text-xs text-muted-foreground">
            {line}
          </p>
        ))}
        <ErrorLine error={error} />
      </div>
      <div className="col-start-2 sm:col-start-auto">
        <DoneStatus verified={item.verified} />
      </div>
      <div className="col-start-3 row-start-1 -mt-1.5 sm:col-start-auto sm:row-start-auto">
        <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => void run("reopen")}>
          <Spinner show={busy !== null} /> Heropenen
        </Button>
      </div>
    </li>
  )
}

/** Afgewezen voorstel of genegeerd actiepunt: datum, doorgestreepte titel, reden en "Heropenen". */
export function RejectedRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, run } = useChangeAction(customerId, item, onChanged)
  const issue = isIssueItem(item)
  const when = shortDate(item.reviewed_at)
  const byLine = [
    item.reviewed_by ? `${issue ? "Genegeerd" : "Afgewezen"} door ${item.reviewed_by}${when ? ` op ${when}` : ""}` : null,
    item.note,
  ]
    .filter(Boolean)
    .join(" · ")

  return (
    <li className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-x-4 px-5 py-4 text-[13px]">
      <p className="text-muted-foreground">{when ?? "—"}</p>
      <div className="min-w-0 space-y-0.5">
        <p className="text-muted-foreground line-through [overflow-wrap:anywhere]">
          {topicLabel(item.topic)} · {item.title}
        </p>
        {issue
          ? item.description && <p className="text-xs [overflow-wrap:anywhere]">{item.description}</p>
          : item.proposed_value && (
              <p className="text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">Voorstel: {item.proposed_value}</p>
            )}
        {byLine && <p className="text-xs text-muted-foreground">{byLine}</p>}
        <ErrorLine error={error} />
      </div>
      <div className="-mt-1.5">
        <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => void run("reopen")}>
          <Spinner show={busy !== null} /> Heropenen
        </Button>
      </div>
    </li>
  )
}

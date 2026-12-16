"use client"

import { ArrowUpRight, Loader2 } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/livegang/changes/Checkbox"
import { applyButtonLabel, usePageActions, usePreview } from "@/components/livegang/changes/context"
import { StepLine } from "@/components/livegang/changes/StepLine"
import { ActionMenu, Dot, HollowDot, SeverityDot, type ActionMenuItem } from "@/components/livegang/scan/ui"
import {
  APPLY_VIA_LABELS,
  canApply,
  clientApproval,
  discardConcept,
  isIssueItem,
  originLine,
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

/** Inline editor van de tekst; opslaan = goedkeuren met deze tekst ("Aanpassen en goedkeuren"). */
function ValueEditor({
  topic,
  initial,
  approved,
  onSave,
  onDone,
}: {
  topic: Topic
  initial: string
  /** Al goedgekeurd: opslaan houdt het goedgekeurd, met de nieuwe tekst. */
  approved: boolean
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
        aria-label="Tekst aanpassen"
        className={cn(
          "block w-full resize-y rounded-lg border border-foreground bg-card px-3 py-2.5 text-[13px] leading-relaxed outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
          saving && "opacity-70"
        )}
      />
      <p className="text-xs text-muted-foreground">
        {size ? `${size} · ` : ""}
        {approved
          ? "Blijft goedgekeurd, met jouw tekst. Er gaat nog niets naar de site."
          : "Je tekst wordt goedgekeurd; daarna voer je hem door. Er gaat nog niets naar de site."}{" "}
        Esc annuleert, ⌘ + Enter slaat op.
      </p>
      {confirmCancel ? (
        <div className={cn(GREY_BOX, "space-y-1 px-4 py-3.5")}>
          <p className="text-[13px] font-semibold">Wijzigingen weggooien?</p>
          <p className="text-[13px] text-muted-foreground">Je aanpassing aan de tekst gaat verloren.</p>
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
          <Button size="sm" disabled={saving || !draft.trim()} onClick={() => void save()}>
            <Spinner show={saving} /> {approved ? "Tekst opslaan" : "Aanpassen en goedkeuren"}
          </Button>
          <Button size="sm" variant="outline" disabled={saving} onClick={cancel}>
            Annuleren
          </Button>
        </div>
      )}
    </div>
  )
}

type ConfirmKind = "done" | "reject" | "discard"

const CONFIRM_TEXT: Record<
  "done-proposal" | "done-issue" | "reject-proposal" | "reject-issue" | "discard",
  { title: string; text: string; button: string; note: string | null }
> = {
  "done-proposal": {
    title: "Doorgevoerd zonder te controleren?",
    text: "Het punt gaat naar Gedaan als “Doorgevoerd, niet gecontroleerd”. Het dashboard kijkt niet of de tekst live staat.",
    button: "Ja, markeer als doorgevoerd",
    note: "Notitie (optioneel)",
  },
  "done-issue": {
    title: "Opgelost zonder te controleren?",
    text: "Het actiepunt gaat naar Gedaan als “Doorgevoerd, niet gecontroleerd”. Het dashboard kijkt niet op de live pagina.",
    button: "Ja, markeer als opgelost",
    note: "Notitie (optioneel)",
  },
  "reject-proposal": {
    title: "Voorstel afwijzen?",
    text: "Het voorstel gaat naar Afgewezen en wordt niet doorgevoerd. Je kunt het daar heropenen.",
    button: "Afwijzen",
    note: "Reden (optioneel)",
  },
  "reject-issue": {
    title: "Actiepunt negeren?",
    text: "Het actiepunt gaat naar Afgewezen. Je kunt het daar heropenen.",
    button: "Negeren",
    note: "Reden (optioneel)",
  },
  discard: {
    title: "Concept weggooien?",
    text: "Het dashboard zet de oude teksten terug in het concept van deze pagina. De live pagina verandert niet.",
    button: "Ja, concept weggooien",
    note: null,
  },
}

function confirmCopy(kind: ConfirmKind, issue: boolean) {
  if (kind === "discard") return CONFIRM_TEXT.discard
  return CONFIRM_TEXT[`${kind}-${issue ? "issue" : "proposal"}`]
}

/** Grijze bevestiging in de rij, met optionele notitie (Doorgevoerd, niet controleren / Afwijzen / Negeren / Concept weggooien). */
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
  const copy = confirmCopy(kind, issue)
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
      {copy.note && (
        <input
          autoFocus
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={500}
          placeholder={copy.note}
          aria-label={copy.note}
          className="mt-2 h-9 w-full rounded-lg border bg-card px-3 text-[13px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
        />
      )}
      <div className="flex flex-wrap gap-2 pt-2">
        <Button size="sm" type="button" variant="outline" disabled={busy} onClick={onCancel}>
          Annuleren
        </Button>
        <Button size="sm" type="submit" disabled={busy} autoFocus={!copy.note}>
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

/** "Volgende stap: …" onder de knoppen. */
function NextStep({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-xs text-muted-foreground">
      <span className="font-medium text-foreground">Volgende stap:</span> {children}
    </p>
  )
}

/** Wat er na deze toestand moet gebeuren, in één zin. */
function proposalNextStep(item: ChangeItem, wordpressReady: boolean): string {
  const mode = item.apply?.mode ?? null
  const blocked = !!item.apply?.blocked_reason
  if (item.status === "open") {
    return mode && !blocked && wordpressReady
      ? "na goedkeuren zet je de tekst vanuit hier in WordPress (na je bevestiging) of zelf."
      : "na goedkeuren zet je de tekst zelf in WordPress. Er wordt niets naar de site geschreven."
  }
  if (item.applied?.concept) {
    return "bekijk de preview. Met Publiceren gaat de pagina live, met alle concepten erop tegelijk."
  }
  if (item.applied?.error) {
    return "probeer het opnieuw, of zet de tekst zelf in WordPress (Kopieer) en controleer daarna live."
  }
  if (item.verified === false) {
    return mode === "rankmath" && !blocked
      ? "staat de tekst al in WordPress? Leeg de cache en controleer opnieuw. Anders: zet hem live met ‘Zet live in WordPress’."
      : "staat de tekst al in WordPress? Leeg de cache en controleer opnieuw. Anders: plak de tekst (Kopieer) in WordPress."
  }
  if (mode === "rankmath" && !blocked) {
    const field = item.topic === "meta_description" ? "description" : "title"
    return `met ‘Zet live in WordPress’ schrijft het dashboard na je bevestiging de ${field} in Rank Math en controleert daarna de live pagina. Terugdraaien kan vanuit Gedaan.`
  }
  if (mode === "elementor" && !blocked) {
    return "het dashboard zet de tekst na je bevestiging als concept op de pagina (Elementor V4). Je bekijkt de preview en publiceert daarna."
  }
  return item.checkable
    ? "zet de tekst in WordPress (Kopieer) en klik daarna op ‘Zelf doorgevoerd – controleer live’."
    : "zet de tekst in WordPress en klik daarna op ‘Zelf doorgevoerd’."
}

function issueNextStep(item: ChangeItem): string {
  if (item.verified === false) {
    return "nog niet opgelost op de live pagina. Los het op in WordPress en kies opnieuw in ⋯ ‘Opgelost – controleer live’."
  }
  return item.checkable
    ? "los het op in WordPress en kies in ⋯ ‘Opgelost – controleer live’."
    : "los het op in WordPress en kies in ⋯ ‘Opgelost, niet controleren’."
}

type RowProps = { customerId: string; item: ChangeItem; onChanged: OnChanged }

/**
 * Eén open of goedgekeurd punt: een voorstel (Huidig / Voorstel / Waarom, met stappenlijn) of een
 * actiepunt uit een scan (ernst, code, titel, aanpak). Gebruik binnen een `<ul>`.
 */
export function ChangeRow(props: RowProps) {
  return isIssueItem(props.item) ? <IssueRow {...props} /> : <ProposalRow {...props} />
}

/** Voorstel, open of goedgekeurd: stappenlijn, herkomst, Huidig / Voorstel (of Goedgekeurd) / Waarom en knoppen. */
export function ProposalRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, setError, run } = useChangeAction(customerId, item, onChanged)
  const page = usePageActions()
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmKind | null>(null)
  const [discarding, setDiscarding] = useState(false)
  const approved = item.status === "goedgekeurd"
  const concept = approved && !!item.applied?.concept
  const shownValue = approved ? item.approved_value ?? item.proposed_value : item.proposed_value
  const checking = page?.checking ?? false
  const disabled = busy !== null || discarding
  const origin = originLine(item)
  const mode = item.apply?.mode ?? null
  const blockedReason = item.apply?.blocked_reason ?? null
  const showApply = approved && !concept && (!!mode || !!blockedReason)
  const applyReady = showApply && !!mode && !blockedReason && !!page
  const selectable = approved && canApply(item) && !!page
  const wordpressReady = !!page?.wordpress?.connected && !page.wordpress.problem

  const valueRow = (label: string, value: string | null, strong: boolean) => (
    <>
      <dt className={LABEL}>{label}</dt>
      <dd className={cn("min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]", strong ? "font-medium" : "text-foreground/80")}>
        {value}
      </dd>
      <dd className="text-right text-xs whitespace-nowrap text-muted-foreground">{sizeInfo(item.topic, value)}</dd>
    </>
  )

  async function discard() {
    if (!page) return
    setDiscarding(true)
    setError(null)
    try {
      await discardConcept(customerId, page.pageUrl)
      setConfirm(null)
      page.refresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setDiscarding(false)
    }
  }

  const menu: ActionMenuItem[] = [
    ...(item.checkable
      ? [
          {
            label: "Doorgevoerd, niet controleren",
            hint: "Naar Gedaan zonder live-controle",
            onSelect: () => setConfirm("done" as const),
          },
        ]
      : []),
    { label: "Tekst aanpassen", hint: "Blijft goedgekeurd, met jouw tekst", onSelect: () => setEditing(true) },
    { label: "Heropenen", hint: "Terug naar Beoordelen; de goedgekeurde tekst vervalt", onSelect: () => void run("reopen") },
  ]

  let buttons: React.ReactNode
  if (!approved) {
    buttons = (
      <>
        <Button size="sm" disabled={disabled} onClick={() => void run("approve")}>
          <Spinner show={busy === "approve"} /> Goedkeuren
        </Button>
        <Button size="sm" variant="outline" disabled={disabled} onClick={() => setEditing(true)}>
          Tekst aanpassen
        </Button>
        <Button size="sm" variant="outline" disabled={disabled} onClick={() => setConfirm("reject")}>
          Afwijzen
        </Button>
      </>
    )
  } else if (concept) {
    buttons = (
      <>
        <Button
          size="sm"
          disabled={disabled || !page}
          onClick={() => page?.startWrite({ kind: "publish", url: page.pageUrl, path: page.pagePath })}
        >
          Publiceren
        </Button>
        {page && <PreviewButton customerId={customerId} url={page.pageUrl} />}
        <Button size="sm" variant="outline" disabled={disabled || !page} onClick={() => setConfirm("discard")}>
          Concept weggooien
        </Button>
      </>
    )
  } else {
    const selfCheck = item.checkable ? (
      <Button
        size="sm"
        variant={showApply ? "outline" : "default"}
        disabled={disabled || checking || !page}
        onClick={() => page?.runCheck()}
      >
        <Spinner show={checking} />
        {checking ? "Controleren…" : item.verified === false ? "Opnieuw controleren" : "Zelf doorgevoerd – controleer live"}
      </Button>
    ) : (
      <Button size="sm" variant={showApply ? "outline" : "default"} disabled={disabled} onClick={() => setConfirm("done")}>
        Zelf doorgevoerd
      </Button>
    )
    buttons = (
      <>
        {showApply && (
          <Button
            size="sm"
            disabled={disabled || checking || !applyReady}
            title={blockedReason ?? undefined}
            onClick={() => page?.startWrite({ kind: "apply", items: [item], selectable: false })}
          >
            {item.applied?.error ? "Opnieuw proberen" : applyButtonLabel(mode ?? (LENGTH_TOPICS.has(item.topic) ? "rankmath" : "elementor"))}
          </Button>
        )}
        {selfCheck}
        <ActionMenu disabled={disabled || checking} className="w-72" items={menu} />
      </>
    )
  }

  return (
    <li className="space-y-2 px-5 py-4 text-[13px]">
      <div className="flex flex-wrap items-start gap-x-4 gap-y-1">
        {selectable && (
          <Checkbox
            className="mt-0.5"
            label={`${item.title} kiezen om door te voeren`}
            checked={page.selected.has(item.key)}
            onChange={() => page.toggle(item.key)}
          />
        )}
        <p className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">{item.title}</p>
        {editing ? (
          <span className="text-xs text-muted-foreground">Tekst aanpassen</span>
        ) : (
          <StepLine item={item} checking={checking} />
        )}
      </div>
      {origin && <p className="text-xs text-muted-foreground">{origin}</p>}

      <dl className="grid grid-cols-[5.5rem_minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-2">
        {item.current_value && valueRow("Huidig", item.current_value, false)}
        {editing ? (
          <>
            <dt className={LABEL}>{approved ? "Goedgekeurd" : "Voorstel"}</dt>
            <dd className="col-span-2 min-w-0">
              <ValueEditor
                topic={item.topic}
                initial={shownValue ?? ""}
                approved={approved}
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
            <dt className={LABEL}>AI-voorstel</dt>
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
          {approved && !concept && item.applied?.error && (
            <p role="alert" className="text-xs text-red-700 dark:text-red-400">
              Doorvoeren is mislukt: {item.applied.error}
            </p>
          )}
          {approved && !item.checkable && !concept && (
            <p className="text-xs text-muted-foreground">
              Niet automatisch te controleren: een lange tekst kan het dashboard niet betrouwbaar terugvinden.
            </p>
          )}
          {confirm ? (
            <ConfirmBox
              kind={confirm}
              issue={false}
              busy={busy !== null || discarding}
              onCancel={() => setConfirm(null)}
              onConfirm={(note) => {
                if (confirm === "discard") {
                  void discard()
                  return
                }
                void run(confirm, note ? { note } : {}).then((ok) => {
                  if (ok) setConfirm(null)
                })
              }}
            />
          ) : (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              {buttons}
              {shownValue && <CopyButton value={shownValue} onError={setError} />}
            </div>
          )}
          {showApply && blockedReason && !confirm && <p className="text-xs text-muted-foreground">{blockedReason}</p>}
          {!confirm && <NextStep>{proposalNextStep(item, wordpressReady)}</NextStep>}
          <ErrorLine error={error} />
        </div>
      )}
      {editing && <ErrorLine error={error} />}
    </li>
  )
}

/** "Preview bekijken ↗" (alleen lezen) met daarna de link "Open in Elementor". */
function PreviewButton({ customerId, url }: { customerId: string; url: string }) {
  const preview = usePreview(customerId, url)
  return (
    <>
      <Button size="sm" variant="outline" disabled={preview.busy} onClick={() => void preview.open()}>
        <Spinner show={preview.busy} /> Preview bekijken <ArrowUpRight aria-hidden="true" />
      </Button>
      {preview.editUrl && (
        <a
          href={preview.editUrl}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1 text-xs font-medium hover:underline"
        >
          Open in Elementor <ArrowUpRight className="size-3" aria-hidden="true" />
        </a>
      )}
      {preview.error && <span className="text-xs text-red-700 dark:text-red-400">{preview.error}</span>}
    </>
  )
}

/** Actiepunt uit een scan: ernst, code, titel en aanpak; menu ⋯ met Opgelost – controleer live, Opgelost, niet controleren en Negeren. */
export function IssueRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, run } = useChangeAction(customerId, item, onChanged)
  const page = usePageActions()
  const [confirm, setConfirm] = useState<"done" | "reject" | null>(null)
  const origin = sourceLabel(item)
  const checking = page?.checking ?? false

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
        <RefLink href={item.ref} />
        {item.verified === false && (
          <div className="pt-1">
            <NotLiveBox item={item} />
          </div>
        )}
        {confirm ? (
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
        ) : (
          <div className="pt-1">
            {checking && item.checkable ? (
              <p className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                <Loader2 className="size-3 animate-spin" aria-hidden="true" /> Controleren…
              </p>
            ) : (
              <NextStep>{issueNextStep(item)}</NextStep>
            )}
          </div>
        )}
        <ErrorLine error={error} />
      </div>
      <div className="-mt-1.5 flex shrink-0 items-center gap-3">
        {origin && <span className="hidden text-xs text-muted-foreground sm:inline">{origin}</span>}
        <ActionMenu
          disabled={busy !== null || confirm !== null || checking}
          className="w-72"
          items={[
            {
              label: "Opgelost – controleer live",
              hint: item.checkable
                ? "Controleert de pagina; staat het goed, dan naar Gedaan"
                : "Niet automatisch te controleren",
              disabled: !item.checkable || !page,
              onSelect: () => page?.runCheck(),
            },
            {
              label: "Opgelost, niet controleren",
              hint: "Naar Gedaan, met een notitie als je wilt",
              onSelect: () => setConfirm("done"),
            },
            { separator: true },
            { label: "Negeren", hint: "Naar Afgewezen, met een reden als je wilt", onSelect: () => setConfirm("reject") },
          ]}
        />
      </div>
    </li>
  )
}

/** Hoe een afgevinkt punt is afgerond (grijze regel in het logboek). */
function doneHow(item: ChangeItem): string[] {
  const issue = isIssueItem(item)
  const who = item.done_by ?? item.reviewed_by
  const tail = (parts: (string | null | undefined)[]) => parts.filter(Boolean).join(" · ")
  const client = clientApproval(item)
  const clientShort = client ? client.replace(/^akkoord klant via voorstel van/i, "akkoord klant").trim() : null

  if (item.applied?.via) {
    const via = APPLY_VIA_LABELS[item.applied.via] ?? "WordPress"
    const lead = item.verified === false ? `Doorgevoerd via ${via}` : `Live gezet via ${via}`
    const lines = [tail([lead, clientShort, item.applied.by ?? who])]
    if (item.verified === false) {
      const checked = shortDate(item.verify_detail?.checked_at)
      const message = item.verify_detail?.message || "niet teruggezien op de live pagina"
      lines.unshift(checked ? `Gecontroleerd ${checked}: ${message}` : `Gecontroleerd: ${message}`)
    }
    return lines
  }
  if (item.verified === true) {
    return issue
      ? [tail(["Opgelost · live gecontroleerd", who])]
      : [tail(["Doorgevoerd en live gecontroleerd", clientShort, who])]
  }
  if (item.verified === false) {
    const checked = shortDate(item.verify_detail?.checked_at)
    const message = item.verify_detail?.message || "niet teruggezien op de live pagina"
    const lines = [checked ? `Gecontroleerd ${checked}: ${message}` : `Gecontroleerd: ${message}`]
    if (item.reviewed_by) lines.push(`Goedgekeurd door ${item.reviewed_by}`)
    return lines
  }
  return [tail([issue ? "Opgelost zonder controle" : "Doorgevoerd zonder controle", who])]
}

function DoneStatus({ verified }: { verified: boolean | null }) {
  return (
    <span className="inline-flex items-center gap-2 text-[13px] whitespace-nowrap">
      {verified === true ? <Dot tone="green" /> : verified === false ? <Dot tone="amber" /> : <HollowDot />}
      {verified === true ? "Live gecontroleerd" : verified === false ? "Nog niet live" : "Doorgevoerd, niet gecontroleerd"}
    </span>
  )
}

/** Regel in het logboek Gedaan: datum, onderwerp · titel, oud → nieuw, hoe het is gedaan en de status. */
export function DoneRow({ customerId, item, onChanged }: RowProps) {
  const { busy, error, run } = useChangeAction(customerId, item, onChanged)
  const page = usePageActions()
  const newValue = item.approved_value ?? item.proposed_value
  const oldValue = item.applied?.previous_value ?? item.current_value
  const how = doneHow(item)
  const note = item.note && !clientApproval(item) ? item.note : null

  return (
    <li className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-x-4 gap-y-2 px-5 py-4 text-[13px] sm:grid-cols-[4.5rem_minmax(0,1fr)_auto_auto]">
      <p className="text-muted-foreground">{shortDate(item.done_at ?? item.applied?.at) ?? "—"}</p>
      <div className="min-w-0 space-y-0.5">
        <p className="[overflow-wrap:anywhere]">
          {topicLabel(item.topic)} <span className="text-muted-foreground">·</span> {item.title}
        </p>
        {newValue && (
          <p className="flex flex-wrap items-baseline gap-x-2 text-xs [overflow-wrap:anywhere]">
            {oldValue && (
              <>
                <span className="text-muted-foreground line-through">{oldValue}</span>
                <span className="text-muted-foreground" aria-label="wordt">
                  →
                </span>
              </>
            )}
            <span className="min-w-0 whitespace-pre-wrap">{newValue}</span>
          </p>
        )}
        {note && <p className="text-xs">Notitie: {note}</p>}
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
      <div className="col-start-3 row-start-1 -mt-1.5 flex flex-wrap justify-end gap-1 sm:col-start-auto sm:row-start-auto">
        {item.applied?.can_revert && page && (
          <Button
            size="sm"
            variant="ghost"
            disabled={busy !== null}
            onClick={() => page.startWrite({ kind: "revert", item })}
          >
            Terugdraaien
          </Button>
        )}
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

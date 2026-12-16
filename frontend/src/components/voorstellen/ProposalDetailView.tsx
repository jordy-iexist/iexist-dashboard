"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { useRouter } from "next/navigation"
import { Eye, EyeOff, Loader2, Plus, RefreshCw, RotateCcw, Share2, Trash2, Undo2 } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { selectClass } from "@/components/klanten/analyses/form-controls"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill, PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { ProposalPreview } from "@/components/voorstellen/client/ProposalPreview"
import type { FieldSaveState } from "@/components/voorstellen/EditableField"
import { ExtendDialog } from "@/components/voorstellen/ExtendDialog"
import { fieldKey, ItemHeader, pointFieldKey, ProposalEditor } from "@/components/voorstellen/ProposalEditor"
import { pointBusyId, ProposalResults } from "@/components/voorstellen/ProposalResults"
import { BackLink, ConfirmDialog, errorMessage, ProposalStatusPill } from "@/components/voorstellen/parts"
import { ClientLinkBox, SharePanel, useCopyLink } from "@/components/voorstellen/SharePanel"
import { usePolling } from "@/hooks/use-polling"
import {
  amsterdamIsoDate,
  currentRoundItems,
  deleteProposal,
  deleteProposalItem,
  deleteProposalWarning,
  extensionLabel,
  fetchProposal,
  formatProposalDate,
  isOpenExtension,
  itemCountText,
  ProposalError,
  proposalRound,
  proposalsHref,
  resolveProposalItem,
  resolveProposalPoint,
  rewriteProposal,
  rewriteProposalItem,
  setProposalShared,
  toPublicPreview,
  updateProposal,
  updateProposalItem,
  updateProposalItemPoints,
  withdrawExtension,
  WITHDRAW_EXTENSION_WARNING,
  type ProposalDetail,
  type ProposalItem,
  type ProposalItemField,
  type ProposalPointField,
} from "@/lib/proposals"
import { cn } from "@/lib/utils"

const POLL_INTERVAL_MS = 3000
/** Zo lang blijft "Bewaard" bij een veld staan. */
const SAVED_VISIBLE_MS = 2500

type LoadState = "loading" | "ready" | "not_found" | "error"
type Busy = "rewrite" | "share" | "unshare" | "delete" | "withdraw" | "reply_by"
type Confirm =
  | { kind: "rewrite" }
  | { kind: "delete" }
  | { kind: "withdraw" }
  | { kind: "unshare" }
  | { kind: "remove_item"; item: ProposalItem }

/**
 * Werkvoorraad › Voorstellen › één voorstel, per status:
 * - `writing`: Claude schrijft (elke 3 seconden ververst);
 * - `failed`: de fout, opnieuw proberen of verwijderen;
 * - `concept`: alle teksten bewerkbaar (opslaan per veld bij het verlaten), voorbeeld, delen;
 *   bij een paginakaart ook punten kiezen en één onderdeel opnieuw laten schrijven (dan is het
 *   voorstel weer even `writing`, met alleen dat onderdeel in de laadstand);
 * - `shared`: het deelpaneel en het voorbeeld alleen-lezen;
 * - `answered`: het resultatenoverzicht met het afhandelen van vragen, en "Punten toevoegen"
 *   (aanvulling: een nieuwe ronde met nieuwe punten en kansen, daarna weer schrijven en delen).
 *
 * Bij een aanvulling (ronde 2 of later) is alleen de huidige ronde te bewerken en heet
 * "Verwijderen" zolang de klant nog niet gereageerd heeft "Aanvulling intrekken".
 */
export function ProposalDetailView({ id }: { id: string }) {
  const router = useRouter()
  const [proposal, setProposal] = useState<ProposalDetail | null>(null)
  const [load, setLoad] = useState<LoadState>("loading")
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  const [busy, setBusy] = useState<Busy | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<Confirm | null>(null)
  const [shareOpen, setShareOpen] = useState(false)
  const [shareReplyBy, setShareReplyBy] = useState("")
  const [previewOpen, setPreviewOpen] = useState(false)
  const [extendOpen, setExtendOpen] = useState(false)
  const [replyByError, setReplyByError] = useState<string | null>(null)
  const [removingItemId, setRemovingItemId] = useState<string | null>(null)
  // Onderdeel-id, of `pointBusyId(onderdeel, punt)` bij een punt.
  const [resolvingId, setResolvingId] = useState<string | null>(null)
  // Onderdeel dat Claude opnieuw schrijft (na "Tekst opnieuw schrijven"); alleen in deze sessie
  // bekend. Na een herlaadactie tijdens het schrijven toont de pagina de gewone schrijfstand.
  const [rewritingItemId, setRewritingItemId] = useState<string | null>(null)
  const [rewriteBusyItemId, setRewriteBusyItemId] = useState<string | null>(null)
  // Gekozen punten die nog naar de server gaan, per onderdeel (direct zichtbaar bij het vinkje).
  const [pendingPoints, setPendingPoints] = useState<Record<string, string[] | undefined>>({})
  const { copied, copy } = useCopyLink()

  // Veldwijzigingen gaan in volgorde naar de server; per veld een zichtbare stand.
  const [fields, setFields] = useState<Record<string, FieldSaveState | undefined>>({})
  const [pendingSaves, setPendingSaves] = useState(0)
  const queueRef = useRef<Promise<void>>(Promise.resolve())

  useEffect(() => {
    const controller = new AbortController()
    fetchProposal(id, controller.signal)
      .then((next) => {
        setProposal(next)
        setLoad("ready")
        setLoadError(null)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof ProposalError && error.status === 404) {
          setLoad("not_found")
          return
        }
        setLoadError(errorMessage(error))
        setLoad("error")
      })
    return () => controller.abort()
  }, [id, attempt])

  const writing = proposal?.status === "writing"
  // Klaar met schrijven (of mislukt): het onderdeel is weer gewoon te bewerken.
  if (!writing && rewritingItemId !== null && proposal) setRewritingItemId(null)
  const { failing } = usePolling(
    async () => {
      setProposal(await fetchProposal(id))
    },
    writing,
    POLL_INTERVAL_MS
  )

  /** De echte stand ophalen (na een 409 of een mislukte actie). */
  const refresh = useCallback(async () => {
    const latest = await fetchProposal(id).catch(() => null)
    if (latest) setProposal(latest)
  }, [id])

  function failAction(error: unknown) {
    setActionError(errorMessage(error))
    if (error instanceof ProposalError && error.status === 409) void refresh()
  }

  function markField(key: string, state: FieldSaveState | undefined) {
    setFields((current) => ({ ...current, [key]: state }))
  }

  function queueSave(key: string, run: () => Promise<ProposalDetail>, settle?: () => void) {
    markField(key, { state: "saving" })
    setPendingSaves((count) => count + 1)
    setActionError(null)
    queueRef.current = queueRef.current.then(async () => {
      try {
        setProposal(await run())
        markField(key, { state: "saved" })
        window.setTimeout(() => {
          setFields((current) => (current[key]?.state === "saved" ? { ...current, [key]: undefined } : current))
        }, SAVED_VISIBLE_MS)
      } catch (error) {
        markField(key, { state: "error", message: errorMessage(error) })
        if (error instanceof ProposalError && error.status === 409) await refresh()
      } finally {
        settle?.()
        setPendingSaves((count) => count - 1)
      }
    })
  }

  function saveIntro(value: string) {
    queueSave(fieldKey(null, "intro"), () => updateProposal(id, { intro: value }))
  }

  function saveItem(itemId: string, field: ProposalItemField, value: string) {
    queueSave(fieldKey(itemId, field), () => updateProposalItem(id, itemId, { [field]: value }))
  }

  /** Keuze van punten (paginakaart): meteen zichtbaar, daarna in de wachtrij naar de server. */
  function savePoints(itemId: string, keys: string[]) {
    setPendingPoints((current) => ({ ...current, [itemId]: keys }))
    queueSave(
      fieldKey(itemId, "points"),
      () => updateProposalItemPoints(id, itemId, keys),
      // Alleen wissen als er intussen geen nieuwere keuze is gemaakt.
      () => setPendingPoints((current) => (current[itemId] === keys ? { ...current, [itemId]: undefined } : current))
    )
  }

  function savePoint(itemId: string, pointKey: string, field: ProposalPointField, value: string) {
    queueSave(pointFieldKey(itemId, pointKey, field), () =>
      updateProposalItem(id, itemId, { points: [{ key: pointKey, [field]: value }] })
    )
  }

  /** Alleen dit onderdeel opnieuw laten schrijven (na een gewijzigde keuze van punten). */
  async function rewriteItem(itemId: string) {
    setRewriteBusyItemId(itemId)
    setActionError(null)
    setInfo(null)
    try {
      await flushSaves()
      const next = await rewriteProposalItem(id, itemId)
      setFields((current) =>
        Object.fromEntries(Object.entries(current).filter(([key]) => !key.startsWith(`${itemId}:`)))
      )
      if (next.status === "writing") setRewritingItemId(itemId)
      setProposal(next)
      setPreviewOpen(false)
    } catch (error) {
      failAction(error)
    } finally {
      setRewriteBusyItemId(null)
    }
  }

  /** Wacht tot alle veldwijzigingen bij de server zijn (bijv. vóór delen of opnieuw schrijven). */
  async function flushSaves() {
    await queueRef.current
  }

  async function runAction(kind: Busy, action: () => Promise<void>) {
    setBusy(kind)
    setActionError(null)
    setInfo(null)
    try {
      await action()
    } catch (error) {
      failAction(error)
    } finally {
      setBusy(null)
    }
  }

  async function rewrite() {
    setConfirm(null)
    await runAction("rewrite", async () => {
      await flushSaves()
      setProposal(await rewriteProposal(id))
      setFields({})
      setPreviewOpen(false)
    })
  }

  async function share() {
    await runAction("share", async () => {
      await flushSaves()
      const next = await setProposalShared(id, true, shareReplyBy || null)
      setProposal(next)
      setShareOpen(false)
      setPreviewOpen(false)
      const ok = await copy(next.share_token)
      setInfo(
        ok
          ? "Het voorstel is gedeeld en de link staat op het klembord. Stuur hem zelf naar de klant."
          : "Het voorstel is gedeeld. Kopiëren naar het klembord lukte niet; kopieer de link hieronder."
      )
    })
  }

  async function unshare() {
    setConfirm(null)
    await runAction("unshare", async () => {
      setProposal(await setProposalShared(id, false))
      setPreviewOpen(false)
      setInfo("Delen is gestopt. De link werkt niet meer tot je opnieuw deelt; je kunt het voorstel weer bewerken.")
    })
  }

  async function remove() {
    const customerId = proposal?.customer_id ?? null
    setConfirm(null)
    await runAction("delete", async () => {
      await deleteProposal(id)
      router.push(proposalsHref(customerId))
    })
  }

  /** Aanvulling intrekken: terug naar de vorige ronde (beantwoord); het eerdere blijft staan. */
  async function withdraw() {
    setConfirm(null)
    await runAction("withdraw", async () => {
      await flushSaves()
      setProposal(await withdrawExtension(id))
      setFields({})
      setPendingPoints({})
      setPreviewOpen(false)
      setInfo("De aanvulling is ingetrokken. Het voorstel staat weer op de vorige reactie van de klant.")
    })
  }

  /** Na "Toevoegen en laten schrijven": de nieuwe ronde staat op `writing` (de pagina ververst zelf). */
  function extended(next: ProposalDetail) {
    setExtendOpen(false)
    setActionError(null)
    setInfo(null)
    setFields({})
    setPendingPoints({})
    setPreviewOpen(false)
    setProposal(next)
  }

  async function removeItem(item: ProposalItem) {
    setConfirm(null)
    setRemovingItemId(item.id)
    setActionError(null)
    setInfo(null)
    try {
      await flushSaves()
      setProposal(await deleteProposalItem(id, item.id))
      setInfo(`"${item.title}" is uit het voorstel gehaald; de kaart staat weer in Kans.`)
    } catch (error) {
      failAction(error)
    } finally {
      setRemovingItemId(null)
    }
  }

  async function changeReplyBy(date: string) {
    setReplyByError(null)
    setBusy("reply_by")
    try {
      setProposal(await updateProposal(id, { reply_by: date }))
    } catch (error) {
      setReplyByError(errorMessage(error))
      if (error instanceof ProposalError && error.status === 409) void refresh()
    } finally {
      setBusy(null)
    }
  }

  const resolve = useCallback(
    async (itemId: string, resolution: "akkoord" | "niet_akkoord", pointKey?: string) => {
      setResolvingId(pointKey ? pointBusyId(itemId, pointKey) : itemId)
      setActionError(null)
      try {
        setProposal(
          await (pointKey
            ? resolveProposalPoint(id, itemId, pointKey, resolution)
            : resolveProposalItem(id, itemId, resolution))
        )
      } catch (error) {
        setActionError(errorMessage(error))
        if (error instanceof ProposalError && error.status === 409) void refresh()
      } finally {
        setResolvingId(null)
      }
    },
    [id, refresh]
  )

  // --- Laden, niet gevonden, fout ----------------------------------------------------------

  if (load === "not_found") {
    return (
      <div className="space-y-4">
        <BackLink href={proposalsHref()}>Voorstellen</BackLink>
        <Notice tone="neutral">Dit voorstel bestaat niet (meer).</Notice>
      </div>
    )
  }

  if (load === "error" && !proposal) {
    return (
      <div className="space-y-4">
        <BackLink href={proposalsHref()}>Voorstellen</BackLink>
        <Notice
          tone="red"
          action={
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setLoad("loading")
                setAttempt((value) => value + 1)
              }}
            >
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          Het voorstel kon niet worden opgehaald: {loadError}
        </Notice>
      </div>
    )
  }

  if (!proposal) return <DetailSkeleton />

  const status = proposal.status
  const round = proposalRound(proposal)
  const extension = round > 1
  const openExtension = isOpenExtension(proposal)
  const sortedItems = [...proposal.items].sort((a, b) => a.position - b.position)
  // Bij een aanvulling gaan schrijven, mislukken en de telling alleen over de huidige ronde.
  const items = extension ? currentRoundItems(sortedItems) : sortedItems
  // Onderdelen met punten uit een eerdere ronde blijven in het voorstel (niet "Uit voorstel halen").
  const keptIds = new Set(
    sortedItems.filter((item) => item.points?.some((point) => point.locked)).map((item) => item.id)
  )
  const roundLabel = extensionLabel(proposal)
  const openQuestions = proposal.counts.open_questions
  const saving = pendingSaves > 0
  const actionsDisabled = busy !== null || removingItemId !== null || rewriteBusyItemId !== null
  const rewritingOne = status === "writing" && rewritingItemId !== null && items.some((item) => item.id === rewritingItemId)
  const createdOn = formatProposalDate(proposal.created_at)
  const shared = status === "shared"

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <BackLink href={proposalsHref(proposal.customer_id)}>
            Voorstellen <span aria-hidden="true">/</span> {proposal.customer_name}
          </BackLink>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-bold tracking-tight break-words sm:text-[28px]">
            Voorstel voor {proposal.customer_name}
            <ProposalStatusPill status={status} />
            {roundLabel && <Pill tone="blue">{roundLabel}</Pill>}
          </h1>
          <p className="text-[13px] text-muted-foreground">
            {itemCountText(proposal.counts.total || items.length)}
            {createdOn && ` · gemaakt op ${createdOn}`}
            {proposal.created_by_name && ` door ${proposal.created_by_name}`}
            {status === "answered" &&
              ` · beantwoord${proposal.submitted_name ? ` door ${proposal.submitted_name}` : ""}${
                proposal.submitted_at ? ` op ${formatShortDate(proposal.submitted_at) ?? ""}` : ""
              }`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {status === "failed" && (
            <Button onClick={() => void rewrite()} disabled={actionsDisabled}>
              {busy === "rewrite" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
              Opnieuw proberen
            </Button>
          )}
          {status === "answered" && (
            <span title={openQuestions > 0 ? "Handel eerst de vragen van de klant af." : undefined}>
              <Button
                className="font-semibold"
                onClick={() => {
                  setActionError(null)
                  setInfo(null)
                  setExtendOpen(true)
                }}
                disabled={actionsDisabled || openQuestions > 0}
              >
                <Plus aria-hidden="true" />
                Punten toevoegen
              </Button>
            </span>
          )}
          {status === "concept" && (
            <>
              <Button variant="outline" onClick={() => setConfirm({ kind: "rewrite" })} disabled={actionsDisabled}>
                {busy === "rewrite" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
                Opnieuw laten schrijven
              </Button>
              <Button variant="outline" onClick={() => setPreviewOpen((open) => !open)} aria-pressed={previewOpen}>
                {previewOpen ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
                {previewOpen ? "Bewerken" : "Voorbeeld"}
              </Button>
              <Button
                className="font-semibold"
                onClick={() => {
                  setShareReplyBy("")
                  setShareOpen(true)
                }}
                disabled={actionsDisabled}
              >
                <Share2 aria-hidden="true" />
                Delen
              </Button>
            </>
          )}
          {openExtension ? (
            <Button
              variant="ghost"
              className="text-red-700 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
              onClick={() => setConfirm({ kind: "withdraw" })}
              disabled={actionsDisabled}
            >
              {busy === "withdraw" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Undo2 aria-hidden="true" />}
              Aanvulling intrekken
            </Button>
          ) : (
            <Button
              variant="ghost"
              className="text-red-700 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
              onClick={() => setConfirm({ kind: "delete" })}
              disabled={actionsDisabled}
            >
              <Trash2 aria-hidden="true" />
              Verwijderen
            </Button>
          )}
        </div>
      </header>

      <div className="space-y-2 empty:hidden">
        {actionError && <Notice tone="red">{actionError}</Notice>}
        {info && <Notice tone="neutral">{info}</Notice>}
        <PollingFailedNotice failing={failing} />
        {status === "failed" && (
          <Notice tone="red">Het schrijven van het voorstel is mislukt: {proposal.error_message || "onbekende fout."}</Notice>
        )}
        {proposal.warning && status !== "failed" && status !== "writing" && (
          <Notice tone="amber">{proposal.warning}</Notice>
        )}
        {saving && (
          <p role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            Opslaan…
          </p>
        )}
      </div>

      {rewritingOne && rewritingItemId !== null && (
        <ProposalEditor
          proposal={proposal}
          fields={fields}
          removingItemId={null}
          writingItemId={rewritingItemId}
          onSaveIntro={saveIntro}
          onSaveItem={saveItem}
          onSavePoints={savePoints}
          onSavePoint={savePoint}
          onRewriteItem={(itemId) => void rewriteItem(itemId)}
          onRemoveItem={() => undefined}
        />
      )}

      {status === "writing" && !rewritingOne && (
        <div className="space-y-4">
          <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
            <span className="font-medium">
              {extension ? "Claude schrijft de aanvulling…" : "Claude schrijft het voorstel…"}
            </span>
            <span className="text-muted-foreground"> Dit duurt meestal minder dan een minuut; je kunt deze pagina open laten.</span>
          </Notice>
          <ItemTitleList items={items} dimmed />
        </div>
      )}

      {status === "failed" && (
        <ItemTitleList
          items={items}
          removingItemId={removingItemId}
          keptIds={keptIds}
          onRemove={(item) => setConfirm({ kind: "remove_item", item })}
        />
      )}

      {status === "concept" &&
        (previewOpen ? (
          <PreviewBlock proposal={proposal} />
        ) : (
          <ProposalEditor
            proposal={proposal}
            fields={fields}
            removingItemId={removingItemId}
            rewriteBusyItemId={rewriteBusyItemId}
            pendingPoints={pendingPoints}
            onSaveIntro={saveIntro}
            onSaveItem={saveItem}
            onSavePoints={savePoints}
            onSavePoint={savePoint}
            onRewriteItem={(itemId) => void rewriteItem(itemId)}
            onRemoveItem={(item) => setConfirm({ kind: "remove_item", item })}
          />
        ))}

      {shared && (
        <div className="space-y-6">
          <SharePanel
            proposal={proposal}
            copied={copied}
            savingReplyBy={busy === "reply_by"}
            replyByError={replyByError}
            busy={actionsDisabled}
            previewOpen={previewOpen}
            onCopy={() => void copy(proposal.share_token)}
            onReplyByChange={(date) => void changeReplyBy(date)}
            onUnshare={() => setConfirm({ kind: "unshare" })}
            onTogglePreview={() => setPreviewOpen((open) => !open)}
          />
          {previewOpen && <PreviewBlock proposal={proposal} />}
        </div>
      )}

      {!shared && (status === "answered" || extension) && proposal.share_token && (
        <ClientLinkBox
          token={proposal.share_token}
          copied={copied}
          onCopy={() => void copy(proposal.share_token)}
          note={
            status === "answered"
              ? "De klant leest hier zijn keuzes terug. Voeg je punten toe en deel je opnieuw, dan werkt dezelfde link voor de aanvulling."
              : "Dezelfde link als eerder. Hij werkt weer zodra je de aanvulling deelt; tot dan ziet de klant een melding dat de link niet actief is."
          }
        />
      )}

      {status === "answered" && (
        <ProposalResults
          proposal={proposal}
          busyId={resolvingId}
          onResolve={(itemId, resolution) => void resolve(itemId, resolution)}
          onResolvePoint={(itemId, pointKey, resolution) => void resolve(itemId, resolution, pointKey)}
        />
      )}

      <ShareDialog
        open={shareOpen}
        replyBy={shareReplyBy}
        busy={busy === "share"}
        error={busy === null && shareOpen ? actionError : null}
        onReplyByChange={setShareReplyBy}
        onOpenChange={(open) => {
          if (!open && busy !== "share") setShareOpen(false)
        }}
        onConfirm={() => void share()}
      />

      <ExtendDialog
        proposal={proposal}
        open={extendOpen}
        onOpenChange={setExtendOpen}
        onExtended={extended}
      />

      <ConfirmDialog
        open={confirm?.kind === "rewrite"}
        title={extension ? "Aanvulling opnieuw laten schrijven?" : "Voorstel opnieuw laten schrijven?"}
        description={
          extension
            ? "Claude schrijft de nieuwe punten en onderdelen opnieuw uit de kaarten zoals ze nu zijn. Wat eerder is afgesproken, blijft staan."
            : "Claude schrijft de inleiding en alle onderdelen opnieuw uit de kaarten zoals ze nu zijn."
        }
        warning="Wijzigingen die je zelf hebt gemaakt, gaan verloren."
        confirmLabel="Opnieuw laten schrijven"
        busy={busy === "rewrite"}
        onOpenChange={(open) => !open && setConfirm(null)}
        onConfirm={() => void rewrite()}
      />
      <ConfirmDialog
        open={confirm?.kind === "delete"}
        title="Voorstel verwijderen?"
        description={`Het voorstel wordt verwijderd. ${deleteProposalWarning(status)}`}
        confirmLabel="Verwijderen"
        destructive
        busy={busy === "delete"}
        onOpenChange={(open) => !open && busy !== "delete" && setConfirm(null)}
        onConfirm={() => void remove()}
      />
      <ConfirmDialog
        open={confirm?.kind === "withdraw"}
        title="Aanvulling intrekken?"
        description={WITHDRAW_EXTENSION_WARNING}
        confirmLabel="Aanvulling intrekken"
        destructive
        busy={busy === "withdraw"}
        onOpenChange={(open) => !open && busy !== "withdraw" && setConfirm(null)}
        onConfirm={() => void withdraw()}
      />
      <ConfirmDialog
        open={confirm?.kind === "unshare"}
        title="Delen stoppen?"
        description="De link werkt niet meer tot je opnieuw deelt. Daarna kun je het voorstel weer bewerken."
        warning="Keuzes die de klant al maakte, vervallen op de onderdelen die je daarna bewerkt."
        confirmLabel="Delen stoppen"
        busy={busy === "unshare"}
        onOpenChange={(open) => !open && setConfirm(null)}
        onConfirm={() => void unshare()}
      />
      <ConfirmDialog
        open={confirm?.kind === "remove_item"}
        title="Uit het voorstel halen?"
        description={
          confirm?.kind === "remove_item"
            ? `"${confirm.item.title}" gaat uit het voorstel. De kaart gaat terug naar Kans op de werkvoorraad.`
            : ""
        }
        confirmLabel="Uit voorstel halen"
        onOpenChange={(open) => !open && setConfirm(null)}
        onConfirm={() => {
          if (confirm?.kind === "remove_item") void removeItem(confirm.item)
        }}
      />
    </div>
  )
}

/** Alleen-lezen voorbeeld van de klantpagina (component van de klantweergave). */
function PreviewBlock({ proposal }: { proposal: ProposalDetail }) {
  return (
    <section aria-label="Voorbeeld van de klantpagina" className="space-y-2">
      <p className="text-[13px] text-muted-foreground">
        Voorbeeld: zo ziet de klant het voorstel. Knoppen werken hier niet; er wordt niets opgeslagen.
      </p>
      <ProposalPreview proposal={toPublicPreview(proposal)} />
    </section>
  )
}

/** Onderdelen als titels (tijdens het schrijven, of na een mislukte run met "Uit voorstel halen"). */
function ItemTitleList({
  items,
  dimmed = false,
  removingItemId = null,
  keptIds,
  onRemove,
}: {
  items: ProposalItem[]
  dimmed?: boolean
  removingItemId?: string | null
  /** Onderdelen die niet uit het voorstel kunnen (met punten uit een eerdere ronde). */
  keptIds?: ReadonlySet<string>
  onRemove?: (item: ProposalItem) => void
}) {
  return (
    <ol aria-busy={dimmed || undefined} className={cn("space-y-2", dimmed && "opacity-70")}>
      {items.map((item, index) => (
        <li key={item.id} className="space-y-1.5 rounded-xl border bg-card px-5 py-3">
          <ItemHeader
            item={item}
            index={index}
            canRemove={items.length > 1}
            removing={removingItemId === item.id}
            onRemove={onRemove && !keptIds?.has(item.id) ? () => onRemove(item) : undefined}
          />
          <p className="text-sm font-semibold break-words">{item.title}</p>
        </li>
      ))}
    </ol>
  )
}

/** Delen: optioneel een reactiedatum (leeg = 7 werkdagen); daarna wordt de link gekopieerd. */
function ShareDialog({
  open,
  replyBy,
  busy,
  error,
  onReplyByChange,
  onOpenChange,
  onConfirm,
}: {
  open: boolean
  replyBy: string
  busy: boolean
  error: string | null
  onReplyByChange: (value: string) => void
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Voorstel delen</DialogTitle>
          <DialogDescription>
            Je krijgt een link die je zelf naar de klant stuurt; de klant hoeft niet in te loggen. Zolang het voorstel
            gedeeld is, kun je de teksten niet bewerken.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <label htmlFor="voorstel-delen-datum" className="text-xs font-semibold text-muted-foreground">
            Reageren vóór
          </label>
          <input
            id="voorstel-delen-datum"
            type="date"
            className={cn(selectClass, "w-44")}
            value={replyBy}
            min={amsterdamIsoDate()}
            onChange={(event) => onReplyByChange(event.target.value)}
          />
          <p className="text-xs text-muted-foreground">Leeg laten: 7 werkdagen vanaf vandaag.</p>
        </div>
        {error && (
          <p role="alert" className="text-[13px] text-red-700 dark:text-red-300">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
            Annuleren
          </Button>
          <Button type="button" className="font-semibold" disabled={busy} onClick={onConfirm}>
            {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Share2 aria-hidden="true" />}
            Delen en link kopiëren
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function DetailSkeleton() {
  return (
    <div aria-busy="true" aria-label="Voorstel laden" className="space-y-6">
      <div className="space-y-2">
        <Skeleton className="h-3 w-40" />
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-4 w-56" />
      </div>
      {[0, 1, 2].map((row) => (
        <Skeleton key={row} className="h-40 w-full rounded-xl" />
      ))}
    </div>
  )
}

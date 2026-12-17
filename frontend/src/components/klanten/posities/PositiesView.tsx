"use client"

import Link from "next/link"
import { ExternalLink } from "lucide-react"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useState } from "react"

import { AddKeywordsDialog, type AddKeywordsPrefill } from "@/components/klanten/posities/AddKeywordsDialog"
import { GevolgdTab } from "@/components/klanten/posities/GevolgdTab"
import { plural } from "@/components/klanten/posities/parts"
import { VoorstellenTab } from "@/components/klanten/posities/VoorstellenTab"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { PanelTabs } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import {
  dismissSuggestions,
  fetchSuggestions,
  fetchTrackedKeywords,
  positionsHref,
  refreshSuggestions,
  needsPrtApproval,
  retryKeyword,
  type AddKeywordsResult,
  type PositionsTab,
  type Suggestion,
  type SuggestionsResponse,
  type Tracker,
  type TrackedKeywordsResponse,
} from "@/lib/positions"

const POLL_INTERVAL_MS = 3000

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

type DialogState = { open: boolean; key: number; prefill: AddKeywordsPrefill }

const EMPTY_PREFILL: AddKeywordsPrefill = { keywords: [], suggestions: [] }

/**
 * Posities van één klant (Figma P1–P5): tab Gevolgd (verloop en tabel) en tab Voorstellen (wat Claude
 * voorstelt om te volgen), plus het venster Zoekwoorden toevoegen. De tab staat in het adres
 * (`?tab=voorstellen`).
 */
export function PositiesView({
  customerId,
  customerName,
  domain,
  baseUrl,
  initialTab,
}: {
  customerId: string
  customerName: string
  domain: string
  baseUrl: string
  initialTab: PositionsTab
}) {
  const router = useRouter()
  const [tab, setTab] = useState<PositionsTab>(initialTab)
  const [list, setList] = useState<TrackedKeywordsResponse | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [listVersion, setListVersion] = useState(0)
  const [retrying, setRetrying] = useState<string | null>(null)
  // Opnieuw proberen van mislukte PRT-zoekwoorden: eerst akkoord voor de termen.
  const [confirmRetry, setConfirmRetry] = useState<{ ids: string[]; prt: string[] } | null>(null)
  const [suggestions, setSuggestions] = useState<SuggestionsResponse | null>(null)
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null)
  const [suggestionsAttempt, setSuggestionsAttempt] = useState(0)
  const [refreshingSuggestions, setRefreshingSuggestions] = useState(false)
  const [dismissing, setDismissing] = useState(false)
  const [dialog, setDialog] = useState<DialogState>({ open: false, key: 0, prefill: EMPTY_PREFILL })
  const [message, setMessage] = useState<{ tone: "neutral" | "amber" | "red"; text: string } | null>(null)

  // Zoekwoordenlijst (aantallen per tracker, PRT-quotum, in afwachting).
  useEffect(() => {
    let ignore = false
    fetchTrackedKeywords(customerId)
      .then((next) => {
        if (ignore) return
        setList(next)
        setListError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setListError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, listVersion])

  // Voorstellen: meteen ophalen (voor het getal op de tab).
  useEffect(() => {
    let ignore = false
    fetchSuggestions(customerId)
      .then((next) => {
        if (ignore) return
        setSuggestions(next)
        setSuggestionsError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setSuggestionsError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, suggestionsAttempt])

  const suggestionsRunning = suggestions?.state === "running"
  const { failing } = usePolling(
    async () => {
      setSuggestions(await fetchSuggestions(customerId))
    },
    suggestionsRunning,
    POLL_INTERVAL_MS
  )

  const reloadList = useCallback(() => setListVersion((value) => value + 1), [])

  function selectTab(next: PositionsTab) {
    setTab(next)
    router.replace(positionsHref(customerId, next), { scroll: false })
  }

  async function startSuggestions() {
    setRefreshingSuggestions(true)
    setMessage(null)
    try {
      setSuggestions(await refreshSuggestions(customerId))
    } catch (err) {
      setMessage({ tone: "red", text: `Vernieuwen lukte niet: ${errorMessage(err)}` })
    } finally {
      setRefreshingSuggestions(false)
    }
  }

  async function dismiss(ids: string[]) {
    setDismissing(true)
    setMessage(null)
    try {
      setSuggestions(await dismissSuggestions(customerId, ids))
      return true
    } catch (err) {
      setMessage({ tone: "red", text: `"Niet volgen" lukte niet: ${errorMessage(err)}` })
      return false
    } finally {
      setDismissing(false)
    }
  }

  function retry(ids: string[]) {
    // Een mislukt PRT-zoekwoord gaat opnieuw naar ProRankTracker en kost dan 1 term: eerst bevestigen.
    const prt = list?.prt_add_supported
      ? ids.filter((id) => list.keywords.some((k) => k.id === id && needsPrtApproval(k)))
      : []
    if (prt.length > 0) {
      setConfirmRetry({ ids, prt })
      return
    }
    void runRetry(ids, [])
  }

  async function runRetry(ids: string[], approvedPrt: string[]) {
    setConfirmRetry(null)
    setRetrying(ids.length === 1 ? ids[0] : "*")
    setMessage(null)
    try {
      for (const id of ids) {
        setList(await retryKeyword(customerId, id, approvedPrt.includes(id) ? 1 : undefined))
      }
    } catch (err) {
      setMessage({ tone: "red", text: `Opnieuw proberen lukte niet: ${errorMessage(err)}` })
    } finally {
      setRetrying(null)
    }
  }

  function openDialog(prefill: AddKeywordsPrefill) {
    setDialog((previous) => ({ open: true, key: previous.key + 1, prefill }))
  }

  function addFromSuggestions(items: Suggestion[]) {
    openDialog({
      keywords: items.map((s) => s.keyword),
      suggestions: items.map((s) => ({ id: s.id, keyword: s.keyword })),
    })
  }

  function addManual(prefill?: { keywords: string[]; tracker?: Tracker }) {
    openDialog({ keywords: prefill?.keywords ?? [], suggestions: [], tracker: prefill?.tracker })
  }

  function onAdded(result: AddKeywordsResult) {
    setList(result.list)
    setDialog((previous) => ({ ...previous, open: false }))
    const parts: string[] = []
    if (result.added.length > 0) parts.push(`${plural(result.added.length, "zoekwoord", "zoekwoorden")} toegevoegd`)
    if (result.skipped.length > 0) parts.push(`${result.skipped.length} overgeslagen`)
    const pending = result.list.keywords.filter(
      (k) => k.status === "pending" && result.added.some((a) => a.trim().toLowerCase() === k.keyword.trim().toLowerCase())
    ).length
    if (pending > 0) parts.push(`${pending} in afwachting tot ${pending === 1 ? "het" : "ze"} in ProRankTracker staat`)
    if (result.failed.length > 0) {
      setMessage({
        tone: "red",
        text: `${parts.length ? `${parts.join(" · ")}. ` : ""}Mislukt: ${result.failed
          .map((f) => `"${f.keyword}" (${f.error})`)
          .join(", ")}.`,
      })
    } else {
      setMessage({ tone: pending > 0 ? "amber" : "neutral", text: `${parts.join(" · ")}.` })
    }
    // Toegevoegde voorstellen verdwijnen uit de lijst.
    if (dialog.prefill.suggestions.length > 0) setSuggestionsAttempt((value) => value + 1)
  }

  const trackedCount = list ? list.by_tracker.prt + list.by_tracker.dataforseo + list.by_tracker.ahrefs : null
  const suggestionsCount = suggestions && suggestions.state !== "never" ? suggestions.counts.total : null

  return (
    <div className="space-y-6">
      <header className="min-w-0 space-y-1">
        <p className="text-[13px] text-muted-foreground">
          <Link href="/dashboard/klanten" className="hover:text-foreground">
            Klanten
          </Link>{" "}
          <span aria-hidden="true">/</span>{" "}
          <Link href={customerHref("home", customerId)} className="hover:text-foreground">
            {customerName}
          </Link>{" "}
          <span aria-hidden="true">/</span> Posities
        </p>
        <h1 className="text-2xl font-bold tracking-tight sm:text-[28px]">Posities</h1>
        <p className="text-[13px] text-muted-foreground">
          <a
            href={baseUrl}
            target="_blank"
            rel="noreferrer noopener"
            className="inline-flex items-center gap-1 underline-offset-4 hover:text-foreground hover:underline"
          >
            {domain}
            <ExternalLink className="size-3" aria-hidden="true" />
          </a>
        </p>
      </header>

      <PanelTabs
        tabs={[
          { key: "gevolgd", label: "Gevolgd", count: trackedCount ?? undefined },
          { key: "voorstellen", label: "Voorstellen", count: suggestionsCount ?? undefined },
        ]}
        active={tab}
        onSelect={(key) => selectTab(key as PositionsTab)}
      />

      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      {listError && !list && (
        <Notice tone="amber">
          De lijst met gevolgde zoekwoorden kon niet worden opgehaald ({listError}); aantallen per bron en zoekwoorden in
          afwachting ontbreken.
        </Notice>
      )}

      {tab === "gevolgd" ? (
        <GevolgdTab
          customerId={customerId}
          domain={domain}
          list={list}
          retrying={retrying}
          onRetry={retry}
          onAdd={addManual}
          onListStale={reloadList}
        />
      ) : (
        <VoorstellenTab
          data={suggestions}
          loadError={suggestionsError}
          refreshing={refreshingSuggestions}
          dismissing={dismissing}
          pollingFailed={failing}
          onRefresh={() => void startSuggestions()}
          onRetryLoad={() => setSuggestionsAttempt((value) => value + 1)}
          onAdd={addFromSuggestions}
          onDismiss={dismiss}
        />
      )}

      <Dialog open={confirmRetry !== null} onOpenChange={(open) => !open && setConfirmRetry(null)}>
        <DialogContent className="sm:max-w-[440px]">
          <DialogHeader>
            <DialogTitle>Opnieuw proberen?</DialogTitle>
            <DialogDescription>
              Opnieuw proberen gebruikt {plural(confirmRetry?.prt.length ?? 0, "term", "termen")} in ProRankTracker
              {list?.prt_quota.free != null ? ` (nog ${list.prt_quota.free.toLocaleString("nl-NL")} vrij)` : ""}.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmRetry(null)}>
              Annuleren
            </Button>
            <Button
              className="font-semibold"
              onClick={() => confirmRetry && void runRetry(confirmRetry.ids, confirmRetry.prt)}
            >
              Akkoord, opnieuw proberen
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {dialog.open && (
        <AddKeywordsDialog
          key={dialog.key}
          open={dialog.open}
          onOpenChange={(open) => setDialog((previous) => ({ ...previous, open }))}
          customerId={customerId}
          domain={domain}
          prefill={dialog.prefill}
          list={list}
          onAdded={onAdded}
        />
      )}
    </div>
  )
}

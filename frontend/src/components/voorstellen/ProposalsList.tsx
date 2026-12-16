"use client"

import { useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Loader2, RotateCcw, Trash2, Undo2 } from "lucide-react"

import { EmptyState } from "@/components/analytics/states"
import { selectClass } from "@/components/klanten/analyses/form-controls"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { BackLink, ConfirmDialog, errorMessage, ProposalStatusPill } from "@/components/voorstellen/parts"
import {
  countsText,
  deleteProposal,
  deleteProposalWarning,
  extensionLabel,
  formatProposalDate,
  isOpenExtension,
  listProposals,
  proposalHref,
  PROPOSALS_CUSTOMER_PARAM,
  progressText,
  withdrawExtension,
  WITHDRAW_EXTENSION_WARNING,
  type ProposalSummary,
} from "@/lib/proposals"
import { writeUrlParams } from "@/lib/url-state"
import { workBoardHref } from "@/lib/work-queue"
import { cn } from "@/lib/utils"

export type ProposalCustomerOption = { id: string; name: string }

const pillSelect = cn(selectClass, "h-8 w-auto max-w-[260px] rounded-full pr-8 text-sm")

/** Reacties van de klant: tellers na het antwoord, voortgang zolang het gedeeld is. */
function ReplyText({ proposal }: { proposal: ProposalSummary }) {
  if (proposal.status === "answered") {
    const text = countsText(proposal.counts)
    return (
      <span className="flex flex-col">
        <span>{text || "—"}</span>
        {proposal.counts.open_questions > 0 && (
          <span className="text-xs font-medium text-amber-700 dark:text-amber-300">
            {proposal.counts.open_questions === 1 ? "1 vraag nog af te handelen" : `${proposal.counts.open_questions} vragen nog af te handelen`}
          </span>
        )}
      </span>
    )
  }
  if (proposal.status === "shared") return <span>{progressText(proposal.counts)}</span>
  return <span className="text-muted-foreground">—</span>
}

function ReplyBy({ proposal }: { proposal: ProposalSummary }) {
  if (proposal.status === "answered") {
    const day = formatProposalDate(proposal.submitted_at)
    return <span className="text-muted-foreground">{day ? `Beantwoord ${day}` : "Beantwoord"}</span>
  }
  const day = formatProposalDate(proposal.reply_by)
  if (!day) return <span className="text-muted-foreground">—</span>
  if (proposal.overdue) {
    return <span className="font-medium text-red-700 dark:text-red-400">{day} · verstreken</span>
  }
  return <span>{day}</span>
}

/** De velden van de lijst uit een volledig voorstel (na "Aanvulling intrekken"). */
function toSummary(detail: ProposalSummary): ProposalSummary {
  return {
    id: detail.id,
    customer_id: detail.customer_id,
    customer_name: detail.customer_name,
    status: detail.status,
    reply_by: detail.reply_by,
    overdue: detail.overdue,
    shared_at: detail.shared_at,
    submitted_at: detail.submitted_at,
    created_by_name: detail.created_by_name,
    created_at: detail.created_at,
    counts: detail.counts,
    round: detail.round,
  }
}

/**
 * Werkvoorraad › Voorstellen: alle voorstellen (nieuwste eerst), te filteren op klant via `?klant=`.
 * De klantenlijst komt van de server; een klant zonder voorstellen staat er ook in.
 */
export function ProposalsList({ customers }: { customers: ProposalCustomerOption[] }) {
  const searchParams = useSearchParams()
  const customerId = searchParams.get(PROPOSALS_CUSTOMER_PARAM)?.trim() || null
  const [result, setResult] = useState<{ key: string; proposals: ProposalSummary[] } | null>(null)
  const [error, setError] = useState<{ key: string; message: string } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const key = `${customerId ?? ""}|${attempt}`
  // Verwijderen vanuit de lijst: eerst bevestigen, daarna de rij weghalen.
  const [deleteTarget, setDeleteTarget] = useState<ProposalSummary | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  async function removeProposal(target: ProposalSummary) {
    setDeleting(true)
    setDeleteError(null)
    try {
      if (isOpenExtension(target)) {
        // Een lopende aanvulling: alleen die intrekken; het voorstel blijft (weer beantwoord).
        const next = await withdrawExtension(target.id)
        setResult((current) =>
          current
            ? {
                ...current,
                proposals: current.proposals.map((proposal) =>
                  proposal.id === target.id ? toSummary(next) : proposal
                ),
              }
            : current
        )
        setDeleteTarget(null)
        return
      }
      await deleteProposal(target.id)
      setResult((current) =>
        current ? { ...current, proposals: current.proposals.filter((proposal) => proposal.id !== target.id) } : current
      )
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err))
      setDeleteTarget(null)
    } finally {
      setDeleting(false)
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    listProposals(customerId, controller.signal)
      .then((proposals) => setResult({ key, proposals }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError({ key, message: errorMessage(err) })
      })
    return () => controller.abort()
  }, [customerId, key])

  const customerName = useMemo(() => {
    if (!customerId) return null
    return (
      customers.find((customer) => customer.id === customerId)?.name ??
      result?.proposals.find((proposal) => proposal.customer_id === customerId)?.customer_name ??
      null
    )
  }, [customerId, customers, result])

  const loading = result?.key !== key && error?.key !== key
  const failed = error?.key === key ? error.message : null
  const proposals = result?.proposals ?? []
  const unknownCustomer = customerId !== null && !customers.some((customer) => customer.id === customerId)

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 max-w-3xl space-y-1">
          <BackLink href={workBoardHref({ customerId })}>Werkvoorraad</BackLink>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Voorstellen</h1>
          <p className="text-sm text-muted-foreground">
            Voorstellen die Claude schreef uit kansen op de werkvoorraad. Na het delen kiest de klant per onderdeel
            Akkoord, Niet akkoord of Vraag; de kaarten verschuiven daarna vanzelf.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Klant"
            className={pillSelect}
            value={customerId ?? ""}
            onChange={(event) =>
              writeUrlParams({ [PROPOSALS_CUSTOMER_PARAM]: event.target.value || null }, { syncRouter: true })
            }
          >
            <option value="">Alle klanten</option>
            {unknownCustomer && <option value={customerId}>{customerName ?? "Onbekende klant"}</option>}
            {customers.map((customer) => (
              <option key={customer.id} value={customer.id}>
                {customer.name}
              </option>
            ))}
          </select>
        </div>
      </header>

      {deleteError && <Notice tone="red">Het is niet gelukt: {deleteError}</Notice>}

      {failed ? (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De voorstellen konden niet worden opgehaald: {failed}
        </Notice>
      ) : loading && !result ? (
        <ProposalsListSkeleton />
      ) : proposals.length === 0 ? (
        <EmptyState>
          <p className="font-medium text-foreground">
            {customerName ? `Nog geen voorstellen voor ${customerName}` : "Nog geen voorstellen"}
          </p>
          <p className="mx-auto mt-1 max-w-xl">
            Maak een voorstel op de Werkvoorraad: klik op &ldquo;Voorstel maken&rdquo;, vink in de kolom Kans de kansen
            van één klant aan en klik onderaan op &ldquo;Voorstel maken&rdquo;. Claude schrijft het voorstel; daarna
            stel je het bij en deel je de link met de klant.
          </p>
          <Button asChild variant="outline" size="sm" className="mt-4">
            <Link href={workBoardHref({ customerId })}>Naar de Werkvoorraad</Link>
          </Button>
        </EmptyState>
      ) : (
        <div
          aria-busy={loading || undefined}
          className={cn("overflow-x-auto rounded-xl border bg-card transition-opacity", loading && "opacity-60")}
        >
          <table className="w-full min-w-[760px] text-sm">
            <thead>
              <tr className="border-b text-left text-xs font-semibold text-muted-foreground">
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Klant
                </th>
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Gemaakt
                </th>
                <th scope="col" className="px-4 py-2.5 text-right font-semibold">
                  Onderdelen
                </th>
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Status
                </th>
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Reacties
                </th>
                <th scope="col" className="px-4 py-2.5 font-semibold">
                  Reageren vóór
                </th>
                <th scope="col" className="w-12 px-2 py-2.5">
                  <span className="sr-only">Acties</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {proposals.map((proposal) => (
                <tr key={proposal.id} className="border-b align-top last:border-b-0 hover:bg-muted/40">
                  <td className="px-4 py-3">
                    <Link
                      href={proposalHref(proposal.id)}
                      className="rounded-sm font-semibold underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
                    >
                      {proposal.customer_name || "Onbekende klant"}
                    </Link>
                  </td>
                  <td className="px-4 py-3">
                    <span className="block">{formatProposalDate(proposal.created_at) || "—"}</span>
                    {proposal.created_by_name && (
                      <span className="block text-xs text-muted-foreground">door {proposal.created_by_name}</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{proposal.counts.total}</td>
                  <td className="px-4 py-3">
                    <span className="flex flex-wrap items-center gap-1.5">
                      <ProposalStatusPill status={proposal.status} />
                      {extensionLabel(proposal) && <Pill tone="blue">{extensionLabel(proposal)}</Pill>}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <ReplyText proposal={proposal} />
                  </td>
                  <td className="px-4 py-3">
                    <ReplyBy proposal={proposal} />
                  </td>
                  <td className="px-2 py-2 text-right">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="size-8 text-muted-foreground hover:text-red-700 dark:hover:text-red-400"
                      aria-label={`${isOpenExtension(proposal) ? "Aanvulling intrekken van het voorstel" : "Voorstel"} voor ${proposal.customer_name || "onbekende klant"} van ${formatProposalDate(proposal.created_at) || "onbekende datum"}${isOpenExtension(proposal) ? "" : " verwijderen"}`}
                      title={isOpenExtension(proposal) ? "Aanvulling intrekken" : "Voorstel verwijderen"}
                      disabled={deleting}
                      onClick={() => {
                        setDeleteError(null)
                        setDeleteTarget(proposal)
                      }}
                    >
                      {isOpenExtension(proposal) ? <Undo2 aria-hidden="true" /> : <Trash2 aria-hidden="true" />}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={deleteTarget !== null}
        title={deleteTarget && isOpenExtension(deleteTarget) ? "Aanvulling intrekken?" : "Voorstel verwijderen?"}
        description={
          deleteTarget
            ? isOpenExtension(deleteTarget)
              ? `De aanvulling op het voorstel voor ${deleteTarget.customer_name || "deze klant"} wordt ingetrokken. ${WITHDRAW_EXTENSION_WARNING}`
              : `Het voorstel voor ${deleteTarget.customer_name || "deze klant"} van ${formatProposalDate(deleteTarget.created_at) || "onbekende datum"} wordt verwijderd. ${deleteProposalWarning(deleteTarget.status)}`
            : ""
        }
        confirmLabel={deleteTarget && isOpenExtension(deleteTarget) ? "Aanvulling intrekken" : "Verwijderen"}
        destructive
        busy={deleting}
        onOpenChange={(open) => !open && !deleting && setDeleteTarget(null)}
        onConfirm={() => deleteTarget && void removeProposal(deleteTarget)}
      />

      {loading && result && (
        <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
          Bijwerken…
        </p>
      )}
    </div>
  )
}

export function ProposalsListSkeleton() {
  return (
    <div aria-busy="true" aria-label="Voorstellen laden" className="space-y-2 rounded-xl border bg-card p-4">
      {[0, 1, 2, 3].map((row) => (
        <Skeleton key={row} className="h-10 w-full" />
      ))}
    </div>
  )
}

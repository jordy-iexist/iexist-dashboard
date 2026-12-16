"use client"

import { FilePlus2, FileText, KanbanSquare, Loader2 } from "lucide-react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { ActionMenu, type ActionMenuItem } from "@/components/livegang/scan/ui"
import {
  addCardsToProposal,
  createProposal,
  extendProposal,
  extensionLabel,
  formatProposalDate,
  itemCountText,
  listProposals,
  PROPOSAL_STATUS_LABELS,
  proposalHref,
  proposalRound,
  ProposalError,
  type ProposalDetail,
  type ProposalSummary,
} from "@/lib/proposals"
import { fetchPageCard, STATUS_LABELS, workBoardHref, type PageCard } from "@/lib/work-queue"

/** Voorstellen waar de kaart nog bij kan (of die bij de klant liggen); writing/failed tellen niet mee. */
const OPEN_STATUSES = new Set<ProposalSummary["status"]>(["concept", "answered", "shared"])

type Loaded = { url: string; card: PageCard | null; proposals: ProposalSummary[] }

function proposalDate(proposal: ProposalSummary): string {
  return formatProposalDate(proposal.created_at) || "onbekende datum"
}

/**
 * Knoppen bij één pagina (Aanpassingen en de contentpagina in fase 3): de link naar de paginakaart in de
 * werkvoorraad, en vanuit Kans meteen een voorstel maken of de kaart aan een open voorstel toevoegen.
 * Zonder kaart (of als ophalen mislukt) toont het niets.
 */
export function PageProposalAction({ customerId, url }: { customerId: string; url: string }) {
  const router = useRouter()
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    Promise.all([
      fetchPageCard(customerId, url, signal),
      // Zonder lijst kan "Voorstel maken" nog steeds (dan altijd een nieuw voorstel).
      listProposals(customerId, signal).catch((): ProposalSummary[] => []),
    ])
      .then(([page, proposals]) => {
        if (!signal.aborted) setLoaded({ url, card: page.card, proposals })
      })
      .catch(() => {
        // Stil: de knoppen zijn een extraatje, de pagina zelf werkt zonder.
        if (!signal.aborted) setLoaded({ url, card: null, proposals: [] })
      })
    return () => controller.abort()
  }, [customerId, url, reloadKey])

  const card = loaded?.url === url ? loaded.card : null
  if (!card) return null

  const open = (loaded?.proposals ?? []).filter((proposal) => OPEN_STATUSES.has(proposal.status))

  async function run(action: () => Promise<ProposalDetail>) {
    setBusy(true)
    setError(null)
    try {
      const detail = await action()
      router.push(proposalHref(detail.id))
      // `busy` blijft aan tot de voorstelpagina er is.
    } catch (err) {
      setBusy(false)
      setError(err instanceof Error && err.message ? err.message : "Voorstel maken mislukt.")
      if (err instanceof ProposalError && err.status === 409) setReloadKey((key) => key + 1)
    }
  }

  const cardIds = [card.id]
  const createNew = () => void run(() => createProposal({ customer_id: customerId, card_ids: cardIds }))

  const menuItems: ActionMenuItem[] = [
    { label: "Nieuw voorstel", icon: <FilePlus2 aria-hidden="true" />, onSelect: createNew },
    { separator: true },
    ...open.map((proposal): ActionMenuItem => {
      const date = proposalDate(proposal)
      const items = itemCountText(proposal.counts.total)
      if (proposal.status === "concept") {
        return {
          label: `Toevoegen aan voorstel van ${date}`,
          hint: [extensionLabel(proposal) ?? PROPOSAL_STATUS_LABELS.concept, items].join(" · "),
          icon: <FileText aria-hidden="true" />,
          onSelect: () => void run(() => addCardsToProposal(proposal.id, cardIds)),
        }
      }
      if (proposal.status === "answered") {
        return {
          label: `Aanvullen: voorstel van ${date}`,
          hint: `${PROPOSAL_STATUS_LABELS.answered} · wordt aanvulling ${proposalRound(proposal) + 1}`,
          icon: <FileText aria-hidden="true" />,
          onSelect: () => void run(() => extendProposal(proposal.id, { points: {}, card_ids: cardIds })),
        }
      }
      return {
        label: `Voorstel van ${date}`,
        hint: `${PROPOSAL_STATUS_LABELS.shared} met de klant`,
        icon: <FileText aria-hidden="true" />,
        disabled: true,
        title: "Ligt bij de klant; aanvullen kan na hun reactie",
      }
    }),
  ]

  const canPropose = card.status === "kans" && !card.proposal

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="outline" asChild>
        <Link
          href={workBoardHref({ customerId, cardId: card.id })}
          title="Open de kaart van deze pagina in de werkvoorraad"
        >
          <KanbanSquare aria-hidden="true" />
          Werkvoorraad
          <span className="text-muted-foreground">· {STATUS_LABELS[card.status] ?? card.status}</span>
        </Link>
      </Button>
      {card.proposal && (
        <Button variant="outline" asChild>
          <Link href={proposalHref(card.proposal.id)} title="Open het voorstel waar deze pagina in zit">
            <FileText aria-hidden="true" />
            Naar voorstel
            <span className="text-muted-foreground">
              · {card.proposal.open_question ? "open vraag" : PROPOSAL_STATUS_LABELS[card.proposal.status]}
            </span>
          </Link>
        </Button>
      )}
      {canPropose &&
        (busy ? (
          <Button variant="outline" disabled>
            <Loader2 className="animate-spin" aria-hidden="true" />
            Voorstel wordt gemaakt…
          </Button>
        ) : open.length === 0 ? (
          <Button variant="outline" onClick={createNew} title="Maak een voorstel voor de klant met deze pagina">
            <FilePlus2 aria-hidden="true" />
            Voorstel maken
          </Button>
        ) : (
          <ActionMenu
            label={
              <>
                <FilePlus2 aria-hidden="true" />
                Voorstel maken
              </>
            }
            items={menuItems}
            className="w-80"
          />
        ))}
      {error && (
        <p role="alert" className="basis-full text-[13px] text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  )
}

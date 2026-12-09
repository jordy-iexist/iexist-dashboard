import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { unstable_noStore as noStore } from "next/cache"

import { ProposalClient } from "@/components/voorstellen/client/ProposalClient"
import { getBackendApiUrl } from "@/lib/backend-api"
import { type PublicProposal } from "@/lib/proposal-share"

type SharePageProps = {
  params: Promise<{ token: string }>
}

const TOKEN_PATTERN = /^[A-Za-z0-9_-]{20,64}$/

export const metadata: Metadata = {
  title: "Akkoord op aanpassingen",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
}

/**
 * Openbare klantpagina van een voorstel (zonder inloggen; `proxy.ts` raakt /share/* niet). De
 * backend geeft een 404 bij een onbekend token of een voorstel dat niet (meer) gedeeld is. Keuzes
 * en versturen lopen via de route zonder login `/api/proposal-share/{token}/...`.
 */
export default async function ProposalSharePage({ params }: SharePageProps) {
  noStore()

  const { token } = await params
  if (!TOKEN_PATTERN.test(token)) {
    notFound()
  }

  let proposal: PublicProposal | null = null
  try {
    const response = await fetch(`${getBackendApiUrl()}/api/proposal-share/${encodeURIComponent(token)}`, {
      cache: "no-store",
    })
    if (response.ok) {
      proposal = (await response.json().catch(() => null)) as PublicProposal | null
    }
  } catch {
    proposal = null
  }

  if (!proposal?.customer_name || !Array.isArray(proposal.items)) {
    notFound()
  }

  // Na verversen (bijv. na "al verstuurd") opnieuw opbouwen vanuit de nieuwe gegevens.
  return <ProposalClient key={`${proposal.state}-${proposal.submitted_at ?? ""}`} token={token} proposal={proposal} />
}

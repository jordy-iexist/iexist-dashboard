import { Suspense } from "react"

import { ProposalsList, ProposalsListSkeleton } from "@/components/voorstellen/ProposalsList"
import { fetchCustomerList } from "@/lib/customer-api"

export const metadata = {
  title: "Voorstellen",
}

export default async function VoorstellenPage() {
  // Klanten voor het filter; faalt nooit hard (dan een lege lijst en alleen "Alle klanten").
  const customers = (await fetchCustomerList())
    .map((customer) => ({ id: customer.id, name: customer.name }))
    .sort((a, b) => a.name.localeCompare(b.name, "nl"))
  return (
    // Suspense is nodig: de lijst leest `useSearchParams()`, anders breekt de productiebuild.
    <Suspense fallback={<ProposalsListSkeleton />}>
      <ProposalsList customers={customers} />
    </Suspense>
  )
}

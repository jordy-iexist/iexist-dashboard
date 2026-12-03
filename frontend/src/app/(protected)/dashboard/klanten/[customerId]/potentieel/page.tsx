import { PotentieelView } from "@/components/klanten/zoekwoorden/potentieel/PotentieelView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Omzetpotentieel",
}

type PotentieelPageProps = {
  params: Promise<{ customerId: string }>
}

/** Omzetpotentieel van één klant; de view haalt de gegevens zelf op. */
export default async function PotentieelPage({ params }: PotentieelPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <PotentieelView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
    />
  )
}

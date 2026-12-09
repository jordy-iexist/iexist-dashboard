import { ZoekwoordenOverzicht } from "@/components/klanten/zoekwoorden/overzicht/ZoekwoordenOverzicht"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Zoekwoorden",
}

type ZoekwoordenPageProps = {
  params: Promise<{ customerId: string }>
}

/** Zoekwoorden van één klant: de stappen als kaarten; het overzicht haalt de stand zelf op. */
export default async function ZoekwoordenPage({ params }: ZoekwoordenPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <ZoekwoordenOverzicht
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
    />
  )
}

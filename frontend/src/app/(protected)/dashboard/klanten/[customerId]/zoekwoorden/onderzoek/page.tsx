import { OnderzoekView } from "@/components/klanten/zoekwoorden/onderzoek/OnderzoekView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Zoekwoordonderzoek",
}

type OnderzoekPageProps = {
  params: Promise<{ customerId: string }>
}

/** Zoekwoorden › Zoekwoordonderzoek van één klant; de view haalt de gegevens zelf op (met polling). */
export default async function OnderzoekPage({ params }: OnderzoekPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <OnderzoekView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
    />
  )
}

import { KansenView } from "@/components/klanten/zoekwoorden/kansen/KansenView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Zoekwoordkansen",
}

type KansenPageProps = {
  params: Promise<{ customerId: string }>
}

/** Zoekwoorden › Zoekwoordkansen van één klant; de view haalt de gegevens zelf op (met polling). */
export default async function KansenPage({ params }: KansenPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <KansenView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
    />
  )
}

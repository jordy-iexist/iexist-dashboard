import { ThemakaartView } from "@/components/klanten/zoekwoorden/themakaart/ThemakaartView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Themakaart",
}

type ThemakaartPageProps = {
  params: Promise<{ customerId: string }>
}

/** Zoekwoorden › Themakaart van één klant; de view haalt de gegevens zelf op (met polling). */
export default async function ThemakaartPage({ params }: ThemakaartPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <ThemakaartView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
    />
  )
}

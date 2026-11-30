import { KlantversieView } from "@/components/klanten/zoekwoorden/onderzoek/klantversie/KlantversieView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Zoekwoordonderzoek – klantversie",
}

type KlantversiePageProps = {
  params: Promise<{ customerId: string }>
}

/** Zoekwoordonderzoek › Klantversie van één klant; de view haalt de gegevens zelf op (met polling). */
export default async function KlantversiePage({ params }: KlantversiePageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <KlantversieView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
    />
  )
}

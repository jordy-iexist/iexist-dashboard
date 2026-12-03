import { OfferteView } from "@/components/klanten/zoekwoorden/potentieel/OfferteView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Omzetpotentieel (offerte)",
}

type OffertePageProps = {
  params: Promise<{ customerId: string }>
}

/** Klantversie van het omzetpotentieel (PDF via "Opslaan als PDF"); de gegevens haalt de client op. */
export default async function OffertePage({ params }: OffertePageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return <OfferteView key={customer.id} customerId={customer.id} customerName={customer.name} domain={customer.domain} />
}

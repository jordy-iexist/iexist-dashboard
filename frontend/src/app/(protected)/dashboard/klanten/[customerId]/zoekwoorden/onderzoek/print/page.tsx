import { OnderzoekPrint } from "@/components/klanten/zoekwoorden/onderzoek/OnderzoekPrint"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Zoekwoordonderzoek (print)",
}

type OnderzoekPrintPageProps = {
  params: Promise<{ customerId: string }>
}

/** Printversie van het zoekwoordonderzoek (PDF via "Opslaan als PDF"); de gegevens haalt de client op. */
export default async function OnderzoekPrintPage({ params }: OnderzoekPrintPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return <OnderzoekPrint customerId={customer.id} customerName={customer.name} domain={customer.domain} />
}

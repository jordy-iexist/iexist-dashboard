import { WerkwijzeView } from "@/components/klanten/werkwijze/WerkwijzeView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Werkwijze",
}

type WerkwijzePageProps = {
  params: Promise<{ customerId: string }>
  searchParams: Promise<{ nieuw?: string | string[] }>
}

/** Werkwijze van één klant: de 6 fases met de stand; de pagina haalt de stand zelf op. */
export default async function WerkwijzePage({ params, searchParams }: WerkwijzePageProps) {
  const { customerId } = await params
  const { nieuw } = await searchParams
  const customer = await fetchCustomerDetail(customerId)

  return (
    <WerkwijzeView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
      isNew={nieuw === "1"}
    />
  )
}

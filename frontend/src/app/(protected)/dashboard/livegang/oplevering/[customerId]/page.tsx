import { GoLiveWorkspace } from "@/components/livegang/GoLiveWorkspace"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Livegang",
}

type LivegangOpleveringKlantPageProps = {
  params: Promise<{ customerId: string }>
}

export default async function LivegangOpleveringKlantPage({ params }: LivegangOpleveringKlantPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <GoLiveWorkspace
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
      baseUrl={customer.base_url}
    />
  )
}

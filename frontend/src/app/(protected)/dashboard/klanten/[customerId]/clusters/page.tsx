import { ClustersView } from "@/components/klanten/clusters/ClustersView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Clusters",
}

type ClustersPageProps = {
  params: Promise<{ customerId: string }>
}

/** Zoekwoordclusters & kannibalisatie van één klant; de view haalt de gegevens zelf op (met polling). */
export default async function ClustersPage({ params }: ClustersPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <ClustersView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
    />
  )
}

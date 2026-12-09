import { RunsView } from "@/components/klanten/monitoring/RunsView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Controles · Monitoring",
}

type MonitoringRunsPageProps = {
  params: Promise<{ customerId: string }>
}

/** Monitoring › Controles: alle controles van één klant; de view haalt de lijst zelf op. */
export default async function MonitoringRunsPage({ params }: MonitoringRunsPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <RunsView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
    />
  )
}

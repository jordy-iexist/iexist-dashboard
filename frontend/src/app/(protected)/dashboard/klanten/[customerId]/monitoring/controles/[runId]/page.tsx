import { RunDetailView } from "@/components/klanten/monitoring/RunDetailView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Controle · Monitoring",
}

type MonitoringRunPageProps = {
  params: Promise<{ customerId: string; runId: string }>
}

/** Eén controle van de monitoring: de top 10 per zoekwoord en de wijzigingen; de view haalt alles zelf op. */
export default async function MonitoringRunPage({ params }: MonitoringRunPageProps) {
  const { customerId, runId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <RunDetailView
      // Bij een andere klant of controle begint de staat opnieuw.
      key={`${customer.id}-${runId}`}
      customerId={customer.id}
      customerName={customer.name}
      runId={runId}
    />
  )
}

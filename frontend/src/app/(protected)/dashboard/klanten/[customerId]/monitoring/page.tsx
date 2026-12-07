import { MonitoringView } from "@/components/klanten/monitoring/MonitoringView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "Concurrentmonitoring",
}

type MonitoringPageProps = {
  params: Promise<{ customerId: string }>
}

/** Concurrentmonitoring van één klant; de view haalt de gegevens zelf op (met polling tijdens een run). */
export default async function MonitoringPage({ params }: MonitoringPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <MonitoringView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
    />
  )
}

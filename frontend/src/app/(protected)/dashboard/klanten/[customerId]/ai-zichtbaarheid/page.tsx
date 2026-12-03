import { AiZichtbaarheidView } from "@/components/klanten/ai-zichtbaarheid/AiZichtbaarheidView"
import { fetchCustomerDetail } from "@/lib/customer-api"

export const metadata = {
  title: "AI-zichtbaarheid",
}

type AiZichtbaarheidPageProps = {
  params: Promise<{ customerId: string }>
}

/** AI-zichtbaarheid van één klant; de view haalt de gegevens zelf op (met polling). */
export default async function AiZichtbaarheidPage({ params }: AiZichtbaarheidPageProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <AiZichtbaarheidView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
    />
  )
}

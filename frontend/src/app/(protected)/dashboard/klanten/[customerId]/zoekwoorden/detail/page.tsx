import { ZoekwoordDetailView } from "@/components/klanten/zoekwoorden/detail/ZoekwoordDetailView"
import { fetchCustomerDetail } from "@/lib/customer-api"
import { KEYWORD_PARAM } from "@/lib/keyword-detail"
import type { PageSearchParams } from "@/lib/search-params"

export const metadata = {
  title: "Zoekwoorddetail",
}

type ZoekwoordDetailPageProps = {
  params: Promise<{ customerId: string }>
  searchParams: Promise<PageSearchParams>
}

/**
 * Zoekwoorden › Zoekwoorddetail van één klant. `?zoekwoord=<tekst>` kiest het zoekwoord;
 * zonder zoekwoord toont het scherm een zoekveld en de eerder bekeken zoekwoorden.
 * De view haalt de gegevens zelf op (met polling).
 */
export default async function ZoekwoordDetailPage({ params, searchParams }: ZoekwoordDetailPageProps) {
  const [{ customerId }, query] = await Promise.all([params, searchParams])
  const customer = await fetchCustomerDetail(customerId)

  const raw = query[KEYWORD_PARAM]
  const keyword = (Array.isArray(raw) ? raw[0] : raw)?.trim() ?? ""

  return (
    <ZoekwoordDetailView
      // Bij een andere klant of een ander zoekwoord begint de staat opnieuw.
      key={`${customer.id}|${keyword}`}
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
      keyword={keyword}
    />
  )
}

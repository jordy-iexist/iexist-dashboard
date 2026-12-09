import { redirect } from "next/navigation"

import { customerHref } from "@/lib/active-customer"

type ZoekwoordenPageProps = {
  params: Promise<{ customerId: string }>
}

/** Oud adres: het overzicht met de stappen is opgegaan in Werkwijze, fase 3 Onderzoek. */
export default async function ZoekwoordenPage({ params }: ZoekwoordenPageProps) {
  const { customerId } = await params
  redirect(`${customerHref("werkwijze", customerId)}#onderzoek`)
}

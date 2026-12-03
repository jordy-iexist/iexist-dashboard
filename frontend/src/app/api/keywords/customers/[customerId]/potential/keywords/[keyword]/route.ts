import { NextRequest, NextResponse } from "next/server"

import { getAuthenticatedUserId, getBackendApiUrl, readBackendError } from "@/lib/backend-api"

type RouteContext = {
  params: Promise<{ customerId: string; keyword: string }>
}

const ID_PATTERN = /^[A-Za-z0-9_-]+$/
const KEYWORD_MAX_LENGTH = 500

/**
 * PATCH van doel/uren voor één zoekwoord (Zoekwoorden › Omzetpotentieel). Een eigen route
 * naast de algemene proxy `/api/keywords/[...path]`: die staat alleen letters, cijfers, `_` en
 * `-` toe in het pad, en een zoekwoord bevat spaties en andere tekens. Next geeft de parameter
 * gedecodeerd door; hier wordt hij weer gecodeerd voor de backend.
 */
export async function PATCH(request: NextRequest, context: RouteContext) {
  const userId = await getAuthenticatedUserId()
  if (!userId) {
    return NextResponse.json({ error: "Niet ingelogd." }, { status: 401 })
  }

  const { customerId, keyword } = await context.params
  const text = keyword?.trim() ?? ""
  if (!ID_PATTERN.test(customerId ?? "") || !text || text.length > KEYWORD_MAX_LENGTH) {
    return NextResponse.json({ error: "Ongeldig pad." }, { status: 400 })
  }

  const backendUrl = getBackendApiUrl()
  const target =
    `${backendUrl}/api/keywords/customers/${encodeURIComponent(customerId)}` +
    `/potential/keywords/${encodeURIComponent(keyword)}`

  try {
    const response = await fetch(target, {
      method: "PATCH",
      headers: { Authorization: userId, "Content-Type": "application/json" },
      body: await request.text(),
      cache: "no-store",
    })

    if (!response.ok) {
      const error = await readBackendError(response, "Verzoek aan de backend is mislukt.")
      return NextResponse.json({ error }, { status: response.status })
    }

    return NextResponse.json(await response.json())
  } catch (error) {
    const details = error instanceof Error ? error.message : "Backend verbinding mislukt."
    return NextResponse.json(
      { error: `Backend niet bereikbaar (${backendUrl}). Details: ${details}` },
      { status: 502 }
    )
  }
}

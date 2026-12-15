import { NextResponse } from "next/server"

import {
  getAuthenticatedUserId,
  getBackendApiUrl,
  readBackendError,
} from "@/lib/backend-api"

// GET /api/notifications zonder pad (de laatste meldingen + aantal ongelezen). Paden eronder,
// zoals POST /api/notifications/seen, lopen via `[...path]/route.ts`.
export async function GET() {
  const userId = await getAuthenticatedUserId()
  if (!userId) {
    return NextResponse.json({ error: "Niet ingelogd." }, { status: 401 })
  }

  const backendUrl = getBackendApiUrl()
  const target = `${backendUrl}/api/notifications`

  let response: Response
  try {
    response = await fetch(target, {
      method: "GET",
      headers: { Authorization: userId },
      cache: "no-store",
    })
  } catch (error) {
    const details = error instanceof Error ? error.message : "Backend verbinding mislukt."
    return NextResponse.json(
      { error: `Backend niet bereikbaar (${backendUrl}). Details: ${details}` },
      { status: 502 }
    )
  }

  if (!response.ok) {
    const error = await readBackendError(response, "Verzoek aan de backend is mislukt.")
    return NextResponse.json({ error }, { status: response.status })
  }

  try {
    return NextResponse.json(await response.json(), { status: response.status })
  } catch {
    return NextResponse.json({ error: "Ongeldig antwoord van de backend." }, { status: 502 })
  }
}

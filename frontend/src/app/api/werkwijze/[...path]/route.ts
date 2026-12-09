import { NextRequest, NextResponse } from "next/server"

import {
  getAuthenticatedUserId,
  getBackendApiUrl,
  readBackendError,
} from "@/lib/backend-api"

// Werkwijze: alleen lezen (de stand van de fases per klant), dus alleen GET.

type RouteContext = {
  params: Promise<{ path: string[] }>
}

const SEGMENT_PATTERN = /^[A-Za-z0-9_-]+$/

export async function GET(request: NextRequest, context: RouteContext) {
  const userId = await getAuthenticatedUserId()
  if (!userId) {
    return NextResponse.json({ error: "Niet ingelogd." }, { status: 401 })
  }

  const { path } = await context.params
  if (!path?.length || !path.every((segment) => SEGMENT_PATTERN.test(segment))) {
    return NextResponse.json({ error: "Ongeldig pad." }, { status: 400 })
  }

  const backendUrl = getBackendApiUrl()
  const search = request.nextUrl.search
  const target = `${backendUrl}/api/werkwijze/${path.join("/")}${search}`

  try {
    const response = await fetch(target, {
      method: "GET",
      headers: { Authorization: userId },
      cache: "no-store",
    })

    if (!response.ok) {
      const error = await readBackendError(response, "Verzoek aan de backend is mislukt.")
      return NextResponse.json({ error }, { status: response.status })
    }

    const payload = await response.json()
    return NextResponse.json(payload)
  } catch (error) {
    const details = error instanceof Error ? error.message : "Backend verbinding mislukt."
    return NextResponse.json(
      { error: `Backend niet bereikbaar (${backendUrl}). Details: ${details}` },
      { status: 502 }
    )
  }
}

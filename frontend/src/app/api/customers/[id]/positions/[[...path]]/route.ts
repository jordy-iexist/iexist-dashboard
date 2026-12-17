import { NextRequest, NextResponse } from "next/server"

import {
  getAuthenticatedUserId,
  getBackendApiUrl,
  readBackendError,
} from "@/lib/backend-api"

// Proxy voor het scherm Posities: `/api/customers/{id}/positions` en alles daaronder
// (refresh, backfill, keywords, keywords/preview, keywords/{kid}/retry, suggestions, …).
// De querystring (bijv. `?days=90`) gaat ongewijzigd mee.

type RouteContext = {
  params: Promise<{ id: string; path?: string[] }>
}

const SEGMENT_PATTERN = /^[A-Za-z0-9_-]+$/

async function proxy(request: NextRequest, context: RouteContext, method: string) {
  const userId = await getAuthenticatedUserId()
  if (!userId) {
    return NextResponse.json({ error: "Niet ingelogd." }, { status: 401 })
  }

  const { id, path = [] } = await context.params
  if (!id?.trim()) {
    return NextResponse.json({ error: "Klant id ontbreekt." }, { status: 400 })
  }
  if (!path.every((segment) => SEGMENT_PATTERN.test(segment))) {
    return NextResponse.json({ error: "Ongeldig pad." }, { status: 400 })
  }

  const backendUrl = getBackendApiUrl()
  const suffix = path.length ? `/${path.join("/")}` : ""
  const target = `${backendUrl}/api/customers/${encodeURIComponent(id)}/positions${suffix}${request.nextUrl.search}`

  const headers: Record<string, string> = { Authorization: userId }
  let body: string | undefined
  if (method === "POST" || method === "PATCH" || method === "PUT") {
    body = await request.text()
    headers["Content-Type"] = "application/json"
  }

  try {
    const response = await fetch(target, { method, headers, body, cache: "no-store" })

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

export async function GET(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "GET")
}

export async function POST(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "POST")
}

export async function DELETE(request: NextRequest, context: RouteContext) {
  return proxy(request, context, "DELETE")
}

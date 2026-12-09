// Ingelogde proxy naar `/api/proposals` in de backend, gedeeld door `route.ts` (lijst en
// aanmaken, zonder padsegment) en `[...path]/route.ts` (alles daaronder). Een catch-all heeft
// minstens één segment nodig; daarom twee routebestanden. Kopie van de proxy van de werkvoorraad.

import { NextRequest, NextResponse } from "next/server"

import {
  getAuthenticatedUserId,
  getBackendApiUrl,
  readBackendError,
} from "@/lib/backend-api"

const SEGMENT_PATTERN = /^[A-Za-z0-9_-]+$/

export async function forwardProposals(request: NextRequest, path: string[], method: string) {
  const userId = await getAuthenticatedUserId()
  if (!userId) {
    return NextResponse.json({ error: "Niet ingelogd." }, { status: 401 })
  }

  if (!path.every((segment) => SEGMENT_PATTERN.test(segment))) {
    return NextResponse.json({ error: "Ongeldig pad." }, { status: 400 })
  }

  const backendUrl = getBackendApiUrl()
  const search = request.nextUrl.search
  const suffix = path.length ? `/${path.join("/")}` : ""
  const target = `${backendUrl}/api/proposals${suffix}${search}`

  const headers: Record<string, string> = { Authorization: userId }
  let body: string | undefined
  if (method === "POST" || method === "PATCH") {
    body = await request.text()
    headers["Content-Type"] = "application/json"
  }

  let response: Response
  try {
    response = await fetch(target, { method, headers, body, cache: "no-store" })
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

  // Een leeg antwoord (204 of lege body) is een geslaagde actie, geen fout.
  const text = response.status === 204 ? "" : await response.text().catch(() => "")
  if (!text.trim()) {
    return NextResponse.json({ ok: true })
  }

  try {
    return NextResponse.json(JSON.parse(text), { status: response.status })
  } catch {
    return NextResponse.json({ error: "Ongeldig antwoord van de backend." }, { status: 502 })
  }
}

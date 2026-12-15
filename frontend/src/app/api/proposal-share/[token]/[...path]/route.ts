import { NextRequest, NextResponse } from "next/server"

import { getBackendApiUrl, readBackendError } from "@/lib/backend-api"

/**
 * Openbare route (zonder login) waarlangs de klantpagina van een voorstel keuzes opslaat en
 * verstuurt. Bewust geen loginsessie, geen `Authorization` en geen cookies naar de backend.
 * Alleen `PUT items/{id}`, `PUT items/{id}/points/{sleutel}` en `POST submit` gaan door; de rest
 * krijgt 404 of 405 zonder details.
 * Het lezen van het voorstel gebeurt server-side door de pagina zelf, niet via deze route.
 */

type RouteContext = {
  params: Promise<{ token: string; path: string[] }>
}

const TOKEN_PATTERN = /^[A-Za-z0-9_-]{20,64}$/
const ITEM_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
/** Sleutel van een punt (een hash; ruim genomen, zonder slash of andere bijzondere tekens). */
const POINT_KEY_PATTERN = /^[A-Za-z0-9_.:-]{1,128}$/
const MAX_BODY_BYTES = 8 * 1024

const NO_STORE = { "Cache-Control": "no-store" }

function fail(status: number, error: string) {
  return NextResponse.json({ error }, { status, headers: NO_STORE })
}

const notFound = () => fail(404, "Niet gevonden.")

/** Het backendpad bij een toegestane combinatie van methode en pad, anders null. */
function allowedPath(method: "PUT" | "POST", path: string[] | undefined): string | null {
  if (!path) return null
  if (method === "PUT" && path.length === 2 && path[0] === "items" && ITEM_ID_PATTERN.test(path[1])) {
    return `items/${path[1]}`
  }
  if (
    method === "PUT" &&
    path.length === 4 &&
    path[0] === "items" &&
    ITEM_ID_PATTERN.test(path[1]) &&
    path[2] === "points" &&
    POINT_KEY_PATTERN.test(path[3])
  ) {
    return `items/${path[1]}/points/${encodeURIComponent(path[3])}`
  }
  if (method === "POST" && path.length === 1 && path[0] === "submit") {
    return "submit"
  }
  return null
}

async function forward(request: NextRequest, context: RouteContext, method: "PUT" | "POST") {
  const { token, path } = await context.params
  if (!TOKEN_PATTERN.test(token)) return notFound()
  const backendPath = allowedPath(method, path)
  if (!backendPath) return notFound()

  const declared = Number(request.headers.get("content-length") ?? "0")
  if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) {
    return fail(413, "Dit bericht is te lang.")
  }

  const body = await request.text().catch(() => null)
  if (body === null) return fail(400, "Ongeldig verzoek.")
  if (new TextEncoder().encode(body).length > MAX_BODY_BYTES) {
    return fail(413, "Dit bericht is te lang.")
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(body)
  } catch {
    return fail(400, "Ongeldig verzoek.")
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return fail(400, "Ongeldig verzoek.")
  }

  const target = `${getBackendApiUrl()}/api/proposal-share/${token}/${backendPath}`

  let response: Response
  try {
    response = await fetch(target, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsed),
      cache: "no-store",
    })
  } catch {
    return fail(502, "De server is even niet bereikbaar. Probeer het later opnieuw.")
  }

  if (!response.ok) {
    const fallback = "Het verzoek is niet gelukt. Probeer het opnieuw."
    // Bij een serverfout geen backendtekst naar buiten: alleen de vaste zin.
    if (response.status >= 500) return fail(response.status, fallback)
    return fail(response.status, await readBackendError(response, fallback))
  }

  const text = await response.text().catch(() => "")
  try {
    return NextResponse.json(JSON.parse(text), { status: response.status, headers: NO_STORE })
  } catch {
    return fail(502, "Ongeldig antwoord van de server.")
  }
}

export async function PUT(request: NextRequest, context: RouteContext) {
  return forward(request, context, "PUT")
}

export async function POST(request: NextRequest, context: RouteContext) {
  return forward(request, context, "POST")
}

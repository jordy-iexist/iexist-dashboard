import { unstable_noStore as noStore } from "next/cache"

import { getBackendApiUrl, getBackendAuthorizationValue } from "@/lib/backend-api"
import type { GoogleUpdatesStatus } from "@/lib/google-updates"

/** Korte time-out: de zijbalk mag nooit op deze aanroep wachten. */
const STATUS_TIMEOUT_MS = 2000

// Loopt er nu een uitrol van een Google-update? Voor de stip in de zijbalk. Faalt nooit hard:
// zonder autorisatie, bij een HTTP-fout, een time-out of een onverwacht antwoord komt er
// `false` terug.
export async function fetchGoogleUpdateActive(): Promise<boolean> {
  noStore()

  try {
    const authorization = await getBackendAuthorizationValue()
    if (!authorization) {
      return false
    }

    const response = await fetch(`${getBackendApiUrl()}/api/google-updates/status`, {
      method: "GET",
      headers: {
        Authorization: authorization,
      },
      cache: "no-store",
      signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
    })

    if (!response.ok) {
      return false
    }

    const payload = (await response.json().catch(() => null)) as Partial<GoogleUpdatesStatus> | null
    return payload?.active === true
  } catch {
    return false
  }
}

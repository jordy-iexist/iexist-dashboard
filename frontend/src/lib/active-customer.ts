// Gedeelde helpers voor de actieve klant (een rij uit `customer_websites`).
// Vrij van React en `next/headers`, zodat server en client dit kunnen
// importeren. De server-only cookielezer staat in `active-customer.server.ts`.

import { isSeoGeoSlug, seoGeoSectionHref } from "@/lib/seo-geo-sections"
import { WORK_BOARD_URL, workBoardHref } from "@/lib/work-queue"

export const ACTIVE_CUSTOMER_COOKIE = "active_customer_id"
export const ACTIVE_CUSTOMER_STORAGE_KEY = "active_customer_id"

const COOKIE_MAX_AGE = 60 * 60 * 24 * 365

export type CustomerSection =
  | "home"
  | "werkwijze"
  | "profiel"
  | "analyses"
  | "contentBriefs"
  | "searchConsole"
  | "posities"
  | "clusters"
  | "potentieel"
  | "monitoring"
  | "monitoringRuns"
  | "maandrapport"
  | "zoekwoorden"
  | "zoekwoordConcurrenten"
  | "zoekwoordThemakaart"
  | "zoekwoordContentGap"
  | "zoekwoordKansen"
  | "zoekwoordDetail"
  | "zoekwoordOnderzoek"
  | "seoGeo"
  | "aiZichtbaarheid"
  | "oplevering"
  | "analytics"
  | "blogs"
  | "landingPages"

// Lege waarde en "none" (items zonder klant) tellen niet als klant.
function normalizeId(value: string | null | undefined): string | null {
  const id = value?.trim()
  if (!id || id === "none") return null
  return id
}

function segmentsOf(pathname: string): string[] {
  return pathname.split("/").filter(Boolean)
}

function decodeSegment(segment: string): string {
  try {
    return decodeURIComponent(segment)
  } catch {
    return segment
  }
}

const LIVEGANG_SUBSECTIONS = new Set(["seo-geo", "oplevering", "analytics"])

export function customerIdFromLocation(
  pathname: string,
  searchParams: { get(name: string): string | null }
): string | null {
  const [root, section, first, second] = segmentsOf(pathname)
  if (root !== "dashboard") return null

  if (section === "klanten") {
    if (!first || first === "nieuw") return null
    return normalizeId(decodeSegment(first))
  }

  if (section === "livegang") {
    if (first === "seo-geo" || first === "oplevering") {
      return second ? normalizeId(decodeSegment(second)) : null
    }
    if (first === "analytics") {
      return normalizeId(searchParams.get("klant"))
    }
    // Oud adres: /dashboard/livegang/{id}
    if (first && !LIVEGANG_SUBSECTIONS.has(first)) {
      return normalizeId(decodeSegment(first))
    }
    return null
  }

  // Alleen de lijstpagina's zelf, niet detail of upload.
  if ((section === "blogs" || section === "landing-pages") && !first) {
    return normalizeId(searchParams.get("customer_website_id"))
  }

  return null
}

export function customerHref(
  section: CustomerSection,
  customerId: string
): string {
  const id = encodeURIComponent(customerId)
  switch (section) {
    case "home":
      return `/dashboard/klanten/${id}`
    case "werkwijze":
      return `/dashboard/klanten/${id}/werkwijze`
    case "profiel":
      return `/dashboard/klanten/${id}/profiel`
    case "analyses":
      return `/dashboard/klanten/${id}/analyses`
    case "contentBriefs":
      return `/dashboard/klanten/${id}/content-briefs`
    case "searchConsole":
      return `/dashboard/klanten/${id}/search-console`
    case "posities":
      return `/dashboard/klanten/${id}/posities`
    case "clusters":
      return `/dashboard/klanten/${id}/clusters`
    case "potentieel":
      return `/dashboard/klanten/${id}/potentieel`
    case "monitoring":
      return `/dashboard/klanten/${id}/monitoring`
    case "monitoringRuns":
      return `/dashboard/klanten/${id}/monitoring/controles`
    case "maandrapport":
      return `/dashboard/klanten/${id}/maandrapport`
    case "zoekwoorden":
      return `/dashboard/klanten/${id}/zoekwoorden`
    case "zoekwoordConcurrenten":
      return `/dashboard/klanten/${id}/zoekwoorden/concurrenten`
    case "zoekwoordThemakaart":
      return `/dashboard/klanten/${id}/zoekwoorden/themakaart`
    case "zoekwoordContentGap":
      return `/dashboard/klanten/${id}/zoekwoorden/content-gap`
    case "zoekwoordKansen":
      return `/dashboard/klanten/${id}/zoekwoorden/kansen`
    case "zoekwoordDetail":
      return `/dashboard/klanten/${id}/zoekwoorden/detail`
    case "zoekwoordOnderzoek":
      return `/dashboard/klanten/${id}/zoekwoorden/onderzoek`
    case "seoGeo":
      return `/dashboard/livegang/seo-geo/${id}`
    case "aiZichtbaarheid":
      return `/dashboard/klanten/${id}/ai-zichtbaarheid`
    case "oplevering":
      return `/dashboard/livegang/oplevering/${id}`
    case "analytics":
      return `/dashboard/livegang/analytics?klant=${id}`
    case "blogs":
      return `/dashboard/blogs?customer_website_id=${id}`
    case "landingPages":
      return `/dashboard/landing-pages?customer_website_id=${id}`
  }
}

// Het onderdeel met een klantversie waar dit pad onder valt, of null.
export function sectionFromPathname(pathname: string): CustomerSection | null {
  const [root, section, first, second, third, fourth] = segmentsOf(pathname)
  if (root !== "dashboard") return null

  if (section === "klanten") {
    if (!first || first === "nieuw") return null
    // Werkwijze (de fases en de volgende stap); klant wisselen blijft op Werkwijze.
    if (second === "werkwijze") return "werkwijze"
    // Content briefs: het overzicht, en de brief zelf (die onder een analyse hangt).
    if (second === "content-briefs") return "contentBriefs"
    if (second === "analyses" && fourth === "brief") return "contentBriefs"
    // Search Console-inzichten; klant wisselen blijft op dit scherm.
    if (second === "search-console") return "searchConsole"
    // Posities (Gevolgd en Voorstellen); klant wisselen blijft op dit scherm.
    if (second === "posities") return "posities"
    // Zoekwoordclusters; klant wisselen blijft op dit scherm (het gekozen cluster vervalt).
    if (second === "clusters") return "clusters"
    // Omzetpotentieel (ook de offerteversie); klant wisselen blijft op het scherm zelf.
    if (second === "potentieel") return "potentieel"
    // Concurrentmonitoring; klant wisselen blijft op dit scherm (de gekozen wijziging vervalt).
    // Controles: de lijst en het detail van één controle; klant wisselen gaat naar de lijst
    // Controles van de nieuwe klant (een controle hoort bij één klant).
    if (second === "monitoring") return third === "controles" ? "monitoringRuns" : "monitoring"
    // Maandrapport; klant wisselen blijft op dit scherm (de gekozen maand vervalt).
    if (second === "maandrapport") return "maandrapport"
    // AI-zichtbaarheid; klant wisselen blijft op dit scherm.
    if (second === "ai-zichtbaarheid") return "aiZichtbaarheid"
    // Klantprofiel (het oude adres /bewerken stuurt door); klant wisselen blijft op het profiel.
    if (second === "profiel" || second === "bewerken") return "profiel"
    // Zoekwoorden: het oude overzicht (leeg subpad, stuurt door naar Werkwijze) en elk scherm (Concurrenten,
    // Themakaart, Content gap, Zoekwoordkansen, Zoekwoorddetail, Zoekwoordonderzoek) is een eigen
    // onderdeel; klant wisselen blijft op hetzelfde scherm (bij Zoekwoorddetail zonder zoekwoord, dus
    // op het zoekveld; vanaf de printpagina van het onderzoek). Een onbekend subpad telt als
    // Concurrenten.
    if (second === "zoekwoorden") {
      if (!third) return "zoekwoorden"
      if (third === "themakaart") return "zoekwoordThemakaart"
      if (third === "content-gap") return "zoekwoordContentGap"
      if (third === "kansen") return "zoekwoordKansen"
      if (third === "detail") return "zoekwoordDetail"
      if (third === "onderzoek") return "zoekwoordOnderzoek"
      return "zoekwoordConcurrenten"
    }
    // Top 10-analyse (lijst, wizard en resultaat); klant wisselen gaat naar de lijst.
    return second === "analyses" ? "analyses" : "home"
  }
  if (section === "livegang") {
    if (first === "seo-geo") return "seoGeo"
    if (first === "oplevering") return "oplevering"
    if (first === "analytics") return "analytics"
    // Oud adres /dashboard/livegang/{id} stuurt door naar de SEO/GEO-scan.
    if (first) return "seoGeo"
    return null
  }
  if (section === "blogs" && !first) return "blogs"
  if (section === "landing-pages" && !first) return "landingPages"
  return null
}

// Adres van hetzelfde onderdeel voor een andere klant; anders de klantpagina.
export function switchHref(pathname: string, newCustomerId: string): string {
  const [root, section, first, second, third, ...rest] = segmentsOf(pathname)

  if (root === "dashboard") {
    // Werkvoorraad (bureaubreed): op het bord blijven, gefilterd op de nieuwe klant.
    if (`/${root}/${section ?? ""}` === WORK_BOARD_URL) {
      return workBoardHref({ customerId: newCustomerId })
    }
    // Subpagina van de SEO/GEO-scan: dezelfde subpagina van de nieuwe klant.
    // Het basisadres en de printpagina gaan zoals de rest naar het basisadres.
    if (
      section === "livegang" &&
      first === "seo-geo" &&
      second &&
      isSeoGeoSlug(third) &&
      rest.length === 0
    ) {
      return seoGeoSectionHref(newCustomerId, third)
    }
    // Analytics-subpagina's (rapporten, vergelijken) houden hun eigen subpad.
    if (section === "livegang" && first === "analytics" && second) {
      const path = `/${segmentsOf(pathname).join("/")}`
      return `${path}?klant=${encodeURIComponent(newCustomerId)}`
    }
    // Losse blog/landingspagina of upload: terug naar de lijst van de nieuwe klant.
    if (section === "blogs" && first) {
      return customerHref("blogs", newCustomerId)
    }
    if (section === "landing-pages" && first) {
      return customerHref("landingPages", newCustomerId)
    }
  }

  return customerHref(sectionFromPathname(pathname) ?? "home", newCustomerId)
}

// Event binnen het tabblad, zodat lezers van sessionStorage een wijziging zien
// (het `storage`-event vuurt alleen in andere tabbladen).
const ACTIVE_CUSTOMER_EVENT = "active-customer-change"

// Alleen in de browser: onthoud de klant voor dit tabblad en als laatst gekozen.
export function persistActiveCustomer(customerId: string): void {
  let changed = false
  try {
    const previous = window.sessionStorage.getItem(ACTIVE_CUSTOMER_STORAGE_KEY)
    if (previous !== customerId) {
      window.sessionStorage.setItem(ACTIVE_CUSTOMER_STORAGE_KEY, customerId)
      changed = true
    }
  } catch {
    // sessionStorage kan geblokkeerd zijn; de cookie volstaat dan
  }
  writeActiveCustomerCookie(customerId)
  if (changed) {
    window.dispatchEvent(new Event(ACTIVE_CUSTOMER_EVENT))
  }
}

// Alleen in de browser: luister naar wijzigingen van de tabblad-klant
// (bedoeld voor `useSyncExternalStore`).
export function subscribeTabCustomer(onChange: () => void): () => void {
  window.addEventListener(ACTIVE_CUSTOMER_EVENT, onChange)
  return () => window.removeEventListener(ACTIVE_CUSTOMER_EVENT, onChange)
}

// Alleen in de browser: zet de cookie (laatst gekozen klant, voor de server).
export function writeActiveCustomerCookie(customerId: string): void {
  try {
    document.cookie = `${ACTIVE_CUSTOMER_COOKIE}=${encodeURIComponent(
      customerId
    )}; path=/; max-age=${COOKIE_MAX_AGE}; SameSite=Lax`
  } catch {
    // geen document (server) of cookies geblokkeerd
  }
}

// Alleen in de browser: de klant van dit tabblad uit sessionStorage.
export function readTabCustomerId(): string | null {
  try {
    return normalizeId(
      window.sessionStorage.getItem(ACTIVE_CUSTOMER_STORAGE_KEY)
    )
  } catch {
    return null
  }
}

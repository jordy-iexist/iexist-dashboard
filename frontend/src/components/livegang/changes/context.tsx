"use client"

import { createContext, useContext, useState } from "react"

import { previewPage, type ApplyMode, type ChangeItem, type WordPressInfo } from "@/lib/site-changes"

/**
 * Wat een schrijfactie wil doen. Elke flow begint met een `prepare`-route (alleen lezen) en schrijft
 * pas na "Ja, …" in het venster; zie `ApplyDialog`.
 */
export type WriteFlow =
  /** Venster "Doorvoeren op de site": eerst punten kiezen over alle pagina's. */
  | { kind: "choose" }
  /** Eén punt (knop in de rij) of meerdere (bulkbalk, venster). `selectable`: punten nog uit te vinken. */
  | { kind: "apply"; items: ChangeItem[]; selectable: boolean }
  /** Alle concepten op een pagina publiceren. */
  | { kind: "publish"; url: string; path?: string | null }
  /** Een doorgevoerd punt terugdraaien naar de tekst die er eerst stond. */
  | { kind: "revert"; item: ChangeItem }

/** Acties op paginaniveau die de rijen nodig hebben. */
export type PageActions = {
  customerId: string
  pageUrl: string
  pagePath: string
  wordpress: WordPressInfo | null
  /** Paginacontrole loopt (Controleer pagina / Zelf doorgevoerd – controleer live). */
  checking: boolean
  runCheck: () => void
  startWrite: (flow: WriteFlow) => void
  /** Pagina en tellers opnieuw ophalen (na Concept weggooien). */
  refresh: () => void
  /** Vinkjes voor de bulkbalk. */
  selected: ReadonlySet<string>
  toggle: (key: string) => void
}

const PageActionsContext = createContext<PageActions | null>(null)

export const PageActionsProvider = PageActionsContext.Provider

export function usePageActions() {
  return useContext(PageActionsContext)
}

export function applyButtonLabel(mode: ApplyMode | null | undefined) {
  return mode === "elementor" ? "Als concept in WordPress" : "Zet live in WordPress"
}

/**
 * "Preview bekijken ↗": haalt de previewlink van het concept op (alleen lezen) en opent die in een
 * nieuw tabblad. Het tabblad gaat direct open (anders blokkeert de browser het) en krijgt daarna de link.
 */
export function usePreview(customerId: string, url: string) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [editUrl, setEditUrl] = useState<string | null>(null)

  async function open() {
    setBusy(true)
    setError(null)
    const tab = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null
    try {
      const result = await previewPage(customerId, url)
      setEditUrl(result.edit_url)
      if (!result.preview_url) throw new Error("WordPress gaf geen previewlink terug.")
      if (tab) {
        tab.opener = null
        tab.location.href = result.preview_url
      } else {
        window.open(result.preview_url, "_blank", "noopener,noreferrer")
      }
    } catch (err) {
      tab?.close()
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return { open, busy, error, editUrl }
}

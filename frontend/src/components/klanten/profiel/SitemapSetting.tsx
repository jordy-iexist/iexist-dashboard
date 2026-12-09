"use client"

import { ListTree, Loader2 } from "lucide-react"
import { useRouter } from "next/navigation"
import { useState } from "react"

import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

const HELP =
  "Wordt alleen gebruikt als de scan zelf geen sitemap vindt (robots.txt, /sitemap.xml, /sitemap_index.xml, /wp-sitemap.xml)."

/**
 * Handmatige sitemap-URL van de klant (`customer_websites.sitemap_url`), in de stijl van
 * `SearchConsoleSetting`. Geen koppeling maar een terugval: de scans gebruiken hem alleen
 * als ze via robots.txt en de standaardadressen niets vinden. Opslaan via PATCH
 * /api/customers/{id}; leeg opslaan of "Wissen" zet hem terug op automatisch.
 */
export function SitemapSetting({ customerId, value }: { customerId: string; value: string | null }) {
  const router = useRouter()
  const [current, setCurrent] = useState<string | null>(value)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Na router.refresh() komt de opgeslagen waarde opnieuw binnen via de servercomponent.
  const [prevValue, setPrevValue] = useState(value)
  if (value !== prevValue) {
    setPrevValue(value)
    setCurrent(value)
  }

  async function save(next: string | null) {
    setBusy(true)
    setError(null)
    try {
      const response = await fetch(`/api/customers/${encodeURIComponent(customerId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sitemap_url: next }),
      })
      const payload = (await response.json().catch(() => null)) as
        | { sitemap_url?: string | null; error?: string }
        | null
      if (!response.ok) {
        throw new Error(payload?.error || "Kon de sitemap-URL niet opslaan.")
      }
      setCurrent(payload?.sitemap_url ?? null)
      setEditing(false)
      router.refresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function startEditing() {
    setDraft(current ?? "")
    setError(null)
    setEditing(true)
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex items-center gap-2 font-medium">
          <ListTree className="size-4 text-muted-foreground" aria-hidden="true" />
          Sitemap
        </span>
        {current ? (
          <>
            <Pill tone="green">Ingesteld</Pill>
            <span className="min-w-0 break-all font-mono text-xs">{current}</span>
          </>
        ) : (
          <>
            <Pill>Automatisch</Pill>
            <span className="text-muted-foreground">De scan zoekt de sitemap zelf.</span>
          </>
        )}
        {!editing && (
          <div className="ml-auto flex flex-wrap gap-2">
            {current && (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => void save(null)}>
                {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : null} Wissen
              </Button>
            )}
            <Button size="sm" variant="outline" disabled={busy} onClick={startEditing}>
              {current ? "Bewerken" : "Sitemap invullen"}
            </Button>
          </div>
        )}
      </div>

      {editing && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            void save(draft.trim() || null)
          }}
        >
          <Input
            type="text"
            inputMode="url"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="https://www.voorbeeld.nl/sitemap.xml"
            aria-label="Sitemap-URL"
            maxLength={500}
            disabled={busy}
            className="h-8 max-w-full sm:max-w-md"
            autoFocus
          />
          <Button size="sm" type="submit" disabled={busy} className="font-semibold">
            {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : null} Opslaan
          </Button>
          {current && (
            <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={() => void save(null)}>
              Wissen
            </Button>
          )}
          <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={() => setEditing(false)}>
            Annuleren
          </Button>
        </form>
      )}

      <p className="text-xs text-muted-foreground">{HELP}</p>

      {error && <Notice tone="red">{error}</Notice>}
    </div>
  )
}

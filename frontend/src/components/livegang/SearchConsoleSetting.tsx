"use client"

import { Loader2, RefreshCw, Search } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill } from "@/components/livegang/shared"
import {
  fetchSearchConsoleSettings,
  setSearchConsoleProperty,
  type SearchConsoleSettings,
} from "@/lib/launch-checklist"

/**
 * Search Console-property van de klant: tonen welke de fase 4-scan gebruikt
 * (automatisch gevonden op domein of handmatig gekozen) en een andere kiezen.
 * `note` vervangt de zin onder de keuzelijst; `onChanged` volgt na een geslaagde
 * opslag, "Automatisch kiezen" en "Lijst verversen".
 */
export function SearchConsoleSetting({
  customerId,
  note,
  onChanged,
}: {
  customerId: string
  note?: string
  onChanged?: () => void
}) {
  const [settings, setSettings] = useState<SearchConsoleSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState(false)
  const [choice, setChoice] = useState("")

  const load = useCallback(
    async (refresh = false) => {
      try {
        setSettings(await fetchSearchConsoleSettings(customerId, refresh))
        setError(null)
      } catch (err) {
        setError((err as Error).message)
      }
    },
    [customerId]
  )

  useEffect(() => {
    void load()
  }, [load])

  async function run(
    action: () => Promise<SearchConsoleSettings | void>,
    closeAfter = false,
    notify = false
  ) {
    setBusy(true)
    setError(null)
    try {
      const result = await action()
      if (result) setSettings(result)
      if (closeAfter) setEditing(false)
      if (notify) onChanged?.()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const label = (
    <span className="flex items-center gap-2 font-medium">
      <Search className="size-4 text-muted-foreground" aria-hidden="true" />
      Search Console
    </span>
  )

  if (!settings) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {label}
        {error ? (
          <span className="text-red-700 dark:text-red-400">{error}</span>
        ) : (
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> Status laden…
          </span>
        )}
      </div>
    )
  }

  const others = settings.properties.map((p) => p.site_url).filter((url) => !settings.candidates.includes(url))
  const manual = settings.property_source === "manual"

  function startEditing() {
    setChoice(settings?.property ?? settings?.candidates[0] ?? "")
    setEditing(true)
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {label}
        {!settings.configured ? (
          <>
            <Pill>Niet geconfigureerd</Pill>
            <span className="text-muted-foreground">
              Zet GSC_CLIENT_ID, GSC_CLIENT_SECRET en GSC_REFRESH_TOKEN in de backend-configuratie.
            </span>
          </>
        ) : settings.property ? (
          <>
            <Pill tone={settings.error ? "amber" : "green"}>{manual ? "Handmatig gekozen" : "Automatisch gevonden"}</Pill>
            <span className="min-w-0 break-all font-mono text-xs">{settings.property}</span>
          </>
        ) : (
          <>
            <Pill tone="amber">Geen property</Pill>
            <span className="text-muted-foreground">
              {settings.error
                ? "De properties konden niet worden opgehaald."
                : "Geen property gevonden voor dit domein: de scan slaat Search Console over."}
            </span>
          </>
        )}
        {settings.configured && !editing && (
          <div className="ml-auto flex flex-wrap gap-2">
            {settings.error && (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => load(true))}>
                {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />} Opnieuw proberen
              </Button>
            )}
            {manual && (
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => void run(() => setSearchConsoleProperty(customerId, null), false, true)}
              >
                Automatisch kiezen
              </Button>
            )}
            <Button size="sm" variant="outline" disabled={busy || settings.properties.length === 0} onClick={startEditing}>
              {settings.property ? "Wijzigen" : "Property kiezen"}
            </Button>
          </div>
        )}
      </div>

      {editing && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (choice) void run(() => setSearchConsoleProperty(customerId, choice), true, true)
          }}
        >
          <select
            value={choice}
            onChange={(e) => setChoice(e.target.value)}
            className="h-8 max-w-full rounded-lg border bg-card px-2 text-sm sm:max-w-md"
            aria-label="Search Console-property"
            disabled={busy}
          >
            {!choice && <option value="">Kies een property…</option>}
            {settings.candidates.length > 0 && (
              <optgroup label="Past bij dit domein">
                {settings.candidates.map((url) => (
                  <option key={url} value={url}>
                    {url}
                  </option>
                ))}
              </optgroup>
            )}
            {others.length > 0 && (
              <optgroup label="Alle properties">
                {others.map((url) => (
                  <option key={url} value={url}>
                    {url}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
          <Button size="sm" type="submit" disabled={busy || !choice} className="font-semibold">
            {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : null} Opslaan
          </Button>
          <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={() => setEditing(false)}>
            Annuleren
          </Button>
          <Button
            size="sm"
            type="button"
            variant="ghost"
            disabled={busy}
            title="Haal de lijst met properties opnieuw op bij Google"
            onClick={() => void run(() => load(true), false, true)}
          >
            <RefreshCw aria-hidden="true" /> Lijst verversen
          </Button>
          <p className="w-full text-xs text-muted-foreground">{note ?? "De keuze geldt vanaf de volgende scan."}</p>
        </form>
      )}

      {(settings.error || error) && (
        <Notice tone="red">
          <span className="block space-y-1">
            {settings.error && <span className="block">{settings.error}</span>}
            {error && <span className="block">{error}</span>}
          </span>
        </Notice>
      )}
    </div>
  )
}

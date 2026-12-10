"use client"

import { useEffect, useState, useTransition } from "react"
import { RotateCcw, TriangleAlert } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  SettingsFeedback,
  SettingsSection,
} from "@/components/settings/SettingsSection"

type AIModelFunction = {
  key: string
  label: string
  group: string
  // Opgeslagen model; null = het standaardmodel.
  model: string | null
  effective_model: string
  valid: boolean
}

type AIModelSettingsResponse = {
  functions: AIModelFunction[]
  groups: string[]
  default_model: string
  available_models: string[]
  available_models_source: "api" | "static"
}

const DATALIST_ID = "ai-model-suggestions"
const MODEL_PREFIX = "claude-"

// "claude-sonnet-5-5" → "Sonnet 5.5"; iets anders blijft zoals het is.
function modelLabel(model: string): string {
  const match = /^claude-([a-z]+)-(\d+(?:-\d+)*)$/.exec(model)
  if (!match) return model
  const name = match[1].charAt(0).toUpperCase() + match[1].slice(1)
  return `${name} ${match[2].replaceAll("-", ".")}`
}

function draftsFrom(data: AIModelSettingsResponse): Record<string, string> {
  return Object.fromEntries(data.functions.map((fn) => [fn.key, fn.model ?? ""]))
}

export function AIModelSettings() {
  const [data, setData] = useState<AIModelSettingsResponse | null>(null)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [loadError, setLoadError] = useState<string | null>(null)

  const [saveSuccess, setSaveSuccess] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [isPending, startTransition] = useTransition()

  useEffect(() => {
    fetch("/api/settings/ai-models", { cache: "no-store" })
      .then((r) => r.json())
      .then((payload: unknown) => {
        if (payload && typeof payload === "object" && "error" in payload) {
          setLoadError((payload as { error: string }).error)
          return
        }
        const next = payload as AIModelSettingsResponse
        setData(next)
        setDrafts(draftsFrom(next))
      })
      .catch(() => setLoadError("Kon de AI-modellen niet laden."))
  }, [])

  if (loadError) {
    return <SettingsFeedback type="error">{loadError}</SettingsFeedback>
  }

  if (!data) {
    return <p className="text-sm text-muted-foreground">AI-modellen laden...</p>
  }

  const defaultLabel = modelLabel(data.default_model)
  const available = new Set(data.available_models)

  const changed = data.functions.filter(
    (fn) => (drafts[fn.key] ?? "").trim() !== (fn.model ?? "")
  )

  // Opgeslagen waarden: het oordeel van de backend. Nieuwe invoer: dezelfde regel hier
  // (een claude-naam, en als de lijst van Anthropic komt ook een model uit die lijst).
  function isValid(fn: AIModelFunction): boolean {
    const value = (drafts[fn.key] ?? "").trim()
    if (!value) return true
    if (value === (fn.model ?? "")) return fn.valid
    if (!value.startsWith(MODEL_PREFIX)) return false
    return data?.available_models_source !== "api" || available.has(value)
  }

  function setDraft(key: string, value: string) {
    setSaveSuccess(false)
    setDrafts((current) => ({ ...current, [key]: value }))
  }

  function handleSave() {
    if (changed.length === 0) return
    setSaveSuccess(false)
    setSaveError(null)

    const models = Object.fromEntries(
      changed.map((fn) => [fn.key, (drafts[fn.key] ?? "").trim() || null])
    )

    startTransition(async () => {
      try {
        const response = await fetch("/api/settings/ai-models", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ models }),
        })
        const payload = await response.json()
        if (!response.ok || (payload && typeof payload === "object" && "error" in payload)) {
          setSaveError((payload as { error?: string }).error ?? "Opslaan mislukt.")
          return
        }
        const next = payload as AIModelSettingsResponse
        setData(next)
        setDrafts(draftsFrom(next))
        setSaveSuccess(true)
      } catch {
        setSaveError("Interne fout bij opslaan.")
      }
    })
  }

  return (
    <div>
      <div className="mb-8 space-y-2 text-sm text-muted-foreground">
        <p>
          Per AI-functie kies je één Claude-model voor het hele bureau. Laat een
          veld leeg voor het standaardmodel ({defaultLabel}). Een onbekend model
          valt automatisch terug op {defaultLabel}.
        </p>
        <p>
          Blogafbeeldingen worden nog met OpenAI gemaakt; die stel je in bij
          Blogs.
        </p>
        {data.available_models_source === "static" && (
          <p>
            De modellenlijst van Anthropic was niet op te halen. De suggesties
            komen uit een vaste lijst.
          </p>
        )}
      </div>

      <datalist id={DATALIST_ID}>
        {data.available_models.map((model) => (
          <option key={model} value={model} />
        ))}
      </datalist>

      {data.groups.map((group) => (
        <SettingsSection key={group} title={group}>
          {data.functions
            .filter((fn) => fn.group === group)
            .map((fn) => {
              const inputId = `ai-model-${fn.key}`
              const value = drafts[fn.key] ?? ""
              const valid = isValid(fn)
              return (
                <div key={fn.key} className="space-y-1.5">
                  <label className="text-sm font-medium" htmlFor={inputId}>
                    {fn.label}
                  </label>
                  <div className="flex items-center gap-2">
                    <Input
                      id={inputId}
                      list={DATALIST_ID}
                      placeholder={`Standaard (${defaultLabel})`}
                      value={value}
                      onChange={(e) => setDraft(fn.key, e.target.value)}
                      aria-invalid={!valid || undefined}
                      autoComplete="off"
                      spellCheck={false}
                    />
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      title="Terug naar standaard"
                      aria-label={`${fn.label}: terug naar standaard`}
                      disabled={!value}
                      onClick={() => setDraft(fn.key, "")}
                    >
                      <RotateCcw />
                    </Button>
                  </div>
                  {valid ? (
                    <p className="text-xs text-muted-foreground">
                      Gebruikt nu: {fn.effective_model}
                    </p>
                  ) : (
                    <p className="flex items-center gap-1.5 text-xs text-amber-700">
                      <TriangleAlert className="size-3.5 shrink-0" />
                      Onbekend model — valt terug op {defaultLabel}
                    </p>
                  )}
                </div>
              )
            })}
        </SettingsSection>
      ))}

      <div className="flex flex-wrap items-center justify-end gap-3 border-t pt-6">
        {saveSuccess && (
          <p className="text-sm text-green-700">AI-modellen opgeslagen.</p>
        )}
        {saveError && <p className="text-sm text-red-700">{saveError}</p>}
        <Button onClick={handleSave} disabled={isPending || changed.length === 0}>
          {isPending ? "Opslaan..." : "Opslaan"}
        </Button>
      </div>
    </div>
  )
}

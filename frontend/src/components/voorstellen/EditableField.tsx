"use client"

import { useId, useLayoutEffect, useRef, useState } from "react"
import { Check, Loader2 } from "lucide-react"

import { cn } from "@/lib/utils"

export type FieldSaveState = { state: "saving" } | { state: "saved" } | { state: "error"; message: string }

/**
 * Tekstveld van een voorstel dat eruitziet als de tekst zelf, naar `EditableText` van de
 * klantversie: een textarea die meegroeit en bij het verlaten opslaat (alleen als er iets
 * veranderd is). Eigen variant omdat de velden een eigen lengtegrens hebben (titel 200, impact
 * 500), in licht en donker leesbaar moeten zijn en per veld laten zien of het bewaard is.
 */
export function EditableField({
  label,
  value,
  maxLength,
  onSave,
  save,
  placeholder,
  required = false,
  singleLine = false,
  disabled = false,
  className,
}: {
  label: string
  value: string
  maxLength: number
  onSave: (value: string) => void
  /** Uitkomst van het laatste opslaan van dit veld. */
  save?: FieldSaveState
  placeholder?: string
  /** Leeg is niet toegestaan: het veld springt terug en meldt het. */
  required?: boolean
  /** Enter verlaat het veld in plaats van een nieuwe regel te maken. */
  singleLine?: boolean
  disabled?: boolean
  /** Tekstopmaak van het veld (bijv. groter voor een titel). */
  className?: string
}) {
  const id = useId()
  const [draft, setDraft] = useState(value)
  const [shownValue, setShownValue] = useState(value)
  const [emptyError, setEmptyError] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)

  // Nieuwe waarde van buiten (na opslaan of opnieuw schrijven): het concept volgt.
  if (value !== shownValue) {
    setShownValue(value)
    setDraft(value)
  }

  useLayoutEffect(() => {
    const element = ref.current
    if (!element) return
    const fit = () => {
      element.style.height = "auto"
      element.style.height = `${element.scrollHeight}px`
    }
    fit()
    window.addEventListener("resize", fit)
    return () => window.removeEventListener("resize", fit)
  }, [draft])

  function commit() {
    const next = draft.trim()
    if (required && !next) {
      setDraft(value)
      setEmptyError(true)
      return
    }
    setEmptyError(false)
    if (next !== draft) setDraft(next)
    if (next !== value.trim()) onSave(next.slice(0, maxLength))
  }

  const length = draft.length
  const nearLimit = length > maxLength * 0.8
  const saveError = save?.state === "error" ? save.message : null

  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-xs font-semibold text-muted-foreground">
          {label}
        </label>
        <span className="flex items-center gap-2 text-[11px] text-muted-foreground" aria-live="polite">
          {save?.state === "saving" && (
            <span className="inline-flex items-center gap-1">
              <Loader2 className="size-3 animate-spin" aria-hidden="true" />
              Opslaan…
            </span>
          )}
          {save?.state === "saved" && (
            <span className="inline-flex items-center gap-1 text-green-700 dark:text-green-400">
              <Check className="size-3" aria-hidden="true" />
              Bewaard
            </span>
          )}
          {nearLimit && (
            <span className={cn("tabular-nums", length >= maxLength && "text-red-700 dark:text-red-400")}>
              {length}/{maxLength}
            </span>
          )}
        </span>
      </div>
      <textarea
        id={id}
        ref={ref}
        rows={1}
        value={draft}
        maxLength={maxLength}
        placeholder={placeholder}
        disabled={disabled}
        aria-invalid={emptyError || Boolean(saveError) || undefined}
        onChange={(event) => {
          setEmptyError(false)
          setDraft(singleLine ? event.target.value.replace(/\n/g, " ") : event.target.value)
        }}
        onBlur={commit}
        onKeyDown={(event) => {
          if (singleLine && event.key === "Enter") {
            event.preventDefault()
            event.currentTarget.blur()
          }
          if (event.key === "Escape") {
            setDraft(value)
            setEmptyError(false)
            event.currentTarget.blur()
          }
        }}
        className={cn(
          "-mx-1.5 block w-[calc(100%+0.75rem)] resize-none overflow-hidden rounded-md border border-dashed border-border bg-transparent px-1.5 py-1 text-sm leading-relaxed transition-colors outline-none placeholder:text-muted-foreground placeholder:italic hover:border-primary/40 hover:bg-muted/40 focus:border-ring focus:bg-card focus-visible:ring-[3px] focus-visible:ring-ring/30 disabled:opacity-60 aria-invalid:border-red-400",
          className
        )}
      />
      {emptyError && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-400">
          {label} mag niet leeg zijn.
        </p>
      )}
      {saveError && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-400">
          Niet bewaard: {saveError}
        </p>
      )}
    </div>
  )
}

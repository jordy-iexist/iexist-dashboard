"use client"

import { useLayoutEffect, useRef, useState } from "react"

import { CLIENT_TEXT_MAX_LENGTH } from "@/lib/keyword-research-client"
import { cn } from "@/lib/utils"

/**
 * Tekstveld van de klantversie dat eruitziet als de tekst zelf: een textarea die meegroeit en
 * bij het verlaten opslaat (alleen als er iets veranderd is). Bij afdrukken staat er gewone tekst.
 */
export function EditableText({
  value,
  onSave,
  className,
  placeholder,
  label,
  singleLine = false,
}: {
  value: string
  onSave: (value: string) => void
  /** Tekstopmaak; dezelfde als in de leesweergave. */
  className?: string
  placeholder?: string
  /** Toegankelijke naam van het veld. */
  label: string
  /** Enter verlaat het veld in plaats van een nieuwe regel te maken. */
  singleLine?: boolean
}) {
  const [draft, setDraft] = useState(value)
  const [shownValue, setShownValue] = useState(value)
  const ref = useRef<HTMLTextAreaElement>(null)

  // Nieuwe waarde van buiten (bijv. na opslaan of opnieuw maken): het concept volgt.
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
    if (next !== draft) setDraft(next)
    if (next !== value.trim()) onSave(next)
  }

  return (
    <>
      <textarea
        ref={ref}
        rows={1}
        value={draft}
        maxLength={CLIENT_TEXT_MAX_LENGTH}
        aria-label={label}
        placeholder={placeholder}
        onChange={(event) => setDraft(singleLine ? event.target.value.replace(/\n/g, " ") : event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (singleLine && event.key === "Enter") {
            event.preventDefault()
            event.currentTarget.blur()
          }
          if (event.key === "Escape") {
            setDraft(value)
            event.currentTarget.blur()
          }
        }}
        className={cn(
          "-mx-1.5 block w-[calc(100%+0.75rem)] resize-none overflow-hidden rounded-md border border-dashed border-slate-300/80 bg-transparent px-1.5 py-0.5 transition-colors outline-none placeholder:text-slate-400 placeholder:italic hover:border-indigo-300 hover:bg-white/60 focus:border-indigo-500 focus:bg-white print:hidden",
          className
        )}
      />
      {/* Bij afdrukken vanaf het interne scherm: gewone tekst. */}
      {draft.trim() && <p className={cn("hidden whitespace-pre-line print:block", className)}>{draft}</p>}
    </>
  )
}

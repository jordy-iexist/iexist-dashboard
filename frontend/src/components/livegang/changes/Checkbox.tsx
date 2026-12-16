"use client"

import { useEffect, useRef } from "react"

import { cn } from "@/lib/utils"

/** Gewoon vinkje (zwart), met een deels-toestand voor pagina-vinkjes. */
export function Checkbox({
  checked,
  indeterminate = false,
  disabled = false,
  onChange,
  label,
  className,
}: {
  checked: boolean
  indeterminate?: boolean
  disabled?: boolean
  onChange: (checked: boolean) => void
  /** Toegankelijke naam. */
  label: string
  className?: string
}) {
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = indeterminate && !checked
  }, [indeterminate, checked])
  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label={label}
      checked={checked}
      disabled={disabled}
      onChange={(e) => onChange(e.target.checked)}
      className={cn("size-4 shrink-0 cursor-pointer accent-foreground disabled:cursor-not-allowed disabled:opacity-40", className)}
    />
  )
}

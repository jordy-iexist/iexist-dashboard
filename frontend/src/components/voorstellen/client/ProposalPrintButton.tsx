"use client"

// "Afdrukken" op de bevestiging (secundaire knop in iExist-stijl). Eigen knop, omdat het gedeelde
// PrintButton elders in het dashboard gebruikt wordt.

import { cn } from "@/lib/utils"

import { secondaryButtonClass } from "./theme"

export function ProposalPrintButton({ className }: { className?: string }) {
  return (
    <button type="button" onClick={() => window.print()} className={cn(secondaryButtonClass, "print:hidden", className)}>
      Afdrukken
    </button>
  )
}

"use client"

import { Download } from "lucide-react"

import { cn } from "@/lib/utils"

/** "Download als PDF" via het printvenster van de browser ("Opslaan als PDF"); wit, voor het donkere slotblok. */
export function PdfButton({ className }: { className?: string }) {
  return (
    <button
      type="button"
      onClick={() => window.print()}
      className={cn(
        "inline-flex h-9 items-center gap-2 rounded-md border border-white bg-white px-4 text-[13px] font-semibold text-slate-900 transition-colors hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:outline-none print:hidden",
        className
      )}
    >
      <Download className="size-4" aria-hidden="true" />
      Download als PDF
    </button>
  )
}

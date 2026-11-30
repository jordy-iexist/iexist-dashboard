"use client"

import { Download } from "lucide-react"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** "Download PDF" via het printvenster van de browser ("Opslaan als PDF"). */
export function PrintButton({
  className,
  variant = "outline",
  size = "sm",
}: {
  className?: string
  variant?: "default" | "outline"
  size?: "default" | "sm"
}) {
  return (
    <Button
      type="button"
      variant={variant}
      size={size}
      onClick={() => window.print()}
      className={cn("print:hidden", className)}
    >
      <Download aria-hidden="true" />
      Download PDF
    </Button>
  )
}

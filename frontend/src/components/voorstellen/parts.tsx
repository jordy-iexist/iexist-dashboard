"use client"

// Kleine bouwstenen van de interne voorstelschermen: statuspil, bevestigingsvenster en de
// terug-link. De klantweergave (`client/`) en het resultatenoverzicht staan los hiervan.

import Link from "next/link"
import { ArrowLeft, Loader2 } from "lucide-react"

import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { PROPOSAL_STATUS_LABELS, PROPOSAL_STATUS_TONES, type ProposalStatus } from "@/lib/proposals"

export function ProposalStatusPill({ status }: { status: ProposalStatus }) {
  return <Pill tone={PROPOSAL_STATUS_TONES[status] ?? "muted"}>{PROPOSAL_STATUS_LABELS[status] ?? status}</Pill>
}

/** Kleine link boven de titel: "← Werkvoorraad" of "← Voorstellen / iExist". */
export function BackLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className="inline-flex items-center gap-1 rounded-sm text-[13px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50"
    >
      <ArrowLeft className="size-3.5" aria-hidden="true" />
      {children}
    </Link>
  )
}

/** Bevestiging vóór een actie die iets ongedaan maakt (opnieuw schrijven, verwijderen, …). */
export function ConfirmDialog({
  open,
  title,
  description,
  warning,
  confirmLabel,
  destructive = false,
  busy = false,
  onOpenChange,
  onConfirm,
}: {
  open: boolean
  title: string
  description: React.ReactNode
  warning?: React.ReactNode
  confirmLabel: string
  destructive?: boolean
  busy?: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {warning && <p className="text-[13px] font-medium text-amber-700 dark:text-amber-300">{warning}</p>}
        <DialogFooter>
          <Button type="button" variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
            Annuleren
          </Button>
          <Button type="button" variant={destructive ? "destructive" : "default"} disabled={busy} onClick={onConfirm}>
            {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function errorMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : "Er ging iets mis."
}

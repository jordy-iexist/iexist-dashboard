// Soortlabel: gekleurd stipje met de naam van de soort.

import {
  CUSTOMER_KIND_DOT_CLASSES,
  CUSTOMER_KIND_LABELS,
  type CustomerKind,
} from "@/lib/customer-kinds"
import { cn } from "@/lib/utils"

export function KindBadge({ kind, className }: { kind: CustomerKind; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs font-medium whitespace-nowrap",
        className
      )}
    >
      <span
        aria-hidden="true"
        className={cn("size-2 shrink-0 rounded-full", CUSTOMER_KIND_DOT_CLASSES[kind])}
      />
      {CUSTOMER_KIND_LABELS[kind]}
    </span>
  )
}

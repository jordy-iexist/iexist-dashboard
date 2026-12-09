"use client"

import { useState } from "react"
import { ChevronRight, Loader2, Undo2 } from "lucide-react"

import { formatInt } from "@/components/klanten/analyses/result-parts"
import { errorMessage } from "@/components/klanten/monitoring/monitor-parts"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { setDomainExcluded, type ExcludedDomain } from "@/lib/competitor-monitor"

/**
 * Inklapbaar blok "Niet als concurrent geteld (n)": domeinen die Claude of iemand met de hand heeft
 * uitgesloten, met de reden en een knop "Toch concurrent". Niets tonen als de lijst leeg is.
 * Na terugzetten krijgt de view de nieuwe lijst en haalt die het overzicht opnieuw op.
 */
export function ExcludedDomains({
  customerId,
  domains,
  onChanged,
}: {
  customerId: string
  domains: ExcludedDomain[]
  onChanged: (domains: ExcludedDomain[]) => void
}) {
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  if (domains.length === 0) return null

  async function restore(domain: string) {
    setPending(domain)
    setError(null)
    try {
      const next = await setDomainExcluded(customerId, domain, false)
      onChanged(next.domains)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setPending(null)
    }
  }

  return (
    <Collapsible asChild>
      <section aria-label="Niet als concurrent geteld" className="rounded-[10px] border bg-card text-[13px]">
        <CollapsibleTrigger className="group flex w-full items-center gap-2 rounded-[10px] px-5 py-3 text-left transition-colors outline-none hover:bg-muted/40 focus-visible:ring-[3px] focus-visible:ring-ring/50">
          <ChevronRight
            className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-90"
            aria-hidden="true"
          />
          <span className="font-semibold">Niet als concurrent geteld ({formatInt(domains.length)})</span>
          <span className="min-w-0 flex-1 truncate text-muted-foreground">
            Wijzigingen van deze domeinen worden niet getoond; geldt ook voor Zoekwoorden › Concurrenten.
          </span>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <ul className="max-h-80 divide-y overflow-y-auto border-t px-5">
            {domains.map((item) => (
              <li key={item.domain} className="flex items-center gap-3 py-2">
                <span className="shrink-0 font-medium break-all">{item.domain}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground" title={item.reason ?? undefined}>
                  {item.reason}
                </span>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => void restore(item.domain)}
                  disabled={pending !== null}
                  title="Telt dit domein weer als concurrent; de wijzigingen komen terug in de lijst"
                >
                  {pending === item.domain ? (
                    <Loader2 className="animate-spin" aria-hidden="true" />
                  ) : (
                    <Undo2 aria-hidden="true" />
                  )}
                  Toch concurrent
                </Button>
              </li>
            ))}
          </ul>
          {error && (
            <p role="alert" className="px-5 pb-3 text-[13px] text-red-700 dark:text-red-400">
              {error}
            </p>
          )}
        </CollapsibleContent>
      </section>
    </Collapsible>
  )
}

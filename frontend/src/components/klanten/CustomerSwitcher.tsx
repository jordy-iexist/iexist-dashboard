"use client"

import * as React from "react"
import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { Check, ChevronsUpDown, Plus, Users } from "lucide-react"

import { Input } from "@/components/ui/input"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { useSidebar } from "@/components/ui/sidebar"
import { persistActiveCustomer, switchHref } from "@/lib/active-customer"
import {
  CUSTOMER_KIND_EMPTY,
  CUSTOMER_KIND_HEADINGS,
  CUSTOMER_KIND_LABELS,
  CUSTOMER_KINDS,
  isCustomerKind,
  normalizeKind,
  type CustomerKind,
} from "@/lib/customer-kinds"
import { type CustomersResponse } from "@/lib/customer-types"
import { cn } from "@/lib/utils"

export type CustomerOption = {
  id: string
  name: string
  domain: string
  kind: CustomerKind
}

/** Tab in de klantkiezer: alle soorten of één soort. */
type KindTab = "alle" | CustomerKind

const KIND_TABS: KindTab[] = ["alle", ...CUSTOMER_KINDS]

/** De laatst gekozen tab, per browser onthouden. */
const KIND_TAB_STORAGE_KEY = "customer-switcher-kind"

function tabLabel(tab: KindTab) {
  return tab === "alle" ? "Alle" : CUSTOMER_KIND_LABELS[tab]
}

function readStoredTab(): KindTab {
  try {
    const value = window.localStorage.getItem(KIND_TAB_STORAGE_KEY)
    return isCustomerKind(value) ? value : "alle"
  } catch {
    return "alle"
  }
}

function storeTab(tab: KindTab) {
  try {
    window.localStorage.setItem(KIND_TAB_STORAGE_KEY, tab)
  } catch {
    // Geen opslag (bijv. privévenster): de tab geldt dan alleen nu.
  }
}

/** "a", "a en b", "a, b en c". */
function joinLabels(labels: string[]) {
  if (labels.length <= 1) return labels.join("")
  return `${labels.slice(0, -1).join(", ")} en ${labels[labels.length - 1]}`
}

// Haalt de actuele klantenlijst op via de API-route; null bij een fout.
export async function fetchCustomerOptions(): Promise<CustomerOption[] | null> {
  try {
    const response = await fetch("/api/customers", { cache: "no-store" })
    if (!response.ok) return null
    const payload = (await response.json()) as Partial<CustomersResponse>
    if (!Array.isArray(payload.websites)) return null
    return payload.websites.map(({ id, name, domain, kind }) => ({
      id,
      name,
      domain,
      kind: normalizeKind(kind),
    }))
  } catch {
    return null
  }
}

function initialOf(customer: CustomerOption): string {
  return (customer.name.trim() || customer.domain.trim() || "?")
    .charAt(0)
    .toUpperCase()
}

export function CustomerSwitcher({
  customers,
  activeCustomerId,
  onCustomersChange,
}: {
  customers: CustomerOption[]
  activeCustomerId: string | null
  onCustomersChange?: (customers: CustomerOption[]) => void
}) {
  const router = useRouter()
  const pathname = usePathname()
  const { state, isMobile, setOpen: setSidebarOpen, setOpenMobile } =
    useSidebar()
  const [open, setOpen] = React.useState(false)
  const [query, setQuery] = React.useState("")
  const [tab, setTab] = React.useState<KindTab>("alle")
  const listboxId = React.useId()

  const collapsed = state === "collapsed" && !isMobile
  const active = activeCustomerId
    ? customers.find((customer) => customer.id === activeCustomerId) ?? null
    : null

  // Zoektreffers over alle soorten, op naam.
  const matches = React.useMemo(() => {
    const needle = query.trim().toLowerCase()
    return customers
      .filter(
        (customer) =>
          !needle ||
          customer.name.toLowerCase().includes(needle) ||
          customer.domain.toLowerCase().includes(needle)
      )
      .sort((a, b) => a.name.localeCompare(b.name, "nl"))
  }, [customers, query])

  // Tab Alle: gegroepeerd per soort (lege groepen weg); andere tab: alleen die soort.
  const groups = React.useMemo(
    () =>
      CUSTOMER_KINDS.filter((kind) => tab === "alle" || tab === kind)
        .map((kind) => ({
          kind,
          items: matches.filter((customer) => customer.kind === kind),
        }))
        .filter((group) => group.items.length > 0),
    [matches, tab]
  )
  // Volgorde zoals getoond; Enter kiest de eerste.
  const results = groups.flatMap((group) => group.items)

  const changeTab = (next: KindTab) => {
    setTab(next)
    storeTab(next)
  }

  const handleTabKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return
    event.preventDefault()
    const step = event.key === "ArrowRight" ? 1 : -1
    const index = KIND_TABS.indexOf(tab)
    const next = KIND_TABS[(index + step + KIND_TABS.length) % KIND_TABS.length]
    changeTab(next)
    const tablist = event.currentTarget.parentElement
    tablist?.querySelector<HTMLButtonElement>(`[data-tab="${next}"]`)?.focus()
  }

  const handleOpenChange = (next: boolean) => {
    setOpen(next)
    if (!next) return
    setQuery("")
    // Pas bij openen lezen: de server kent localStorage niet.
    setTab(readStoredTab())
    // Opnieuw ophalen, zodat een net aangemaakte klant erbij staat.
    void fetchCustomerOptions().then((fresh) => {
      if (fresh) onCustomersChange?.(fresh)
    })
  }

  // Ingeklapt tot iconen: eerst de sidebar uitklappen (zoals bij Livegang).
  const handleTriggerClick = (event: React.MouseEvent) => {
    if (!collapsed) return
    event.preventDefault()
    setSidebarOpen(true)
  }

  const closeAll = () => {
    setOpen(false)
    if (isMobile) setOpenMobile(false)
  }

  const selectCustomer = (customerId: string) => {
    persistActiveCustomer(customerId)
    closeAll()
    router.push(switchHref(pathname, customerId))
  }

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && results[0]) {
      event.preventDefault()
      selectCustomer(results[0].id)
    }
  }

  const label = active
    ? active.name
    : activeCustomerId
      ? "Klant laden…"
      : "Kies een klant"

  return (
    // Op mobiel staat de sidebar in een sheet (dialog): modal laat focus en
    // scrollen in de popover dan werken.
    <Popover open={open} onOpenChange={handleOpenChange} modal={isMobile}>
      <PopoverTrigger asChild onClick={handleTriggerClick}>
        <button
          type="button"
          title={collapsed ? active?.name ?? "Kies een klant" : undefined}
          aria-label={collapsed ? label : undefined}
          className={cn(
            "flex w-full min-w-0 items-center gap-2 rounded-lg p-1.5 text-left text-white/85 outline-hidden transition-colors hover:bg-white/10 hover:text-white focus-visible:ring-2 focus-visible:ring-white/30 data-[state=open]:bg-white/10",
            "group-data-[collapsible=icon]:size-8 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:p-0"
          )}
        >
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-white/15 text-xs font-semibold text-white">
            {active ? initialOf(active) : <Users className="size-4" />}
          </span>
          <span className="flex min-w-0 flex-1 flex-col gap-0.5 leading-none group-data-[collapsible=icon]:hidden">
            <span className="truncate text-[13px] font-medium text-white">
              {label}
            </span>
            {active?.domain && (
              <span className="truncate text-xs text-white/50">
                {active.domain}
              </span>
            )}
          </span>
          <ChevronsUpDown className="size-4 shrink-0 text-white/60 group-data-[collapsible=icon]:hidden" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-(--radix-popover-trigger-width) min-w-72 p-0"
      >
        <div className="border-b p-2">
          <Input
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Zoek op naam of domein"
            aria-label="Zoek klant"
            className="h-8"
          />
        </div>
        <div
          role="tablist"
          aria-label="Soort"
          className="flex flex-wrap gap-1 border-b px-2 py-1.5"
        >
          {KIND_TABS.map((option) => {
            const selected = option === tab
            return (
              <button
                key={option}
                type="button"
                role="tab"
                data-tab={option}
                aria-selected={selected}
                aria-controls={listboxId}
                tabIndex={selected ? 0 : -1}
                onClick={() => changeTab(option)}
                onKeyDown={handleTabKeyDown}
                className={cn(
                  "rounded-full px-2.5 py-1 text-[13px] whitespace-nowrap outline-hidden transition-colors focus-visible:ring-2 focus-visible:ring-ring/50",
                  selected
                    ? "bg-primary font-medium text-primary-foreground"
                    : "text-muted-foreground hover:bg-accent hover:text-foreground"
                )}
              >
                {tabLabel(option)}
              </button>
            )
          })}
        </div>
        <div
          id={listboxId}
          className="max-h-72 overflow-y-auto p-1"
          role="listbox"
          aria-label={`Klanten: ${tabLabel(tab)}`}
        >
          {results.length === 0 ? (
            <EmptyResults
              tab={tab}
              customers={customers}
              matches={matches}
              hasQuery={query.trim() !== ""}
              onShowAll={() => changeTab("alle")}
            />
          ) : (
            groups.map((group) => (
              <CustomerGroup
                key={group.kind}
                kind={group.kind}
                showHeading={tab === "alle"}
                count={group.items.length}
              >
                {group.items.map((customer) => {
                  const isActive = customer.id === activeCustomerId
                  return (
                    <button
                      key={customer.id}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      onClick={() => selectCustomer(customer.id)}
                      className={cn(
                        "flex w-full min-w-0 items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm outline-hidden hover:bg-accent focus-visible:bg-accent",
                        isActive && "bg-accent font-medium"
                      )}
                    >
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="truncate">{customer.name}</span>
                        {customer.domain && (
                          <span className="truncate text-xs text-muted-foreground">
                            {customer.domain}
                          </span>
                        )}
                      </span>
                      {isActive && <Check className="size-4 shrink-0" />}
                    </button>
                  )
                })}
              </CustomerGroup>
            ))
          )}
        </div>
        <div className="flex flex-col border-t p-1">
          <Link
            href="/dashboard/klanten"
            onClick={closeAll}
            className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-accent"
          >
            <Users className="size-4 text-muted-foreground" />
            Klanten beheren
          </Link>
          <Link
            href="/dashboard/klanten/nieuw"
            onClick={closeAll}
            className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-accent"
          >
            <Plus className="size-4 text-muted-foreground" />
            Nieuwe klant
          </Link>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** Groep in de lijst; in tab Alle met een kopje als "KLANT 5". */
function CustomerGroup({
  kind,
  showHeading,
  count,
  children,
}: {
  kind: CustomerKind
  showHeading: boolean
  count: number
  children: React.ReactNode
}) {
  const headingId = React.useId()
  if (!showHeading) return <>{children}</>
  return (
    <div role="group" aria-labelledby={headingId} className="pb-1 last:pb-0">
      <div
        id={headingId}
        className="px-2 pt-2 pb-1 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase"
      >
        {CUSTOMER_KIND_HEADINGS[kind]}{" "}
        <span className="font-normal">{count}</span>
      </div>
      {children}
    </div>
  )
}

/** Lege lijst: geen klanten van deze soort, treffers onder een andere soort, of niets. */
function EmptyResults({
  tab,
  customers,
  matches,
  hasQuery,
  onShowAll,
}: {
  tab: KindTab
  customers: CustomerOption[]
  matches: CustomerOption[]
  hasQuery: boolean
  onShowAll: () => void
}) {
  if (tab !== "alle") {
    const elsewhere = hasQuery ? matches.filter((customer) => customer.kind !== tab) : []
    if (elsewhere.length > 0) {
      const labels = CUSTOMER_KINDS.filter((kind) =>
        elsewhere.some((customer) => customer.kind === kind)
      ).map((kind) => CUSTOMER_KIND_LABELS[kind])
      const count = elsewhere.length
      return (
        <div className="flex flex-col items-center gap-1 px-2 py-6 text-center">
          <p className="text-sm font-medium">
            Geen klanten gevonden in {CUSTOMER_KIND_LABELS[tab]}
          </p>
          <button
            type="button"
            onClick={onShowAll}
            className="text-xs text-primary underline underline-offset-2 hover:text-primary/80"
          >
            {count} {count === 1 ? "resultaat" : "resultaten"} in {joinLabels(labels)} · Toon
            alle soorten
          </button>
        </div>
      )
    }
    if (!customers.some((customer) => customer.kind === tab)) {
      const empty = CUSTOMER_KIND_EMPTY[tab]
      return (
        <div className="flex flex-col items-center gap-1 px-2 py-6 text-center">
          <p className="text-sm font-medium">{empty.title}</p>
          <p className="text-xs text-muted-foreground">{empty.hint}</p>
        </div>
      )
    }
  }
  return (
    <p className="px-2 py-6 text-center text-sm text-muted-foreground">
      Geen klanten gevonden
    </p>
  )
}

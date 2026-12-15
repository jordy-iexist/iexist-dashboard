"use client"

import Link from "next/link"
import { CircleAlert, CircleCheck, Search } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { CategoryManagerDialog } from "@/components/klanten/CategoryManagerDialog"
import { KindBadge } from "@/components/klanten/KindBadge"
import { customerHref } from "@/lib/active-customer"
import {
  CUSTOMER_KIND_LABELS,
  CUSTOMER_KINDS,
  normalizeKind,
  type CustomerKind,
} from "@/lib/customer-kinds"
import { cn } from "@/lib/utils"
import {
  type CustomerCategory,
  type CustomerWebsiteListItem,
  type CustomersResponse,
} from "@/lib/customer-types"

type Feedback = {
  type: "success" | "error" | null
  message: string
}

type ErrorResponse = {
  error?: string
}

function getErrorMessage(payload: ErrorResponse | null, fallback: string): string {
  return payload?.error?.trim() ? payload.error : fallback
}

function PlacementBadge({
  placed,
  target,
}: {
  placed: number
  target: number | null
}) {
  if (typeof target !== "number") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-1 text-[11px] font-medium text-muted-foreground">
        {placed} / —
      </span>
    )
  }

  const remaining = Math.max(target - placed, 0)
  const isOnTrack = remaining === 0

  return (
    <span
      title={
        isOnTrack
          ? "Doel deze maand behaald."
          : `Nog ${remaining} blog${remaining === 1 ? "" : "s"} te plaatsen deze maand.`
      }
      className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11px] font-medium ${
        isOnTrack
          ? "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300"
          : "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300"
      }`}
    >
      {isOnTrack ? (
        <CircleCheck className="size-3" />
      ) : (
        <CircleAlert className="size-3" />
      )}
      {placed} / {target}
    </span>
  )
}

function CategoryBadge({ name }: { name: string }) {
  return (
    <span className="inline-flex items-center rounded-full bg-muted px-2 py-1 text-[11px] font-medium text-muted-foreground">
      {name}
    </span>
  )
}

function LinksBadge({
  placed,
  target,
}: {
  placed: number
  target: number | null
}) {
  return (
    <span
      title="Linkregistratie volgt nog."
      className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-1 text-[11px] font-medium text-muted-foreground"
    >
      {placed} / {typeof target === "number" ? target : "—"}
    </span>
  )
}

type KindTab = "alle" | CustomerKind

const KIND_TABS: KindTab[] = ["alle", ...CUSTOMER_KINDS]

/** Pill-tabs per soort, met het aantal klanten in de geladen lijst. */
function KindTabs({
  value,
  onChange,
  counts,
}: {
  value: KindTab
  onChange: (value: KindTab) => void
  counts: Record<KindTab, number>
}) {
  return (
    <div role="tablist" aria-label="Soort" className="flex flex-wrap items-center gap-1">
      {KIND_TABS.map((tab) => {
        const selected = tab === value
        return (
          <button
            key={tab}
            type="button"
            role="tab"
            aria-selected={selected}
            onClick={() => onChange(tab)}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[13px] whitespace-nowrap outline-hidden transition-colors focus-visible:ring-2 focus-visible:ring-ring/50",
              selected
                ? "bg-primary font-medium text-primary-foreground"
                : "text-foreground hover:bg-accent"
            )}
          >
            {tab === "alle" ? "Alle" : CUSTOMER_KIND_LABELS[tab]}
            <span
              className={cn(
                "font-normal",
                selected ? "text-primary-foreground/70" : "text-muted-foreground"
              )}
            >
              {counts[tab]}
            </span>
          </button>
        )
      })}
    </div>
  )
}

function getCustomerStage(since: string | null): "Nieuw" | "Oud" | null {
  if (!since) return null
  const start = new Date(since)
  if (Number.isNaN(start.getTime())) return null
  const cutoff = new Date()
  cutoff.setFullYear(cutoff.getFullYear() - 1)
  return start > cutoff ? "Nieuw" : "Oud"
}

function StageBadge({ since }: { since: string | null }) {
  const stage = getCustomerStage(since)
  if (!stage) {
    return <span className="text-xs text-muted-foreground">—</span>
  }
  return (
    <span className="inline-flex items-center rounded-full bg-muted px-2 py-1 text-[11px] font-medium text-muted-foreground">
      {stage}
    </span>
  )
}

function formatDate(value: string | null) {
  if (!value) {
    return "—"
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return "—"
  }
  return new Intl.DateTimeFormat("nl-NL", { dateStyle: "medium" }).format(date)
}

export function KlantenManager() {
  const [customers, setCustomers] = useState<CustomerWebsiteListItem[]>([])
  const [categories, setCategories] = useState<CustomerCategory[]>([])
  const [categoryFilter, setCategoryFilter] = useState("")
  const [searchQuery, setSearchQuery] = useState("")
  const [kindTab, setKindTab] = useState<KindTab>("alle")
  const [isLoading, setIsLoading] = useState(true)
  const [feedback, setFeedback] = useState<Feedback>({ type: null, message: "" })
  const [isCategoryDialogOpen, setIsCategoryDialogOpen] = useState(false)

  const loadCategories = useCallback(async () => {
    try {
      const response = await fetch("/api/customer-categories", { cache: "no-store" })
      if (!response.ok) return
      const payload = (await response.json().catch(() => null)) as
        | { categories?: CustomerCategory[] }
        | null
      setCategories(payload?.categories ?? [])
    } catch {
      // Filter list keeps its previous state; the manager dialog surfaces errors.
    }
  }, [])

  const loadCustomers = useCallback(async (category: string) => {
    setIsLoading(true)
    try {
      const params = new URLSearchParams()
      if (category) params.set("category_id", category)
      const query = params.toString()
      const response = await fetch(
        `/api/customers${query ? `?${query}` : ""}`,
        { cache: "no-store" }
      )
      const payload = (await response.json().catch(() => null)) as
        | (CustomersResponse & ErrorResponse)
        | null
      if (!response.ok) {
        throw new Error(getErrorMessage(payload, "Kon klanten niet ophalen."))
      }
      setCustomers(payload?.websites ?? [])
    } catch (error) {
      setFeedback({
        type: "error",
        message:
          error instanceof Error ? error.message : "Kon klanten niet ophalen.",
      })
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadCategories()
  }, [loadCategories])

  useEffect(() => {
    void loadCustomers(categoryFilter)
  }, [loadCustomers, categoryFilter])

  // Aantallen per soort over de geladen lijst (die al op categorie gefilterd is).
  const kindCounts: Record<KindTab, number> = {
    alle: customers.length,
    klant: 0,
    affiliate: 0,
    lead: 0,
  }
  for (const customer of customers) kindCounts[normalizeKind(customer.kind)] += 1

  const normalizedQuery = searchQuery.trim().toLowerCase()
  const visibleCustomers = customers.filter(
    (customer) =>
      (kindTab === "alle" || normalizeKind(customer.kind) === kindTab) &&
      (!normalizedQuery ||
        customer.name.toLowerCase().includes(normalizedQuery) ||
        customer.domain?.toLowerCase().includes(normalizedQuery))
  )

  return (
    <div className="space-y-6">
      {feedback.message && (
        <div
          className={`rounded-md border px-3 py-2 text-sm ${
            feedback.type === "success"
              ? "border-green-200 bg-green-50 text-green-700"
              : "border-red-200 bg-red-50 text-red-700"
          }`}
        >
          {feedback.message}
        </div>
      )}

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <KindTabs value={kindTab} onChange={setKindTab} counts={kindCounts} />
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                type="search"
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Zoek op klantnaam..."
                aria-label="Zoek op klantnaam"
                className="h-9 w-full bg-card pl-8 sm:w-56"
              />
            </div>
            <select
              value={categoryFilter}
              onChange={(event) => setCategoryFilter(event.target.value)}
              aria-label="Filter op categorie"
              className="h-9 rounded-full border border-neutral-300 bg-white text-black shadow-xs dark:border-white/20 dark:bg-neutral-900 dark:text-white px-4 text-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            >
              <option value="">Alle categorieën</option>
              <option value="none">Zonder categorie</option>
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </select>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setIsCategoryDialogOpen(true)}
            >
              Categorieën
            </Button>
            <Button asChild size="sm">
              <Link href="/dashboard/klanten/nieuw">Klant toevoegen</Link>
            </Button>
          </div>
        </div>

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Klanten laden...</p>
        ) : customers.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nog geen klanten toegevoegd.
          </p>
        ) : visibleCustomers.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {normalizedQuery
              ? "Geen klanten gevonden voor deze zoekopdracht."
              : "Geen klanten van deze soort."}
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border bg-card">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b bg-muted/50 text-left text-muted-foreground">
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Klant
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    URL
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Soort
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Type
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Traject gestart
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Links
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Blogs
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Categorie
                  </th>
                  <th className="px-3 py-2 text-xs font-medium whitespace-nowrap">
                    Acties
                  </th>
                </tr>
              </thead>
              <tbody>
                {visibleCustomers.map((customer) => (
                  <tr
                    key={customer.id}
                    className="border-b last:border-0 hover:bg-muted/25"
                  >
                    <td className="px-3 py-2">
                      <Link
                        href={`/dashboard/klanten/${customer.id}`}
                        className="font-medium hover:underline"
                      >
                        {customer.name}
                      </Link>
                    </td>
                    <td className="max-w-[220px] truncate px-3 py-2">
                      <a
                        href={customer.base_url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                      >
                        {customer.domain}
                      </a>
                    </td>
                    <td className="px-3 py-2">
                      <KindBadge kind={normalizeKind(customer.kind)} />
                    </td>
                    <td className="px-3 py-2">
                      <StageBadge since={customer.seo_customer_since} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">
                      {formatDate(customer.seo_customer_since)}
                    </td>
                    <td className="px-3 py-2">
                      <LinksBadge
                        placed={customer.links_placed_this_month}
                        target={customer.target_links_per_month}
                      />
                    </td>
                    <td className="px-3 py-2">
                      <PlacementBadge
                        placed={customer.placed_this_month}
                        target={customer.target_blogs_per_month}
                      />
                    </td>
                    <td className="px-3 py-2">
                      {customer.category_name ? (
                        <CategoryBadge name={customer.category_name} />
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex gap-2">
                        <Button size="sm" variant="outline" asChild>
                          <Link href={`/dashboard/klanten/${customer.id}/spreadsheet`}>
                            Spreadsheet
                          </Link>
                        </Button>
                        <Button size="sm" variant="outline" asChild>
                          <Link href={customerHref("profiel", customer.id)}>
                            Bewerken
                          </Link>
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Items waarvan de klant bij de upload niet herkend is */}
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <Link
            href="/dashboard/blogs?customer_website_id=none"
            className="underline-offset-2 hover:text-foreground hover:underline"
          >
            Blogs zonder klant
          </Link>
          <Link
            href="/dashboard/landing-pages?customer_website_id=none"
            className="underline-offset-2 hover:text-foreground hover:underline"
          >
            Landingspagina&apos;s zonder klant
          </Link>
        </div>
      </div>

      <CategoryManagerDialog
        open={isCategoryDialogOpen}
        onOpenChange={setIsCategoryDialogOpen}
        onCategoriesChanged={() => {
          void loadCategories()
          void loadCustomers(categoryFilter)
        }}
      />
    </div>
  )
}

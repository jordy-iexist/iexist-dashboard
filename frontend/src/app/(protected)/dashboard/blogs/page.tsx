import Link from "next/link"
import { redirect } from "next/navigation"
import { unstable_noStore as noStore } from "next/cache"
import { FileText, Upload } from "lucide-react"

import { ErrorNote } from "@/components/analytics/states"
import {
  BlogsBatchPublishList,
  type BlogListItem,
} from "@/components/blogs/BlogsBatchPublishList"
import { CreatedDateFilter } from "@/components/blogs/CreatedDateFilter"
import { Button, buttonVariants } from "@/components/ui/button"
import { readActiveCustomerCookie } from "@/lib/active-customer.server"
import { fetchCustomerList } from "@/lib/customer-api"
import {
  getBackendApiUrl,
  getBackendAuthorizationValue,
  readBackendError,
} from "@/lib/backend-api"
import {
  type BlogPublicationSummary,
  type BlogRowData,
  type BlogsListResponse,
} from "@/lib/blog-types"
import { type CreatedDateParams } from "@/lib/blogs-date-filter"
import { readCreatedDateCookie } from "@/lib/blogs-date-filter.server"
import { readBlogsViewCookie } from "@/lib/blogs-view.server"
import { cn } from "@/lib/utils"

export const metadata = {
  title: "Blogs",
}

const PAGE_SIZE = 12
const EMPTY_PUBLICATION_SUMMARY: BlogPublicationSummary = {
  total: 0,
  succeeded: 0,
  failed: 0,
  pending: 0,
  processing: 0,
}

type SearchParamsValue = string | string[] | undefined
type BlogsPageProps = {
  searchParams?: Promise<Record<string, SearchParamsValue>>
}

type BlogScope = "all" | "mine" | "shared"

function parsePageParam(value: SearchParamsValue): number {
  const raw = Array.isArray(value) ? value[0] : value
  const parsed = Number.parseInt(raw ?? "1", 10)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1
}

function parseScopeParam(value: SearchParamsValue): BlogScope {
  const raw = Array.isArray(value) ? value[0] : value
  return raw === "mine" || raw === "shared" ? raw : "all"
}

function parseCustomerParam(value: SearchParamsValue): string | null {
  const raw = Array.isArray(value) ? value[0] : value
  const trimmed = raw?.trim() ?? ""
  return trimmed.length > 0 ? trimmed : null
}

function parseCreatedDateParams(
  params: Record<string, SearchParamsValue>
): CreatedDateParams {
  const createdOn = parseCustomerParam(params.created_on)
  if (!createdOn || !/^\d{4}-\d{2}-\d{2}$/.test(createdOn)) {
    return { createdOn: null, createdFrom: null, createdTo: null }
  }
  return {
    createdOn,
    createdFrom: parseCustomerParam(params.created_from),
    createdTo: parseCustomerParam(params.created_to),
  }
}

function buildPageHref(
  page: number,
  scope: BlogScope,
  customer: string | null,
  createdDate: CreatedDateParams
) {
  const params = new URLSearchParams()
  if (page > 1) {
    params.set("page", String(page))
  }
  if (scope !== "all") {
    params.set("scope", scope)
  }
  if (customer) {
    params.set("customer_website_id", customer)
  }
  if (createdDate.createdOn) {
    params.set("created_on", createdDate.createdOn)
    if (createdDate.createdFrom) {
      params.set("created_from", createdDate.createdFrom)
    }
    if (createdDate.createdTo) {
      params.set("created_to", createdDate.createdTo)
    }
  }
  const query = params.toString()
  return query ? `/dashboard/blogs?${query}` : "/dashboard/blogs"
}

const SCOPE_OPTIONS: { value: BlogScope; label: string }[] = [
  { value: "all", label: "Alle" },
  { value: "mine", label: "Van mij" },
  { value: "shared", label: "Gedeeld met mij" },
]

const BLOG_CREATED_DATE_FORMATTER = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Amsterdam",
})

function toText(value: unknown, fallback = "-") {
  if (typeof value !== "string") {
    return fallback
  }
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : fallback
}

function buildPreview(content: string, maxLength = 220) {
  const normalized = content.replace(/\s+/g, " ").trim()
  if (normalized.length <= maxLength) {
    return normalized
  }
  return `${normalized.slice(0, maxLength).trimEnd()}...`
}

function extractBlogTitle(content: string) {
  const heading = content.match(/^#\s+(.+?)\s*#*\s*$/m)
  return toText(heading?.[1], "Titel ontbreekt")
}

function formatCreatedDate(createdAt: string) {
  const date = new Date(createdAt)
  return Number.isNaN(date.getTime())
    ? "Datum onbekend"
    : BLOG_CREATED_DATE_FORMATTER.format(date)
}

function normalizePublicationSummary(
  value: BlogPublicationSummary | null | undefined
): BlogPublicationSummary {
  if (!value) {
    return EMPTY_PUBLICATION_SUMMARY
  }

  return {
    total: typeof value.total === "number" ? value.total : 0,
    succeeded: typeof value.succeeded === "number" ? value.succeeded : 0,
    failed: typeof value.failed === "number" ? value.failed : 0,
    pending: typeof value.pending === "number" ? value.pending : 0,
    processing: typeof value.processing === "number" ? value.processing : 0,
  }
}

function mapBlogListItem(blog: {
  id: string
  row_data: BlogRowData | null
  content: string
  created_at: string
  filename: string
  published_at?: string | null
  publication?: BlogPublicationSummary | null
  share_token: string
  is_public?: boolean
  is_owner?: boolean
  customer_website_id?: string | null
  customer_name?: string | null
}): BlogListItem {
  const rowData = blog.row_data ?? {}
  return {
    id: blog.id,
    shareToken: blog.share_token,
    title: extractBlogTitle(blog.content),
    createdDate: formatCreatedDate(blog.created_at),
    filename: toText(blog.filename, "Onbekend bestand"),
    words: toText(rowData.woorden),
    anchor1: toText(rowData.anker_1),
    anchor2: toText(rowData.anker_2),
    preview: buildPreview(blog.content),
    publication: normalizePublicationSummary(blog.publication),
    published_at: blog.published_at ?? null,
    placedDate: blog.published_at ? formatCreatedDate(blog.published_at) : null,
    isPublic: blog.is_public ?? false,
    isOwner: blog.is_owner ?? true,
    customerName: blog.customer_name ?? null,
    customerWebsiteId: blog.customer_website_id ?? null,
  }
}

function PaginationLink({
  href,
  label,
  disabled,
}: {
  href: string
  label: string
  disabled: boolean
}) {
  if (disabled) {
    return (
      <span
        className={buttonVariants({
          variant: "outline",
          size: "sm",
          className: "pointer-events-none text-muted-foreground opacity-50",
        })}
      >
        {label}
      </span>
    )
  }

  return (
    <Link
      href={href}
      className={buttonVariants({ variant: "outline", size: "sm" })}
    >
      {label}
    </Link>
  )
}

export default async function BlogsPage({ searchParams }: BlogsPageProps) {
  noStore()

  const params = searchParams ? await searchParams : {}
  const page = parsePageParam(params.page)
  const scope = parseScopeParam(params.scope)
  const customerFilter = parseCustomerParam(params.customer_website_id)
  // URL heeft voorrang; bij een kale URL valt het filter terug op de
  // onthouden datumselectie uit de cookie (blijft staan tot de gebruiker wist).
  const createdDateFromUrl = parseCreatedDateParams(params)
  const createdDate: CreatedDateParams = createdDateFromUrl.createdOn
    ? createdDateFromUrl
    : await readCreatedDateCookie()
  const initialView = await readBlogsViewCookie()
  const authorization = await getBackendAuthorizationValue()
  if (!authorization) {
    redirect("/login")
  }

  // Blogs zijn altijd per klant; een weergave met alle blogs bestaat niet.
  // Zonder (bestaande) klant in het adres: door naar de laatst gekozen klant,
  // en anders naar de klantenlijst om een klant te kiezen.
  // "none" (blogs waarvan de klant bij de upload niet herkend is) blijft staan;
  // dat vangnet is alleen bereikbaar via de link onder de klantenlijst.
  const customers = await fetchCustomerList()
  const activeCustomer =
    customerFilter && customerFilter !== "none"
      ? customers.find((customer) => customer.id === customerFilter) ?? null
      : null
  if (customerFilter !== "none" && !activeCustomer) {
    const rememberedCustomerId = await readActiveCustomerCookie()
    if (
      rememberedCustomerId &&
      rememberedCustomerId !== customerFilter &&
      customers.some((customer) => customer.id === rememberedCustomerId)
    ) {
      redirect(
        buildPageHref(page, scope, rememberedCustomerId, createdDateFromUrl)
      )
    }
    redirect("/dashboard/klanten")
  }
  const customerName = activeCustomer?.name ?? null

  let blogs: BlogListItem[] = []
  let totalBlogs = 0
  let errorMessage: string | null = null

  try {
    const url = new URL(`${getBackendApiUrl()}/api/blogs`)
    url.searchParams.set("page", String(page))
    url.searchParams.set("page_size", String(PAGE_SIZE))
    url.searchParams.set("scope", scope)
    if (customerFilter) {
      url.searchParams.set("customer_website_id", customerFilter)
    }
    if (createdDate.createdFrom) {
      url.searchParams.set("created_from", createdDate.createdFrom)
    }
    if (createdDate.createdTo) {
      url.searchParams.set("created_to", createdDate.createdTo)
    }

    const response = await fetch(url, {
      method: "GET",
      headers: {
        Authorization: authorization,
      },
      cache: "no-store",
    })

    if (!response.ok) {
      errorMessage = await readBackendError(
        response,
        "Kon blogs niet ophalen."
      )
    } else {
      const payload = (await response.json().catch(() => null)) as
        | BlogsListResponse
        | null
      const items = Array.isArray(payload?.blogs) ? payload.blogs : []
      totalBlogs = typeof payload?.total === "number" ? payload.total : items.length
      blogs = items.map(mapBlogListItem)
    }
  } catch (error) {
    const details =
      error instanceof Error ? error.message : "Backend verbinding mislukt."
    errorMessage = `Kon blogs niet ophalen. Details: ${details}`
  }

  const totalPages = Math.max(1, Math.ceil(totalBlogs / PAGE_SIZE))
  const hasPreviousPage = page > 1
  const hasNextPage = page < totalPages

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            Content
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-3xl">
            {customerName ? `Blogs van ${customerName}` : "Blogs zonder klant"}
          </h1>
          <p className="text-sm text-muted-foreground">
            {totalBlogs} blog{totalBlogs === 1 ? "" : "s"} · pagina {page} van{" "}
            {totalPages}
          </p>
          <p className="max-w-xl text-[13px] text-muted-foreground">
            {customerName
              ? `Alle blogs die voor ${customerName} zijn gemaakt`
              : "Blogs waarvan de klant bij het uploaden niet herkend is. Koppel ze in de blog aan een klant."}
          </p>
        </div>
        <Button asChild size="sm" className="font-semibold">
          <Link href="/dashboard/blogs/upload">
            <Upload />
            Blogs aanmaken
          </Link>
        </Button>
      </header>

      <div className="flex flex-wrap items-center gap-2">
        <nav
          aria-label="Welke blogs"
          className="inline-flex max-w-full items-center gap-0.5 overflow-x-auto rounded-full border bg-card p-0.5"
        >
          {SCOPE_OPTIONS.map((option) => {
            const active = scope === option.value
            return (
              <Link
                key={option.value}
                href={buildPageHref(1, option.value, customerFilter, createdDate)}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "inline-flex h-8 items-center rounded-full px-3 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                  active
                    ? "bg-foreground text-background"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                {option.label}
              </Link>
            )
          })}
        </nav>
        <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
          {customerFilter === "none" && (
            <span className="inline-flex h-8 items-center rounded-full border bg-card px-3 text-sm text-muted-foreground">
              Zonder klant
            </span>
          )}
          <CreatedDateFilter
            selectedDay={createdDate.createdOn}
            scope={scope}
            customerWebsiteId={customerFilter}
            basePath="/dashboard/blogs"
          />
        </div>
      </div>

      {errorMessage && <ErrorNote>{errorMessage}</ErrorNote>}

      {!errorMessage && blogs.length === 0 && (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center">
          <div className="flex size-10 items-center justify-center rounded-full bg-muted">
            <FileText className="size-5 text-muted-foreground" aria-hidden="true" />
          </div>
          <div className="space-y-1">
            <p className="text-base font-semibold">
              {customerName ? "Nog geen blogs" : "Geen blogs zonder klant"}
            </p>
            <p className="max-w-xl text-[13px] text-muted-foreground">
              {customerName
                ? `Nog geen blogs voor ${customerName}. Upload een CSV bestand om te starten.`
                : "Er zijn geen blogs zonder klant."}
            </p>
          </div>
          <Button asChild className="font-semibold">
            <Link href="/dashboard/blogs/upload">
              <Upload />
              Blogs aanmaken
            </Link>
          </Button>
        </div>
      )}

      {!errorMessage && blogs.length > 0 && (
        <div className="space-y-4">
          <BlogsBatchPublishList
            key={`${scope}|${customerFilter ?? ""}|${createdDate.createdOn ?? ""}`}
            blogs={blogs}
            totalBlogs={totalBlogs}
            initialView={initialView}
            filters={{
              scope,
              customerWebsiteId: customerFilter,
              createdFrom: createdDate.createdFrom,
              createdTo: createdDate.createdTo,
            }}
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-[13px] text-muted-foreground tabular-nums">
              Pagina {page} van {totalPages} · {totalBlogs} blog
              {totalBlogs === 1 ? "" : "s"}
            </p>
            <div className="flex items-center gap-2">
              <PaginationLink
                href={buildPageHref(page - 1, scope, customerFilter, createdDate)}
                label="Vorige"
                disabled={!hasPreviousPage}
              />
              <PaginationLink
                href={buildPageHref(page + 1, scope, customerFilter, createdDate)}
                label="Volgende"
                disabled={!hasNextPage}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

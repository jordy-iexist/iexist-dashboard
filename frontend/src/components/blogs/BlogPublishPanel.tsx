"use client"

import Link from "next/link"
import { useCallback, useEffect, useMemo, useState, useTransition } from "react"
import { CheckCircle2 } from "lucide-react"

import { ErrorNote } from "@/components/analytics/states"
import {
  WordPressCategoryPicker,
  isFutureLocalDateTime,
  localDateTimeToIso,
} from "@/components/blogs/WordPressCategoryPicker"
import { checkboxClass, selectClass } from "@/components/klanten/analyses/form-controls"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill, type Tone } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import {
  BlogImage,
  PublicationItem,
  PublishActionResponse,
  WordPressPostStatus,
  WordPressSite,
} from "@/lib/wordpress-types"

type SitesResponse =
  | {
      sites: WordPressSite[]
    }
  | {
      error: string
    }

type PublicationsResponse =
  | {
      publications: PublicationItem[]
    }
  | {
      error: string
    }

type ImagesResponse =
  | {
      images: BlogImage[]
    }
  | {
      error: string
    }

type PublishResponse =
  | PublishActionResponse
  | {
      error: string
    }

function getErrorMessage(payload: unknown, fallback: string) {
  if (!payload || typeof payload !== "object") {
    return fallback
  }
  const error = (payload as { error?: unknown }).error
  if (typeof error === "string" && error.trim().length > 0) {
    return error
  }
  return fallback
}

function statusLabel(status: PublicationItem["status"]) {
  switch (status) {
    case "pending":
      return "In wachtrij"
    case "processing":
      return "Bezig"
    case "succeeded":
      return "Gepubliceerd"
    case "failed":
      return "Mislukt"
    case "blocked_duplicate":
      return "Al gepubliceerd"
    default:
      return status
  }
}

function statusTone(status: PublicationItem["status"]): Tone {
  switch (status) {
    case "succeeded":
      return "green"
    case "failed":
      return "red"
    case "processing":
      return "blue"
    case "pending":
      return "muted"
    case "blocked_duplicate":
      return "amber"
    default:
      return "muted"
  }
}

function wpStatusLabel(status: WordPressPostStatus) {
  switch (status) {
    case "draft":
      return "concept"
    case "publish":
      return "direct gepubliceerd"
    case "future":
      return "ingepland"
    default:
      return status
  }
}

// Statussen waarbij opnieuw publiceren naar dezelfde site alleen een
// duplicaat-blokkade oplevert; die sites selecteren we niet automatisch voor.
const ACTIVE_PUBLICATION_STATUSES: ReadonlySet<PublicationItem["status"]> =
  new Set(["succeeded", "pending", "processing"])

function formatDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return "-"
  }
  return new Intl.DateTimeFormat("nl-NL", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date)
}

export function BlogPublishPanel({
  blogId,
  customerWebsiteId,
}: {
  blogId: string
  customerWebsiteId: string | null
}) {
  const [sites, setSites] = useState<WordPressSite[]>([])
  const [sitesLoaded, setSitesLoaded] = useState(false)
  const [publications, setPublications] = useState<PublicationItem[]>([])
  const [publicationsLoaded, setPublicationsLoaded] = useState(false)
  const [hasPrimaryImage, setHasPrimaryImage] = useState(false)
  const [selectedSiteIds, setSelectedSiteIds] = useState<string[]>([])
  // Zodra de gebruiker de site-selectie zelf aanpast (of publiceert) passen we
  // geen klant-voorselectie meer toe, zodat een handmatige keuze blijft staan.
  const [selectionTouched, setSelectionTouched] = useState(false)
  // Klant waarvoor de voorselectie al is toegepast (undefined = nog geen).
  const [preselectedForCustomer, setPreselectedForCustomer] = useState<
    string | null | undefined
  >(undefined)
  const [wpStatus, setWpStatus] = useState<WordPressPostStatus>("draft")
  const [scheduledAt, setScheduledAt] = useState("")
  const [categoryIdsBySite, setCategoryIdsBySite] = useState<
    Record<string, number[]>
  >({})
  const [isLoading, setIsLoading] = useState(true)
  const [feedback, setFeedback] = useState<{
    type: "success" | "error" | null
    message: string
  }>({ type: null, message: "" })
  const [isPending, startTransition] = useTransition()

  const siteMap = useMemo(() => {
    return new Map(sites.map((site) => [site.id, site]))
  }, [sites])

  const customerSiteIds = useMemo(() => {
    if (!customerWebsiteId) return new Set<string>()
    return new Set(
      sites
        .filter((site) => site.customer_website_ids.includes(customerWebsiteId))
        .map((site) => site.id)
    )
  }, [sites, customerWebsiteId])

  // Voorselectie van de site(s) van de klant: eenmalig per klant, pas als sites
  // en publicaties geladen zijn, en alleen zolang de gebruiker de selectie niet
  // zelf heeft aangeraakt. Wordt tijdens render bijgewerkt (geen effect), zodat
  // een klantwissel via router.refresh() direct de nieuwe voorselectie geeft.
  // Polling en "Vernieuwen" vuren dit niet opnieuw af: de klant is dan al
  // verwerkt.
  if (
    sitesLoaded &&
    publicationsLoaded &&
    !selectionTouched &&
    preselectedForCustomer !== customerWebsiteId
  ) {
    const activeSiteIds = new Set(
      publications
        .filter((publication) =>
          ACTIVE_PUBLICATION_STATUSES.has(publication.status)
        )
        .map((publication) => publication.wordpress_site_id)
    )
    setPreselectedForCustomer(customerWebsiteId)
    setSelectedSiteIds(
      [...customerSiteIds].filter((siteId) => !activeSiteIds.has(siteId))
    )
  }

  const hasInFlightPublications = useMemo(() => {
    return publications.some(
      (publication) =>
        publication.status === "pending" || publication.status === "processing"
    )
  }, [publications])

  const loadSites = useCallback(async () => {
    const response = await fetch("/api/wordpress/sites", {
      method: "GET",
      cache: "no-store",
    })
    const payload = (await response.json().catch(() => null)) as
      | SitesResponse
      | null
    if (!response.ok) {
      throw new Error(getErrorMessage(payload, "Kon WordPress sites niet laden."))
    }
    const nextSites =
      payload && "sites" in payload && Array.isArray(payload.sites)
        ? payload.sites
            .filter((site) => site.is_active)
            .map((site) => ({
              ...site,
              customer_website_ids: Array.isArray(site.customer_website_ids)
                ? site.customer_website_ids
                : [],
            }))
        : []
    setSites(nextSites)
    setSitesLoaded(true)
  }, [])

  const loadPublications = useCallback(async () => {
    const response = await fetch(
      `/api/publications?blog_id=${encodeURIComponent(blogId)}&limit=200`,
      {
        method: "GET",
        cache: "no-store",
      }
    )
    const payload = (await response.json().catch(() => null)) as
      | PublicationsResponse
      | null
    if (!response.ok) {
      throw new Error(getErrorMessage(payload, "Kon publicaties niet laden."))
    }
    const nextPublications =
      payload && "publications" in payload && Array.isArray(payload.publications)
        ? payload.publications
        : []
    setPublications(nextPublications)
    setPublicationsLoaded(true)
  }, [blogId])

  const loadImages = useCallback(async () => {
    const response = await fetch(`/api/blogs/${encodeURIComponent(blogId)}/images`, {
      method: "GET",
      cache: "no-store",
    })
    const payload = (await response.json().catch(() => null)) as
      | ImagesResponse
      | null
    if (!response.ok) {
      throw new Error(getErrorMessage(payload, "Kon afbeeldingen niet laden."))
    }
    const images =
      payload && "images" in payload && Array.isArray(payload.images)
        ? payload.images
        : []
    setHasPrimaryImage(images.some((image) => image.is_primary))
  }, [blogId])

  const refreshData = useCallback(async () => {
    setIsLoading(true)
    try {
      await Promise.all([loadSites(), loadPublications(), loadImages()])
    } finally {
      setIsLoading(false)
    }
  }, [loadImages, loadPublications, loadSites])

  useEffect(() => {
    refreshData().catch((error) => {
      setFeedback({
        type: "error",
        message:
          error instanceof Error
            ? error.message
            : "Kon WordPress gegevens niet laden.",
      })
      setIsLoading(false)
    })
  }, [refreshData])

  useEffect(() => {
    if (!hasInFlightPublications) {
      return
    }

    const interval = window.setInterval(() => {
      loadPublications().catch(() => {
        // silent background polling errors
      })
    }, 8000)

    return () => {
      window.clearInterval(interval)
    }
  }, [hasInFlightPublications, loadPublications])

  const toggleSite = (siteId: string, checked: boolean) => {
    setSelectionTouched(true)
    setSelectedSiteIds((current) => {
      if (checked) {
        return current.includes(siteId) ? current : [...current, siteId]
      }
      return current.filter((value) => value !== siteId)
    })
  }

  const scheduleError =
    wpStatus === "future"
      ? !scheduledAt
        ? "Kies een datum en tijd om in te plannen."
        : !isFutureLocalDateTime(scheduledAt)
          ? "De geplande datum moet in de toekomst liggen."
          : null
      : null

  const publishToSelectedSites = () => {
    setFeedback({ type: null, message: "" })
    startTransition(async () => {
      try {
        const response = await fetch(`/api/blogs/${blogId}/publish`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            site_ids: selectedSiteIds,
            wp_status: wpStatus,
            scheduled_at:
              wpStatus === "publish" ? null : localDateTimeToIso(scheduledAt),
            category_ids_by_site: Object.fromEntries(
              selectedSiteIds.map((siteId) => [
                siteId,
                categoryIdsBySite[siteId] ?? [],
              ])
            ),
          }),
        })
        const payload = (await response.json().catch(() => null)) as
          | PublishResponse
          | null
        if (!response.ok) {
          throw new Error(getErrorMessage(payload, "Publiceren is mislukt."))
        }

        if (!payload || !("requested" in payload)) {
          throw new Error("Onverwachte response van server.")
        }

        const blockedPart =
          payload.blocked_duplicates > 0
            ? `, ${payload.blocked_duplicates} al eerder gepubliceerd`
            : ""
        setFeedback({
          type: "success",
          message: `${payload.queued} publicatie(s) gestart${blockedPart}.`,
        })
        setSelectionTouched(true)
        setSelectedSiteIds([])
        setCategoryIdsBySite({})
        setScheduledAt("")
        await loadPublications()
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error ? error.message : "Publiceren is mislukt.",
        })
      }
    })
  }

  return (
    <ResultCard
      id="blog-publiceren"
      title="Publiceer naar WordPress"
      description={
        <>
          Kies één of meerdere sites om deze blog als{" "}
          {wpStatus === "draft"
            ? "concept"
            : wpStatus === "future"
              ? "ingeplande post"
              : "gepubliceerd"}{" "}
          te plaatsen.
          <span className="mt-1 block text-xs">
            {hasPrimaryImage
              ? "Primaire afbeelding beschikbaar voor featured image."
              : "Nog geen primaire afbeelding: publicatie gaat door zonder uitgelichte afbeelding."}
          </span>
        </>
      }
    >
      {feedback.message &&
        (feedback.type === "success" ? (
          <Notice
            tone="neutral"
            icon={
              <CheckCircle2
                className="size-4 shrink-0 text-green-600 dark:text-green-400"
                aria-hidden="true"
              />
            }
          >
            {feedback.message}
          </Notice>
        ) : (
          <ErrorNote>{feedback.message}</ErrorNote>
        ))}

      <div className="space-y-4">
        {isLoading ? (
          <p className="text-sm text-muted-foreground">WordPress sites laden...</p>
        ) : sites.length === 0 ? (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            Geen actieve WordPress sites. Voeg eerst sites toe in{" "}
            <Link
              href="/dashboard/settings/wordpress"
              className="font-medium text-foreground underline underline-offset-2"
            >
              Instellingen
            </Link>
            .
          </p>
        ) : (
          <div className="divide-y rounded-lg border">
            {sites.map((site) => (
              <div key={site.id} className="px-3 text-sm">
                <label className="flex cursor-pointer items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0 space-y-0.5">
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
                      <span className="min-w-0 break-words">{site.name}</span>
                      {customerSiteIds.has(site.id) && (
                        <Pill>Site van deze klant</Pill>
                      )}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">
                      {site.base_url}
                    </p>
                  </div>
                  <input
                    type="checkbox"
                    className={checkboxClass}
                    checked={selectedSiteIds.includes(site.id)}
                    onChange={(event) => toggleSite(site.id, event.target.checked)}
                    disabled={isPending}
                  />
                </label>
                {selectedSiteIds.includes(site.id) && (
                  <div className="pb-3">
                    <WordPressCategoryPicker
                      siteId={site.id}
                      selectedIds={categoryIdsBySite[site.id] ?? []}
                      onChange={(ids) => {
                        setSelectionTouched(true)
                        setCategoryIdsBySite((current) => ({
                          ...current,
                          [site.id]: ids,
                        }))
                      }}
                      disabled={isPending}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        <div className="grid gap-3">
          <label className="grid gap-1.5 text-sm">
            <span className="text-xs text-muted-foreground">Status:</span>
            <select
              value={wpStatus}
              onChange={(event) =>
                setWpStatus(event.target.value as WordPressPostStatus)
              }
              disabled={isPending}
              className={selectClass}
            >
              <option value="draft">Concept (draft)</option>
              <option value="publish">Direct publiceren (publish)</option>
              <option value="future">Inplannen (future)</option>
            </select>
          </label>
          {wpStatus !== "publish" && (
            <label className="grid gap-1.5 text-sm">
              <span className="text-xs text-muted-foreground">
                {wpStatus === "future" ? "Publiceren op:" : "Postdatum:"}
              </span>
              <input
                type="datetime-local"
                value={scheduledAt}
                onChange={(event) => setScheduledAt(event.target.value)}
                disabled={isPending}
                className={cn(
                  selectClass,
                  "dark:scheme-dark",
                  scheduleError &&
                    selectedSiteIds.length > 0 &&
                    "border-amber-400 dark:border-amber-500/60"
                )}
              />
            </label>
          )}
          {scheduleError && selectedSiteIds.length > 0 && (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              {scheduleError}
            </p>
          )}
          <Button
            className="w-full font-semibold"
            onClick={publishToSelectedSites}
            disabled={
              isPending || selectedSiteIds.length === 0 || Boolean(scheduleError)
            }
          >
            {isPending
              ? "Publiceren..."
              : wpStatus === "future"
                ? "Plan in op geselecteerde sites"
                : "Publiceer geselecteerde sites"}
          </Button>
        </div>
      </div>

      <div className="space-y-3 border-t pt-4">
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold">Publicatiegeschiedenis</h3>
          <Button variant="outline" size="sm" onClick={() => refreshData()} disabled={isPending}>
            Vernieuwen
          </Button>
        </div>

        {publications.length === 0 ? (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            Deze blog is nog niet naar WordPress gepost.
          </p>
        ) : (
          <div className="divide-y">
            {publications.map((publication) => {
              const site = siteMap.get(publication.wordpress_site_id)
              return (
                <article
                  key={publication.id}
                  className="py-2.5 text-[13px] first:pt-0"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="min-w-0 font-medium break-words">
                      {site?.name || publication.wordpress_site_id}
                    </p>
                    <Pill tone={statusTone(publication.status)}>
                      {statusLabel(publication.status)}
                    </Pill>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {formatDate(publication.created_at)} · {wpStatusLabel(publication.wp_status)}
                    {publication.scheduled_at &&
                      ` · ${publication.wp_status === "future" ? "gepland op" : "postdatum"} ${formatDate(publication.scheduled_at)}`}
                    {publication.wp_category_ids.length > 0 &&
                      ` · ${publication.wp_category_ids.length} categorie(ën)`}
                  </p>
                  {publication.wp_post_url && (
                    <p className="mt-1">
                      <a
                        href={publication.wp_post_url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="text-xs font-semibold text-primary underline-offset-2 hover:underline"
                      >
                        Open WordPress post
                      </a>
                    </p>
                  )}
                  {publication.error_message && (
                    <p className="mt-1 text-xs break-words text-red-700 dark:text-red-400">
                      {publication.error_message}
                    </p>
                  )}
                  {publication.warning_message && (
                    <p className="mt-1 text-xs break-words text-amber-700 dark:text-amber-400">
                      {publication.warning_message}
                    </p>
                  )}
                  {publication.wp_media_id && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      WP media id: {publication.wp_media_id}
                    </p>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </div>
    </ResultCard>
  )
}

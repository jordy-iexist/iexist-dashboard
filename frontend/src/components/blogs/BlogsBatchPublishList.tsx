"use client"

import Link from "next/link"
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
} from "react"
import { useRouter } from "next/navigation"
import { Check, CircleCheck, LayoutGrid, Link2, List, Users } from "lucide-react"

import {
  WordPressCategoryPicker,
  isFutureLocalDateTime,
  localDateTimeToIso,
} from "@/components/blogs/WordPressCategoryPicker"
import { WordPressSiteMultiSelect } from "@/components/blogs/WordPressSiteMultiSelect"
import { ErrorNote, Notice } from "@/components/analytics/states"
import { checkboxClass, selectClass } from "@/components/klanten/analyses/form-controls"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { type BlogsIdsResponse } from "@/lib/blog-types"
import { BLOGS_VIEW_COOKIE, type BlogsView } from "@/lib/blogs-view"
import { cn } from "@/lib/utils"
import {
  PublishActionResponse,
  WordPressPostStatus,
  WordPressSite,
} from "@/lib/wordpress-types"

type PublishSummary = {
  total: number
  succeeded: number
  failed: number
  pending: number
  processing: number
}

export type BlogListItem = {
  id: string
  shareToken: string
  title: string
  createdDate: string
  filename: string
  words: string
  anchor1: string
  anchor2: string
  preview: string
  publication: PublishSummary
  published_at: string | null
  placedDate: string | null
  isPublic: boolean
  isOwner: boolean
  customerName: string | null
  customerWebsiteId: string | null
}

type SitesResponse =
  | {
      sites: WordPressSite[]
    }
  | {
      error: string
    }

type BatchResponse =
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

export type BlogListFilters = {
  scope: string
  customerWebsiteId: string | null
  createdFrom: string | null
  createdTo: string | null
}

type SelectedBlogInfo = {
  shareToken: string
  isOwner: boolean
  isPublic: boolean
  customerWebsiteId: string | null
}

type BlogPublishOptions = {
  siteIds: string[]
  scheduledAt: string
  categoryIdsBySite: Record<string, number[]>
}

const EMPTY_PUBLISH_OPTIONS: BlogPublishOptions = {
  siteIds: [],
  scheduledAt: "",
  categoryIdsBySite: {},
}

// 1 jaar; de weergavekeuze is een blijvende voorkeur.
const VIEW_COOKIE_MAX_AGE = 60 * 60 * 24 * 365

const VIEW_OPTIONS: { value: BlogsView; label: string; icon: typeof List }[] = [
  { value: "list", label: "Lijst", icon: List },
  { value: "grid", label: "Kaarten", icon: LayoutGrid },
]

const LIST_COLUMNS: {
  label: string
  width?: number
  srOnly?: boolean
  align?: "right"
}[] = [
  { label: "Selecteren", width: 40, srOnly: true },
  { label: "Titel" },
  { label: "Klant", width: 160 },
  { label: "Aangemaakt", width: 150 },
  { label: "Geplaatst", width: 220 },
  { label: "Acties", width: 130, srOnly: true, align: "right" },
]

const td = "px-2 py-3 align-middle"

export function BlogsBatchPublishList({
  blogs,
  totalBlogs,
  filters,
  initialView,
}: {
  blogs: BlogListItem[]
  totalBlogs: number
  filters: BlogListFilters
  initialView: BlogsView
}) {
  const router = useRouter()
  const [view, setView] = useState<BlogsView>(initialView)
  const [selectedBlogs, setSelectedBlogs] = useState<
    Record<string, SelectedBlogInfo>
  >({})
  const [isSelectingAll, setIsSelectingAll] = useState(false)
  const [wpStatus, setWpStatus] = useState<WordPressPostStatus>("draft")
  const [publishOptions, setPublishOptions] = useState<
    Record<string, BlogPublishOptions>
  >({})
  const [sites, setSites] = useState<WordPressSite[]>([])
  const [showBatchPanel, setShowBatchPanel] = useState(false)
  const [feedback, setFeedback] = useState<{
    type: "success" | "error" | null
    message: string
  }>({ type: null, message: "" })
  const [copiedShareBlogId, setCopiedShareBlogId] = useState<string | null>(null)
  const [copiedSelection, setCopiedSelection] = useState(false)
  const [placedOverrides, setPlacedOverrides] = useState<
    Record<string, { isPublished: boolean; placedDate: string | null }>
  >({})
  const [savingPlacedIds, setSavingPlacedIds] = useState<Record<string, boolean>>({})
  const [isPending, startTransition] = useTransition()
  const pollingIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const copyResetTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const copySelectionResetTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(
    null
  )

  // Stop polling wanneer er geen in-flight publicaties meer zijn
  const hasInFlightPublications = useMemo(
    () =>
      blogs.some(
        (blog) =>
          (blog.publication?.pending ?? 0) > 0 ||
          (blog.publication?.processing ?? 0) > 0
      ),
    [blogs]
  )

  // Start/stop polling op basis van in-flight publicaties
  useEffect(() => {
    if (hasInFlightPublications) {
      if (!pollingIntervalRef.current) {
        pollingIntervalRef.current = setInterval(() => {
          router.refresh()
        }, 8000)
      }
    } else {
      if (pollingIntervalRef.current) {
        clearInterval(pollingIntervalRef.current)
        pollingIntervalRef.current = null
      }
    }
  }, [hasInFlightPublications, router])

  // Ruim polling interval op bij unmount
  useEffect(() => {
    return () => {
      if (pollingIntervalRef.current) {
        clearInterval(pollingIntervalRef.current)
        pollingIntervalRef.current = null
      }
      if (copyResetTimeoutRef.current) {
        clearTimeout(copyResetTimeoutRef.current)
        copyResetTimeoutRef.current = null
      }
      if (copySelectionResetTimeoutRef.current) {
        clearTimeout(copySelectionResetTimeoutRef.current)
        copySelectionResetTimeoutRef.current = null
      }
    }
  }, [])

  // Houd de metadata van geselecteerde blogs (isPublic/isOwner/klant) in sync met verse
  // serverdata na router.refresh(), zodat de deel/ontdeel-keuze niet op een stale
  // snapshot draait.
  useEffect(() => {
    setSelectedBlogs((current) => {
      if (Object.keys(current).length === 0) return current
      let changed = false
      const next = { ...current }
      for (const blog of blogs) {
        const selected = next[blog.id]
        if (
          selected &&
          (selected.isPublic !== blog.isPublic ||
            selected.isOwner !== blog.isOwner ||
            selected.customerWebsiteId !== blog.customerWebsiteId)
        ) {
          next[blog.id] = {
            ...selected,
            isPublic: blog.isPublic,
            isOwner: blog.isOwner,
            customerWebsiteId: blog.customerWebsiteId,
          }
          changed = true
        }
      }
      return changed ? next : current
    })
  }, [blogs])

  // Zodra verse serverdata de optimistische geplaatst-status bevestigt (na
  // router.refresh()), laten we de lokale override los.
  useEffect(() => {
    setPlacedOverrides((current) => {
      if (Object.keys(current).length === 0) return current
      let changed = false
      const next = { ...current }
      for (const blog of blogs) {
        const override = next[blog.id]
        if (override && override.isPublished === Boolean(blog.published_at)) {
          delete next[blog.id]
          changed = true
        }
      }
      return changed ? next : current
    })
  }, [blogs])

  const selectedCount = useMemo(
    () => Object.keys(selectedBlogs).length,
    [selectedBlogs]
  )

  const ownedSelectedIds = useMemo(
    () =>
      Object.entries(selectedBlogs)
        .filter(([, info]) => info.isOwner)
        .map(([id]) => id),
    [selectedBlogs]
  )

  const ownedToShare = useMemo(
    () =>
      Object.entries(selectedBlogs)
        .filter(([, info]) => info.isOwner && !info.isPublic)
        .map(([id]) => id),
    [selectedBlogs]
  )

  const ownedToUnshare = useMemo(
    () =>
      Object.entries(selectedBlogs)
        .filter(([, info]) => info.isOwner && info.isPublic)
        .map(([id]) => id),
    [selectedBlogs]
  )

  const sharedSelectedCount = selectedCount - ownedSelectedIds.length

  const blogTitles = useMemo(
    () => new Map(blogs.map((blog) => [blog.id, blog.title])),
    [blogs]
  )

  const sitesById = useMemo(
    () => new Map(sites.map((site) => [site.id, site])),
    [sites]
  )

  // Actieve sites per klant (customer_website_id -> site ids), voor de
  // voorselectie van de site van de klant van een blog.
  const siteIdsByCustomer = useMemo(() => {
    const map = new Map<string, string[]>()
    for (const site of sites) {
      for (const customerId of site.customer_website_ids) {
        const siteIds = map.get(customerId)
        if (siteIds) {
          siteIds.push(site.id)
        } else {
          map.set(customerId, [site.id])
        }
      }
    }
    return map
  }, [sites])

  // Standaardopties voor een blog die de gebruiker nog niet heeft aangeraakt:
  // de site(s) van de klant van die blog staan voorgeselecteerd.
  const defaultOptionsFor = useCallback(
    (blogId: string): BlogPublishOptions => {
      const customerId = selectedBlogs[blogId]?.customerWebsiteId
      const siteIds = customerId ? siteIdsByCustomer.get(customerId) : undefined
      return siteIds
        ? { ...EMPTY_PUBLISH_OPTIONS, siteIds: [...siteIds] }
        : EMPTY_PUBLISH_OPTIONS
    },
    [selectedBlogs, siteIdsByCustomer]
  )

  // Een entry in publishOptions betekent dat de gebruiker deze blog heeft
  // aangeraakt; die wint altijd (ook met een lege site-selectie) van de
  // afgeleide standaard.
  const optionsFor = useCallback(
    (blogId: string): BlogPublishOptions =>
      publishOptions[blogId] ?? defaultOptionsFor(blogId),
    [publishOptions, defaultOptionsFor]
  )

  const missingSiteCount = useMemo(
    () =>
      ownedSelectedIds.filter((blogId) => optionsFor(blogId).siteIds.length === 0)
        .length,
    [ownedSelectedIds, optionsFor]
  )

  const missingScheduleCount = useMemo(() => {
    if (wpStatus !== "future") return 0
    return ownedSelectedIds.filter(
      (blogId) => !isFutureLocalDateTime(optionsFor(blogId).scheduledAt)
    ).length
  }, [ownedSelectedIds, optionsFor, wpStatus])

  const updatePublishOptions = (
    blogId: string,
    update: (current: BlogPublishOptions) => BlogPublishOptions
  ) => {
    setPublishOptions((current) => ({
      ...current,
      [blogId]: update(current[blogId] ?? defaultOptionsFor(blogId)),
    }))
  }

  const applyOptionsToAll = (sourceBlogId: string) => {
    const source = optionsFor(sourceBlogId)
    setPublishOptions((current) => {
      const next = { ...current }
      for (const blogId of ownedSelectedIds) {
        next[blogId] = {
          siteIds: [...source.siteIds],
          scheduledAt: source.scheduledAt,
          categoryIdsBySite: { ...source.categoryIdsBySite },
        }
      }
      return next
    })
  }

  const allSelected = totalBlogs > 0 && selectedCount >= totalBlogs

  const toggleBlogSelection = (blog: BlogListItem, checked: boolean) => {
    setSelectedBlogs((current) => {
      if (checked) {
        return {
          ...current,
          [blog.id]: {
            shareToken: blog.shareToken,
            isOwner: blog.isOwner,
            isPublic: blog.isPublic,
            customerWebsiteId: blog.customerWebsiteId,
          },
        }
      }
      const next = { ...current }
      delete next[blog.id]
      return next
    })
  }

  const toggleSelectAll = (checked: boolean) => {
    if (!checked) {
      setSelectedBlogs({})
      return
    }

    setFeedback({ type: null, message: "" })
    setIsSelectingAll(true)
    void (async () => {
      try {
        const params = new URLSearchParams()
        if (filters.scope !== "all") {
          params.set("scope", filters.scope)
        }
        if (filters.customerWebsiteId) {
          params.set("customer_website_id", filters.customerWebsiteId)
        }
        if (filters.createdFrom) {
          params.set("created_from", filters.createdFrom)
        }
        if (filters.createdTo) {
          params.set("created_to", filters.createdTo)
        }
        const query = params.toString()
        const response = await fetch(
          query ? `/api/blogs/ids?${query}` : "/api/blogs/ids",
          { method: "GET", cache: "no-store" }
        )
        const payload = (await response.json().catch(() => null)) as
          | BlogsIdsResponse
          | { error: string }
          | null
        if (!response.ok || !payload || !("blogs" in payload)) {
          throw new Error(getErrorMessage(payload, "Kon selectie niet ophalen."))
        }
        const next: Record<string, SelectedBlogInfo> = {}
        for (const item of payload.blogs) {
          next[item.id] = {
            shareToken: item.share_token,
            isOwner: item.is_owner,
            isPublic: item.is_public ?? false,
            customerWebsiteId: item.customer_website_id ?? null,
          }
        }
        setSelectedBlogs(next)
        if (payload.blogs.length < totalBlogs) {
          setFeedback({
            type: "error",
            message: `Selectie beperkt tot ${payload.blogs.length} van ${totalBlogs} blogs.`,
          })
        }
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error ? error.message : "Kon selectie niet ophalen.",
        })
      } finally {
        setIsSelectingAll(false)
      }
    })()
  }

  const toggleBlogSite = (blogId: string, siteId: string, checked: boolean) => {
    updatePublishOptions(blogId, (current) => {
      if (checked) {
        return current.siteIds.includes(siteId)
          ? current
          : { ...current, siteIds: [...current.siteIds, siteId] }
      }
      const categoryIdsBySite = { ...current.categoryIdsBySite }
      delete categoryIdsBySite[siteId]
      return {
        ...current,
        siteIds: current.siteIds.filter((value) => value !== siteId),
        categoryIdsBySite,
      }
    })
  }

  const openBatchPanel = () => {
    setFeedback({ type: null, message: "" })
    setShowBatchPanel(true)

    if (sites.length > 0) {
      return
    }

    startTransition(async () => {
      try {
        const response = await fetch("/api/wordpress/sites", {
          method: "GET",
          cache: "no-store",
        })
        const payload = (await response.json().catch(() => null)) as
          | SitesResponse
          | null
        if (!response.ok) {
          throw new Error(
            getErrorMessage(payload, "Kon WordPress sites niet ophalen.")
          )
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
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error
              ? error.message
              : "Kon WordPress sites niet ophalen.",
        })
      }
    })
  }

  const copyShareLink = async (blog: BlogListItem) => {
    try {
      await navigator.clipboard.writeText(
        `${window.location.origin}/share/${blog.shareToken}`
      )
      setFeedback({ type: null, message: "" })
      setCopiedShareBlogId(blog.id)
      if (copyResetTimeoutRef.current) {
        clearTimeout(copyResetTimeoutRef.current)
      }
      copyResetTimeoutRef.current = setTimeout(() => {
        setCopiedShareBlogId(null)
        copyResetTimeoutRef.current = null
      }, 1500)
    } catch {
      setFeedback({
        type: "error",
        message: "Kopiëren naar klembord is mislukt.",
      })
    }
  }

  const copySelectionLinks = async () => {
    const links = Object.values(selectedBlogs).map(
      (info) => `${window.location.origin}/share/${info.shareToken}`
    )
    if (links.length === 0) return
    try {
      await navigator.clipboard.writeText(links.join("\n"))
      setFeedback({ type: null, message: "" })
      setCopiedSelection(true)
      if (copySelectionResetTimeoutRef.current) {
        clearTimeout(copySelectionResetTimeoutRef.current)
      }
      copySelectionResetTimeoutRef.current = setTimeout(() => {
        setCopiedSelection(false)
        copySelectionResetTimeoutRef.current = null
      }, 1500)
    } catch {
      setFeedback({
        type: "error",
        message: "Kopiëren naar klembord is mislukt.",
      })
    }
  }

  const changeView = (next: BlogsView) => {
    setView(next)
    document.cookie = `${BLOGS_VIEW_COOKIE}=${next}; path=/; max-age=${VIEW_COOKIE_MAX_AGE}`
  }

  // Optimistische override gaat voor op de serverdata totdat die bevestigd is.
  const getPlacedState = (blog: BlogListItem) => {
    const placedOverride = placedOverrides[blog.id]
    return {
      isPlaced: placedOverride
        ? placedOverride.isPublished
        : Boolean(blog.published_at),
      placedDate: placedOverride ? placedOverride.placedDate : blog.placedDate,
      isSavingPlaced: Boolean(savingPlacedIds[blog.id]),
    }
  }

  const togglePlaced = (blog: BlogListItem, checked: boolean) => {
    if (!blog.isOwner) return
    const previousOverride = placedOverrides[blog.id]
    setFeedback({ type: null, message: "" })
    setPlacedOverrides((current) => ({
      ...current,
      [blog.id]: { isPublished: checked, placedDate: checked ? blog.placedDate : null },
    }))
    setSavingPlacedIds((current) => ({ ...current, [blog.id]: true }))
    void (async () => {
      try {
        const response = await fetch(`/api/blogs/${blog.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_published: checked }),
        })
        const payload = await response.json().catch(() => null)
        if (!response.ok) {
          throw new Error(
            getErrorMessage(payload, "Geplaatst-status aanpassen is mislukt.")
          )
        }
        router.refresh()
      } catch (error) {
        setPlacedOverrides((current) => {
          const next = { ...current }
          if (previousOverride) {
            next[blog.id] = previousOverride
          } else {
            delete next[blog.id]
          }
          return next
        })
        setFeedback({
          type: "error",
          message:
            error instanceof Error
              ? error.message
              : "Geplaatst-status aanpassen is mislukt.",
        })
      } finally {
        setSavingPlacedIds((current) => {
          const next = { ...current }
          delete next[blog.id]
          return next
        })
      }
    })()
  }

  const deleteBatch = () => {
    if (ownedSelectedIds.length === 0) return
    const confirmed = window.confirm(
      `Weet je zeker dat je ${ownedSelectedIds.length} blog(s) wilt verwijderen? Dit kan niet ongedaan gemaakt worden.`
    )
    if (!confirmed) return

    setFeedback({ type: null, message: "" })
    startTransition(async () => {
      try {
        const response = await fetch("/api/blogs/delete/batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ blog_ids: ownedSelectedIds }),
        })
        const payload = (await response.json().catch(() => null)) as
          | { deleted: number; missing: string[]; error?: string }
          | null
        if (!response.ok) {
          throw new Error(getErrorMessage(payload, "Batch verwijderen is mislukt."))
        }
        setFeedback({
          type: "success",
          message: `${payload?.deleted ?? 0} blog(s) verwijderd.`,
        })
        setSelectedBlogs({})
        setShowBatchPanel(false)
        router.refresh()
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error ? error.message : "Batch verwijderen is mislukt.",
        })
      }
    })
  }

  const shareBatch = () => {
    if (ownedToShare.length === 0 && ownedToUnshare.length === 0) return
    setFeedback({ type: null, message: "" })
    startTransition(async () => {
      try {
        const calls: Promise<Response>[] = []
        if (ownedToShare.length > 0) {
          calls.push(
            fetch("/api/blogs/share/batch", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ blog_ids: ownedToShare, is_public: true }),
            })
          )
        }
        if (ownedToUnshare.length > 0) {
          calls.push(
            fetch("/api/blogs/share/batch", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ blog_ids: ownedToUnshare, is_public: false }),
            })
          )
        }
        const responses = await Promise.all(calls)
        for (const r of responses) {
          if (!r.ok) {
            const payload = await r.json().catch(() => null)
            throw new Error(getErrorMessage(payload, "Deling bijwerken is mislukt."))
          }
        }
        const parts: string[] = []
        if (ownedToShare.length > 0) parts.push(`${ownedToShare.length} gedeeld`)
        if (ownedToUnshare.length > 0) parts.push(`${ownedToUnshare.length} niet meer gedeeld`)
        setFeedback({ type: "success", message: `${parts.join(", ")} met team.` })
        router.refresh()
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error ? error.message : "Deling bijwerken is mislukt.",
        })
      }
    })
  }

  const publishBatch = () => {
    setFeedback({ type: null, message: "" })
    startTransition(async () => {
      try {
        const response = await fetch("/api/blogs/publish/batch", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            blog_ids: ownedSelectedIds,
            wp_status: wpStatus,
            items: ownedSelectedIds.map((blogId) => {
              const options = optionsFor(blogId)
              return {
                blog_id: blogId,
                site_ids: options.siteIds,
                scheduled_at:
                  wpStatus === "publish"
                    ? null
                    : localDateTimeToIso(options.scheduledAt),
                category_ids_by_site: Object.fromEntries(
                  options.siteIds.map((siteId) => [
                    siteId,
                    options.categoryIdsBySite[siteId] ?? [],
                  ])
                ),
              }
            }),
          }),
        })
        const payload = (await response.json().catch(() => null)) as
          | BatchResponse
          | null
        if (!response.ok) {
          throw new Error(getErrorMessage(payload, "Batch publiceren is mislukt."))
        }
        if (!payload || !("requested" in payload)) {
          throw new Error("Onverwachte response van server.")
        }

        const blockedText =
          payload.blocked_duplicates > 0
            ? `, ${payload.blocked_duplicates} duplicaten overgeslagen`
            : ""
        setFeedback({
          type: "success",
          message: `${payload.queued} publicaties gestart${blockedText}.`,
        })
        setSelectedBlogs({})
        setPublishOptions({})
        router.refresh()
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error ? error.message : "Batch publiceren is mislukt.",
        })
      }
    })
  }

  return (
    <div className="space-y-4">
      <section
        aria-label="Selectie en publiceren"
        className="flex flex-col gap-4 rounded-xl border bg-card px-4 py-4 sm:px-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="inline-flex items-center gap-2 text-sm font-medium">
            <input
              type="checkbox"
              className={checkboxClass}
              checked={allSelected}
              ref={(element) => {
                if (element) {
                  element.indeterminate = selectedCount > 0 && !allSelected
                }
              }}
              onChange={(event) => toggleSelectAll(event.target.checked)}
              disabled={isSelectingAll}
            />
            {isSelectingAll
              ? "Selecteren..."
              : `Selecteer alle ${totalBlogs} blogs`}
            {selectedCount > 0 && (
              <span className="font-normal text-muted-foreground">
                ({selectedCount} geselecteerd)
              </span>
            )}
          </label>

          <div className="flex flex-wrap items-center gap-2">
            <div
              role="group"
              aria-label="Weergave"
              className="inline-flex items-center gap-0.5 rounded-full border bg-card p-0.5"
            >
              {VIEW_OPTIONS.map((option) => {
                const Icon = option.icon
                const isActive = view === option.value
                return (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => changeView(option.value)}
                    aria-pressed={isActive}
                    aria-label={option.label}
                    title={option.label}
                    className={cn(
                      "inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none [&_svg]:size-4",
                      isActive
                        ? "bg-foreground text-background"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground"
                    )}
                  >
                    <Icon aria-hidden="true" />
                    <span className="hidden sm:inline">{option.label}</span>
                  </button>
                )
              })}
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={copySelectionLinks}
              disabled={selectedCount === 0}
              aria-label={
                copiedSelection
                  ? "Deel-links gekopieerd"
                  : "Kopieer deel-links van selectie"
              }
              title={
                copiedSelection
                  ? "Deel-links gekopieerd"
                  : "Kopieer deel-links van selectie"
              }
            >
              {copiedSelection ? <Check /> : <Link2 />}
              Kopieer links ({selectedCount})
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={shareBatch}
              disabled={ownedSelectedIds.length === 0 || isPending}
            >
              <Users />
              Deel met team ({ownedSelectedIds.length})
            </Button>
            <Button
              size="sm"
              className="font-semibold"
              onClick={openBatchPanel}
              disabled={ownedSelectedIds.length === 0 || isPending}
            >
              Publiceer selectie ({ownedSelectedIds.length})
            </Button>
            {ownedSelectedIds.length > 0 && (
              <Button
                variant="destructive"
                size="sm"
                onClick={deleteBatch}
                disabled={isPending}
              >
                {isPending ? "Verwijderen..." : `Verwijder selectie (${ownedSelectedIds.length})`}
              </Button>
            )}
          </div>
        </div>

        {sharedSelectedCount > 0 && (
          <p className="text-[13px] text-muted-foreground">
            {sharedSelectedCount} geselecteerde blog
            {sharedSelectedCount === 1 ? " is" : "s zijn"} gedeeld met jou; voor
            gedeelde blogs is alleen kopiëren mogelijk.
          </p>
        )}

        {showBatchPanel && (
          <div className="space-y-4 border-t pt-4">
            {sites.length === 0 ? (
              <Notice>
                Geen actieve WordPress sites gevonden. Voeg eerst sites toe in{" "}
                <Link
                  href="/dashboard/settings/wordpress"
                  className="font-medium text-foreground underline underline-offset-2"
                >
                  Instellingen
                </Link>
                .
              </Notice>
            ) : (
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-sm">
                  <span className="text-muted-foreground">Status:</span>
                  <select
                    value={wpStatus}
                    onChange={(event) =>
                      setWpStatus(event.target.value as WordPressPostStatus)
                    }
                    disabled={isPending}
                    className={cn(selectClass, "w-auto")}
                  >
                    <option value="draft">Concept (draft)</option>
                    <option value="publish">Direct publiceren (publish)</option>
                    <option value="future">Inplannen (future)</option>
                  </select>
                </label>
              </div>
            )}

            {ownedSelectedIds.length > 0 && sites.length > 0 && (
              <div className="space-y-2">
                <p className="text-sm font-medium">
                  {wpStatus === "publish"
                    ? "Sites en categorieën per blog"
                    : "Sites, datum en categorieën per blog"}
                </p>
                <div className="max-h-[32rem] divide-y overflow-y-auto rounded-lg border px-4 py-1">
                  {ownedSelectedIds.map((blogId) => {
                    const options = optionsFor(blogId)
                    const needsDate =
                      wpStatus === "future" &&
                      !isFutureLocalDateTime(options.scheduledAt)
                    const blogSites = options.siteIds
                      .map((siteId) => sitesById.get(siteId))
                      .filter((site): site is WordPressSite => Boolean(site))
                    return (
                      <div
                        key={blogId}
                        className="space-y-2 py-3"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="min-w-0 flex-1 truncate text-sm font-medium">
                            {blogTitles.get(blogId) ?? `Blog ${blogId.slice(0, 8)}`}
                          </p>
                          {wpStatus !== "publish" && (
                            <label className="flex items-center gap-2 text-xs">
                              <span className="text-muted-foreground">
                                {wpStatus === "future" ? "Publiceren op:" : "Postdatum:"}
                              </span>
                              <input
                                type="datetime-local"
                                value={options.scheduledAt}
                                onChange={(event) =>
                                  updatePublishOptions(blogId, (current) => ({
                                    ...current,
                                    scheduledAt: event.target.value,
                                  }))
                                }
                                disabled={isPending}
                                className={cn(
                                  selectClass,
                                  "h-8 w-auto dark:scheme-dark",
                                  needsDate && "border-amber-400 dark:border-amber-500/60"
                                )}
                              />
                            </label>
                          )}
                          {ownedSelectedIds.length > 1 && (
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => applyOptionsToAll(blogId)}
                              disabled={isPending}
                            >
                              Toepassen op alle
                            </Button>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <WordPressSiteMultiSelect
                            sites={sites}
                            selectedIds={options.siteIds}
                            onToggle={(siteId, checked) =>
                              toggleBlogSite(blogId, siteId, checked)
                            }
                            disabled={isPending}
                          />
                          {blogSites.length === 0 && (
                            <span className="text-xs text-amber-700 dark:text-amber-400">
                              Kies minimaal één site.
                            </span>
                          )}
                        </div>
                        <div className="space-y-2">
                          {blogSites.map((site) => (
                            <WordPressCategoryPicker
                              key={site.id}
                              variant="chips"
                              siteId={site.id}
                              siteName={blogSites.length > 1 ? site.name : undefined}
                              selectedIds={options.categoryIdsBySite[site.id] ?? []}
                              onChange={(ids) =>
                                updatePublishOptions(blogId, (current) => ({
                                  ...current,
                                  categoryIdsBySite: {
                                    ...current.categoryIdsBySite,
                                    [site.id]: ids,
                                  },
                                }))
                              }
                              disabled={isPending}
                            />
                          ))}
                        </div>
                      </div>
                    )
                  })}
                </div>
                {missingSiteCount > 0 && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">
                    {missingSiteCount} blog(s) hebben nog geen WordPress site.
                  </p>
                )}
                {missingScheduleCount > 0 && (
                  <p className="text-xs text-amber-700 dark:text-amber-400">
                    {missingScheduleCount} blog(s) hebben nog geen datum in de
                    toekomst.
                  </p>
                )}
              </div>
            )}

            <div className="flex flex-wrap justify-end gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowBatchPanel(false)}
                disabled={isPending}
              >
                Sluiten
              </Button>
              <Button
                size="sm"
                className="font-semibold"
                onClick={publishBatch}
                disabled={
                  isPending ||
                  ownedSelectedIds.length === 0 ||
                  missingSiteCount > 0 ||
                  missingScheduleCount > 0
                }
              >
                {isPending
                  ? "Publiceren..."
                  : wpStatus === "future"
                    ? "Start batch inplannen"
                    : "Start batch publicatie"}
              </Button>
            </div>
          </div>
        )}

        {feedback.message &&
          (feedback.type === "success" ? (
            <p
              role="status"
              className="flex items-start gap-2 rounded-md border bg-card px-3 py-2 text-sm text-green-700 dark:text-green-400"
            >
              <CircleCheck className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <span>{feedback.message}</span>
            </p>
          ) : (
            <ErrorNote>{feedback.message}</ErrorNote>
          ))}
      </section>

      {view === "list" ? (
        <section
          aria-label="Blogs"
          className="rounded-xl border bg-card px-4 py-4 sm:px-6 sm:py-5"
        >
          <div className="overflow-x-auto">
            <table className="w-full min-w-[920px] table-fixed text-[13px]">
              <colgroup>
                {LIST_COLUMNS.map((column) => (
                  <col
                    key={column.label}
                    style={column.width ? { width: column.width } : undefined}
                  />
                ))}
              </colgroup>
              <thead>
                <tr>
                  {LIST_COLUMNS.map((column) => (
                    <th
                      key={column.label}
                      scope="col"
                      className={cn(
                        "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md",
                        column.align === "right" && "text-right"
                      )}
                    >
                      {column.srOnly ? (
                        <span className="sr-only">{column.label}</span>
                      ) : (
                        column.label
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {blogs.map((blog) => {
                  const { isPlaced, placedDate, isSavingPlaced } = getPlacedState(blog)
                  const isSelected = Boolean(selectedBlogs[blog.id])

                  return (
                    <tr
                      key={blog.id}
                      className={cn(
                        "border-b",
                        isSelected && "bg-blue-50/70 dark:bg-blue-950/30"
                      )}
                    >
                      <td className={td}>
                        <input
                          type="checkbox"
                          className={checkboxClass}
                          checked={isSelected}
                          onChange={(event) =>
                            toggleBlogSelection(blog, event.target.checked)
                          }
                          aria-label={`Selecteer ${blog.title}`}
                        />
                      </td>
                      <td className={cn(td, "max-w-0")}>
                        <div className="flex min-w-0 items-center gap-2">
                          <Link
                            href={`/dashboard/blogs/${blog.id}`}
                            className="truncate font-medium underline-offset-2 hover:underline"
                            title={blog.title}
                          >
                            {blog.title}
                          </Link>
                          {!blog.isOwner && (
                            <Pill tone="blue" className="shrink-0">
                              Gedeeld met jou
                            </Pill>
                          )}
                          {blog.isOwner && blog.isPublic && (
                            <Pill tone="blue" className="shrink-0">
                              Gedeeld
                            </Pill>
                          )}
                        </div>
                      </td>
                      <td className={cn(td, "max-w-0")}>
                        {blog.customerName ? (
                          <Pill className="max-w-full">
                            <span className="min-w-0 truncate" title={blog.customerName}>
                              {blog.customerName}
                            </span>
                          </Pill>
                        ) : (
                          <span className="text-muted-foreground">-</span>
                        )}
                      </td>
                      <td className={cn(td, "whitespace-nowrap text-muted-foreground tabular-nums")}>
                        {blog.createdDate}
                      </td>
                      <td className={td}>
                        <label
                          className="inline-flex items-center gap-2"
                          title={
                            blog.isOwner
                              ? undefined
                              : "Alleen de eigenaar kan dit aanpassen."
                          }
                        >
                          <input
                            type="checkbox"
                            className={checkboxClass}
                            checked={isPlaced}
                            disabled={!blog.isOwner || isSavingPlaced}
                            onChange={(event) =>
                              togglePlaced(blog, event.target.checked)
                            }
                          />
                          <span
                            className={
                              isPlaced
                                ? "text-green-700 dark:text-green-400"
                                : "text-muted-foreground"
                            }
                          >
                            {isPlaced
                              ? placedDate
                                ? `Geplaatst op ${placedDate}`
                                : "Geplaatst"
                              : "Niet geplaatst"}
                          </span>
                        </label>
                      </td>
                      <td className={td}>
                        <div className="flex items-center justify-end gap-2">
                          <Link
                            href={`/dashboard/blogs/${blog.id}`}
                            className="font-semibold whitespace-nowrap text-primary underline-offset-2 hover:underline"
                          >
                            Bekijk →
                          </Link>
                          <Button
                            type="button"
                            variant="outline"
                            size="icon-sm"
                            onClick={() => copyShareLink(blog)}
                            aria-label={
                              copiedShareBlogId === blog.id
                                ? "Gekopieerd"
                                : "Kopieer deel-link"
                            }
                            title={
                              copiedShareBlogId === blog.id
                                ? "Gekopieerd"
                                : "Kopieer deel-link"
                            }
                          >
                            {copiedShareBlogId === blog.id ? <Check /> : <Link2 />}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        {blogs.map((blog) => {
          const { isPlaced, placedDate, isSavingPlaced } = getPlacedState(blog)

          return (
          <article
            key={blog.id}
            className={cn(
              "flex flex-col gap-3 rounded-xl border bg-card p-5",
              selectedBlogs[blog.id] && "bg-blue-50/70 dark:bg-blue-950/30"
            )}
          >
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-3">
                <label className="inline-flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    className={checkboxClass}
                    checked={Boolean(selectedBlogs[blog.id])}
                    onChange={(event) =>
                      toggleBlogSelection(blog, event.target.checked)
                    }
                  />
                  Selecteer
                </label>
                <label
                  className="inline-flex items-center gap-2 text-xs"
                  title={
                    blog.isOwner
                      ? undefined
                      : "Alleen de eigenaar kan dit aanpassen."
                  }
                >
                  <input
                    type="checkbox"
                    className={checkboxClass}
                    checked={isPlaced}
                    disabled={!blog.isOwner || isSavingPlaced}
                    onChange={(event) =>
                      togglePlaced(blog, event.target.checked)
                    }
                  />
                  Geplaatst
                </label>
              </div>
              <div className="flex flex-wrap items-center gap-1">
                {blog.customerName && (
                  <Pill className="max-w-full">
                    <span className="min-w-0 truncate" title={blog.customerName}>
                      {blog.customerName}
                    </span>
                  </Pill>
                )}
                {isPlaced && (
                  <Pill tone="green">
                    {placedDate ? `Geplaatst op ${placedDate}` : "Geplaatst"}
                  </Pill>
                )}
                {!blog.isOwner && <Pill tone="blue">Gedeeld met jou</Pill>}
                {blog.isOwner && blog.isPublic && <Pill tone="blue">Gedeeld</Pill>}
              </div>
            </div>

            <h2 className="line-clamp-2 text-base font-semibold">{blog.title}</h2>
            <p className="text-[13px] text-muted-foreground">
              Aangemaakt op {blog.createdDate}
            </p>

            <div className="mt-auto flex items-center gap-2 pt-1">
              <Button asChild size="sm" className="min-w-0 flex-1 font-semibold">
                <Link href={`/dashboard/blogs/${blog.id}`}>Open blog</Link>
              </Button>
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                onClick={() => copyShareLink(blog)}
                aria-label={
                  copiedShareBlogId === blog.id
                    ? "Gekopieerd"
                    : "Kopieer deel-link"
                }
                title={
                  copiedShareBlogId === blog.id
                    ? "Gekopieerd"
                    : "Kopieer deel-link"
                }
              >
                {copiedShareBlogId === blog.id ? <Check /> : <Link2 />}
              </Button>
            </div>
          </article>
          )
        })}
      </div>
      )}
    </div>
  )
}

"use client"

import { useEffect, useRef, useState } from "react"
import { History, X } from "lucide-react"

import { ErrorNote } from "@/components/analytics/states"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Pill, type Tone } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"

type FinalStatus = "processing" | "completed" | "completed_with_errors" | "canceled"

interface RecentUploadItem {
  upload_id: string
  filename: string
  template: string
  created_at: string
  total_jobs: number
  completed: number
  failed: number
  canceled: number
  processed: number
  is_done: boolean
  final_status: FinalStatus
  error_messages?: string[]
}

function formatDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return "-"
  return new Intl.DateTimeFormat("nl-NL", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date)
}

function statusLabel(status: FinalStatus) {
  switch (status) {
    case "processing":
      return "Bezig"
    case "completed":
      return "Voltooid"
    case "completed_with_errors":
      return "Voltooid met fouten"
    case "canceled":
      return "Geannuleerd"
  }
}

function statusTone(status: FinalStatus): Tone {
  switch (status) {
    case "processing":
      return "blue"
    case "completed":
      return "green"
    case "completed_with_errors":
      return "amber"
    case "canceled":
      return "muted"
  }
}

const historyIcon = <History className="size-4 text-muted-foreground" aria-hidden="true" />

export function RecentCsvUploads() {
  const [uploads, setUploads] = useState<RecentUploadItem[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const isFetchingRef = useRef(false)

  const handleDismiss = async (uploadId: string) => {
    const previous = uploads
    setUploads((prev) => prev.filter((u) => u.upload_id !== uploadId))
    try {
      const res = await fetch(`/api/csv/uploads/${uploadId}/dismiss`, { method: "POST" })
      if (!res.ok) {
        setUploads(previous)
        setError("Verbergen mislukt.")
      }
    } catch {
      setUploads(previous)
      setError("Verbergen mislukt.")
    }
  }

  const fetchUploads = async (initial = false) => {
    if (isFetchingRef.current) return
    isFetchingRef.current = true
    try {
      const res = await fetch("/api/csv/uploads", { cache: "no-store" })
      if (!res.ok) {
        const body = await res.json().catch(() => ({}))
        setError(body.error ?? "Uploads ophalen mislukt.")
        return
      }
      const data: { uploads: RecentUploadItem[] } = await res.json()
      setUploads(data.uploads)
      setError(null)
    } catch {
      setError("Kon recente uploads niet laden.")
    } finally {
      isFetchingRef.current = false
      if (initial) setIsLoading(false)
    }
  }

  useEffect(() => {
    fetchUploads(true)
    const interval = setInterval(() => fetchUploads(), 8000)
    return () => clearInterval(interval)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const title = (
    <span className="flex items-center gap-2">
      {historyIcon}
      Recente uploads
    </span>
  )

  if (isLoading) {
    return (
      <ResultCard id="recent-csv-uploads" title={title}>
        <div className="space-y-2" aria-busy="true">
          {[...Array(3)].map((_, i) => (
            <Skeleton key={i} className="h-14 w-full" />
          ))}
        </div>
      </ResultCard>
    )
  }

  return (
    <ResultCard id="recent-csv-uploads" title={title}>
      {error && <ErrorNote>{error}</ErrorNote>}

      {uploads.length === 0 && !error && (
        <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
          Nog geen uploads.
        </p>
      )}

      {uploads.length > 0 && (
        <ul className="divide-y">
          {uploads.map((upload) => (
            <li key={upload.upload_id} className="space-y-2 py-3 first:pt-0 last:pb-0">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="truncate text-sm font-medium" title={upload.filename}>
                    {upload.filename}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {upload.template} · {formatDate(upload.created_at)}
                  </p>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  onClick={() => handleDismiss(upload.upload_id)}
                  className="-mt-1 -mr-2 shrink-0 text-muted-foreground"
                  aria-label="Verbergen uit lijst"
                >
                  <X aria-hidden="true" />
                </Button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={statusTone(upload.final_status)}>{statusLabel(upload.final_status)}</Pill>
                {upload.total_jobs > 0 && (
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {upload.completed}/{upload.total_jobs} blogs
                  </span>
                )}
              </div>
              {upload.failed > 0 && (upload.error_messages?.length ?? 0) > 0 && (
                <div className="rounded-md border border-red-300 bg-card px-3 py-2 text-xs text-red-700 dark:border-red-500/60 dark:text-red-300">
                  <p className="font-medium">
                    {upload.failed} {upload.failed === 1 ? "blog mislukt" : "blogs mislukt"}:
                  </p>
                  <ul className="mt-1 list-disc space-y-1 pl-4">
                    {upload.error_messages?.map((message) => (
                      <li key={message} className="break-words">
                        {message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </ResultCard>
  )
}

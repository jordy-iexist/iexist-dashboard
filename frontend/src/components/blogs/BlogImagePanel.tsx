"use client"

import { useCallback, useEffect, useMemo, useState, useTransition } from "react"
import { CheckCircle2 } from "lucide-react"

import { ErrorNote } from "@/components/analytics/states"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  BlogImage,
  BlogImageGenerationStatus,
} from "@/lib/wordpress-types"

type ImagesResponse =
  | {
      images: BlogImage[]
    }
  | {
      error: string
    }

type GenerationStatusResponse =
  | BlogImageGenerationStatus
  | {
      error: string
    }

type GenerateResponse =
  | {
      status: "queued"
      message: string
      job_id: string
    }
  | {
      error: string
    }

type ImageResponse =
  | BlogImage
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

function sourceLabel(source: BlogImage["source"]) {
  return source === "manual_upload" ? "Handmatige upload" : "Automatisch"
}

function formatFileSize(bytes: number) {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "-"
  }

  if (bytes < 1024 * 1024) {
    return `${Math.round(bytes / 1024)} KB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function statusTone(state: BlogImageGenerationStatus["state"] | null) {
  if (state === "completed") {
    return {
      bar: "bg-green-600 dark:bg-green-500",
      text: "text-green-700 dark:text-green-400",
    }
  }
  if (state === "failed") {
    return {
      bar: "bg-red-600 dark:bg-red-500",
      text: "text-red-700 dark:text-red-400",
    }
  }
  if (state === "processing" || state === "pending") {
    return {
      bar: "bg-primary",
      text: "text-foreground",
    }
  }
  return {
    bar: "bg-muted-foreground/40",
    text: "text-muted-foreground",
  }
}

export function BlogImagePanel({ blogId }: { blogId: string }) {
  const [images, setImages] = useState<BlogImage[]>([])
  const [generationStatus, setGenerationStatus] =
    useState<BlogImageGenerationStatus | null>(null)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [feedback, setFeedback] = useState<{
    type: "success" | "error" | null
    message: string
  }>({ type: null, message: "" })
  const [isPending, startTransition] = useTransition()

  const primaryImage = useMemo(
    () => images.find((image) => image.is_primary) ?? images[0] ?? null,
    [images]
  )

  const isGenerationInFlight =
    generationStatus?.state === "pending" ||
    generationStatus?.state === "processing"

  const generationProgress = generationStatus?.progress_percent ?? 0
  const generationTone = statusTone(generationStatus?.state ?? null)

  const loadImages = useCallback(
    async (options?: { silent?: boolean }) => {
      if (!options?.silent) {
        setIsLoading(true)
      }
      try {
        const response = await fetch(`/api/blogs/${blogId}/images`, {
          method: "GET",
          cache: "no-store",
        })
        const payload = (await response.json().catch(() => null)) as
          | ImagesResponse
          | null
        if (!response.ok) {
          throw new Error(getErrorMessage(payload, "Kon afbeeldingen niet laden."))
        }

        const nextImages =
          payload && "images" in payload && Array.isArray(payload.images)
            ? payload.images
            : []
        setImages(nextImages)
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error
              ? error.message
              : "Kon afbeeldingen niet laden.",
        })
      } finally {
        if (!options?.silent) {
          setIsLoading(false)
        }
      }
    },
    [blogId]
  )

  const loadGenerationStatus = useCallback(async () => {
    const response = await fetch(`/api/blogs/${blogId}/images/generation-status`, {
      method: "GET",
      cache: "no-store",
    })
    const payload = (await response.json().catch(() => null)) as
      | GenerationStatusResponse
      | null

    if (!response.ok) {
      throw new Error(
        getErrorMessage(payload, "Kon generatie status niet ophalen.")
      )
    }

    if (payload && "state" in payload) {
      setGenerationStatus(payload)
      return
    }

    throw new Error("Onverwachte response bij generatie status.")
  }, [blogId])

  const refreshImageData = useCallback(
    async (options?: { silent?: boolean }) => {
      await Promise.all([
        loadImages(options),
        loadGenerationStatus(),
      ])
    },
    [loadGenerationStatus, loadImages]
  )

  useEffect(() => {
    refreshImageData().catch((error) => {
      setFeedback({
        type: "error",
        message:
          error instanceof Error
            ? error.message
            : "Kon afbeelding gegevens niet laden.",
      })
    })
  }, [refreshImageData])

  useEffect(() => {
    if (!isGenerationInFlight) {
      return
    }

    const interval = window.setInterval(() => {
      refreshImageData({ silent: true }).catch(() => {
        // silent polling errors; manual refresh button remains available
      })
    }, 3000)

    return () => {
      window.clearInterval(interval)
    }
  }, [isGenerationInFlight, refreshImageData])

  const uploadImage = () => {
    if (!selectedFile) {
      return
    }
    setFeedback({ type: null, message: "" })
    startTransition(async () => {
      try {
        const formData = new FormData()
        formData.append("file", selectedFile)

        const response = await fetch(`/api/blogs/${blogId}/images/upload`, {
          method: "POST",
          body: formData,
        })
        const payload = (await response.json().catch(() => null)) as
          | ImageResponse
          | null
        if (!response.ok) {
          throw new Error(getErrorMessage(payload, "Uploaden is mislukt."))
        }
        setSelectedFile(null)
        setFeedback({
          type: "success",
          message: "Afbeelding geüpload en als primaire afbeelding ingesteld.",
        })
        await refreshImageData()
      } catch (error) {
        setFeedback({
          type: "error",
          message: error instanceof Error ? error.message : "Uploaden is mislukt.",
        })
      }
    })
  }

  const generateImage = () => {
    setFeedback({ type: null, message: "" })
    startTransition(async () => {
      try {
        const response = await fetch(`/api/blogs/${blogId}/images/generate`, {
          method: "POST",
        })
        const payload = (await response.json().catch(() => null)) as
          | GenerateResponse
          | null
        if (!response.ok) {
          throw new Error(
            getErrorMessage(payload, "Automatische generatie is mislukt.")
          )
        }

        const message =
          payload && "status" in payload
            ? payload.message
            : "Automatische generatie staat in de wachtrij."
        setFeedback({
          type: "success",
          message,
        })
      } catch (error) {
        setFeedback({
          type: "error",
          message:
            error instanceof Error
              ? error.message
              : "Automatische generatie is mislukt.",
        })
      } finally {
        await refreshImageData()
      }
    })
  }

  return (
    <ResultCard
      id="blog-afbeelding"
      title="Afbeelding"
      description="Er wordt automatisch een afbeelding gegenereerd. Upload je zelf een afbeelding, dan is die leidend voor publicatie."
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

      <div className="space-y-3">
        <h3 className="text-sm font-semibold">Primaire afbeelding</h3>

        <div className="space-y-2 rounded-lg border px-3 py-2.5 text-xs">
          <div className="flex items-center justify-between gap-3">
            <span className="text-muted-foreground">Generatie status</span>
            <span className={`font-semibold tabular-nums ${generationTone.text}`}>
              {generationProgress}%
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
            <div
              className={`h-full rounded-full transition-all duration-300 ${generationTone.bar}`}
              style={{ width: `${generationProgress}%` }}
            />
          </div>
          <p className="text-muted-foreground">
            {generationStatus?.message ||
              "Nog geen automatische afbeelding generatie gestart."}
          </p>
        </div>

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Afbeelding laden...</p>
        ) : !primaryImage ? (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            Nog geen afbeelding beschikbaar.
          </p>
        ) : primaryImage.signed_url ? (
          // Signed URLs can point to dynamic remote hosts; plain <img> keeps preview robust.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={primaryImage.signed_url}
            alt="Primaire blog afbeelding"
            className="h-auto w-full rounded-lg border object-cover"
          />
        ) : (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            Geen preview URL beschikbaar.
          </p>
        )}

        {primaryImage && (
          <dl className="grid grid-cols-2 gap-3">
            <div className="min-w-0 space-y-0.5">
              <dt className="text-xs text-muted-foreground">Bron</dt>
              <dd className="text-sm break-words">
                {sourceLabel(primaryImage.source)}
              </dd>
            </div>
            <div className="min-w-0 space-y-0.5">
              <dt className="text-xs text-muted-foreground">Grootte</dt>
              <dd className="text-sm tabular-nums">
                {formatFileSize(primaryImage.file_size_bytes)}
              </dd>
            </div>
            <div className="col-span-2 min-w-0 space-y-0.5">
              <dt className="text-xs text-muted-foreground">Aangemaakt</dt>
              <dd className="text-sm break-words">
                {formatDate(primaryImage.created_at)}
              </dd>
            </div>
          </dl>
        )}
      </div>

      <div className="space-y-3 border-t pt-4">
        <h3 className="text-sm font-semibold">Acties</h3>
        <div className="space-y-2">
          <label
            htmlFor={`blog-image-upload-${blogId}`}
            className="text-xs text-muted-foreground"
          >
            Upload afbeelding
          </label>
          <input
            id={`blog-image-upload-${blogId}`}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(event) => {
              const file = event.target.files?.[0] ?? null
              setSelectedFile(file)
            }}
            disabled={isPending}
            className="block w-full min-w-0 rounded-md border bg-card p-1.5 text-sm text-muted-foreground file:mr-3 file:rounded-full file:border-0 file:bg-muted file:px-3 file:py-1 file:text-sm file:font-medium file:text-foreground disabled:cursor-not-allowed disabled:opacity-50 dark:bg-input/30"
          />
          <Button
            size="sm"
            onClick={uploadImage}
            disabled={isPending || !selectedFile}
            className="w-full font-semibold"
          >
            {isPending ? "Uploaden..." : "Upload en vervang primaire afbeelding"}
          </Button>
        </div>

        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">Automatisch genereren</p>
          <Button
            variant="outline"
            size="sm"
            onClick={generateImage}
            disabled={isPending || isGenerationInFlight}
            className="w-full"
          >
            {isGenerationInFlight
              ? "Generatie bezig..."
              : isPending
              ? "Genereren..."
              : "Genereer nieuwe afbeelding"}
          </Button>
        </div>

        <Button
          variant="ghost"
          size="sm"
          onClick={() => refreshImageData()}
          disabled={isPending}
          className="w-full"
        >
          Vernieuw afbeeldingen
        </Button>
      </div>

      {images.length > 0 && (
        <div className="space-y-2 border-t pt-4">
          <h3 className="text-sm font-semibold">Recente afbeeldingen</h3>
          <div className="divide-y">
            {images.slice(0, 6).map((image) => (
              <article
                key={image.id}
                className="flex items-center justify-between gap-3 py-2 text-[13px]"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="truncate font-medium">
                    {sourceLabel(image.source)}
                  </span>
                  {image.is_primary && <Pill tone="green">Primair</Pill>}
                </div>
                <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                  {formatDate(image.created_at)}
                </span>
              </article>
            ))}
          </div>
        </div>
      )}
    </ResultCard>
  )
}

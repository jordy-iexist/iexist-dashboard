import Link from "next/link"
import { notFound, redirect } from "next/navigation"
import { unstable_noStore as noStore } from "next/cache"
import { ArrowLeft } from "lucide-react"

import { BlogDeleteButton } from "@/components/blogs/BlogDeleteButton"
import { BlogEditor } from "@/components/blogs/BlogEditor"
import { BlogImagePanel } from "@/components/blogs/BlogImagePanel"
import { BlogPublishPanel } from "@/components/blogs/BlogPublishPanel"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import {
  getBackendApiUrl,
  getBackendAuthorizationValue,
} from "@/lib/backend-api"
import { customerHref } from "@/lib/active-customer"
import { type BlogDetailResponse } from "@/lib/blog-types"

export const metadata = {
  title: "Blog Detail",
}

type BlogDetailPageProps = {
  params: Promise<{ blogId: string }>
}

function formatCreatedAt(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return "-"
  }

  return new Intl.DateTimeFormat("nl-NL", {
    dateStyle: "full",
    timeStyle: "short",
  }).format(date)
}

function DetailItem({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  return (
    <div className="min-w-0 space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm break-words">{children}</dd>
    </div>
  )
}

function AnchorDisplay({
  label,
  text,
  url,
}: {
  label: string
  text?: string
  url?: string
}) {
  return (
    <DetailItem label={label}>
      {text && url ? (
        <a
          href={url}
          target="_blank"
          rel="noreferrer noopener"
          className="underline underline-offset-2 hover:text-primary"
        >
          {text}
        </a>
      ) : (
        <span className="text-muted-foreground">-</span>
      )}
    </DetailItem>
  )
}

export default async function BlogDetailPage({ params }: BlogDetailPageProps) {
  noStore()

  const { blogId } = await params
  const authorization = await getBackendAuthorizationValue()
  if (!authorization) {
    redirect("/login")
  }

  let payload: BlogDetailResponse | null = null
  try {
    const response = await fetch(
      `${getBackendApiUrl()}/api/blogs/${encodeURIComponent(blogId)}`,
      {
        method: "GET",
        headers: {
          Authorization: authorization,
        },
        cache: "no-store",
      }
    )

    if (!response.ok) {
      notFound()
    }

    payload = (await response.json().catch(() => null)) as BlogDetailResponse | null
  } catch {
    notFound()
  }

  if (!payload?.id) {
    notFound()
  }

  const blog = payload
  const rowData = blog.row_data
  const title = rowData?.klant || "Blog"
  const words = rowData?.woorden || "-"

  const isOwner = blog.is_owner !== false
  const backHref = blog.customer_website_id
    ? customerHref("blogs", blog.customer_website_id)
    : "/dashboard/blogs"
  const backLabel = blog.customer_name
    ? `Terug naar blogs van ${blog.customer_name}`
    : "Terug naar blogs"

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <Link
          href={backHref}
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" aria-hidden="true" />
          {backLabel}
        </Link>

        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1">
            <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
              {blog.customer_name || "Content"}
            </p>
            <h1 className="text-2xl font-bold tracking-tight break-words sm:text-3xl">
              {title}
            </h1>
            <p className="text-sm text-muted-foreground">
              {formatCreatedAt(blog.created_at)} · {words} woorden · status:{" "}
              {blog.status}
            </p>
            {(blog.published_at || blog.is_owner === false) && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {blog.published_at && <Pill tone="green">Gepubliceerd</Pill>}
                {blog.is_owner === false && (
                  <Pill tone="blue">Gedeeld met jou · alleen lezen</Pill>
                )}
              </div>
            )}
          </div>
          {isOwner && <BlogDeleteButton blogId={blog.id} />}
        </header>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px] lg:items-start">
        <div className="min-w-0">
          <BlogEditor
            blogId={blog.id}
            initialContent={blog.content}
            shareToken={blog.share_token}
            isOwner={isOwner}
            initialIsPublic={blog.is_public === true}
            initialCustomerWebsiteId={blog.customer_website_id ?? null}
          />
        </div>

        <div className="min-w-0 space-y-6">
          <ResultCard id="blog-gegevens" title="Gegevens">
            <dl className="grid gap-3">
              <DetailItem label="Bestand">{blog.filename}</DetailItem>
              <DetailItem label="Onderwerp/Klant">{rowData?.klant || "-"}</DetailItem>
              <DetailItem label="Klant">
                {blog.customer_name || "Geen klant gekoppeld"}
              </DetailItem>
              <AnchorDisplay
                label="Anker 1"
                text={rowData?.anker_1}
                url={rowData?.anker_1_url}
              />
              <AnchorDisplay
                label="Anker 2"
                text={rowData?.anker_2}
                url={rowData?.anker_2_url}
              />
            </dl>
          </ResultCard>

          {isOwner && (
            <>
              <BlogPublishPanel
                blogId={blog.id}
                customerWebsiteId={blog.customer_website_id ?? null}
              />
              <BlogImagePanel blogId={blog.id} />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

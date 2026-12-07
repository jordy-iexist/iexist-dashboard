// Zonder "use client": dient ook als Suspense-fallback in de servercomponent van de route.

import { Skeleton } from "@/components/ui/skeleton"

function CardSkeleton({ rows, rowClass }: { rows: number; rowClass: string }) {
  return (
    <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
      <div className="space-y-2">
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-3.5 w-[28rem] max-w-full" />
      </div>
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton key={index} className={`${rowClass} w-full opacity-60`} />
      ))}
    </div>
  )
}

/** Eerste lading van Google-updates: kop, vier tegels, twee kaarten links en twee rechts. */
export function GoogleUpdatesSkeleton() {
  return (
    <div aria-busy="true" aria-label="Google-updates laden" className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <Skeleton className="h-3.5 w-36" />
          <Skeleton className="h-8 w-72 max-w-full" />
          <Skeleton className="h-4 w-96 max-w-full" />
          <div className="flex gap-2">
            <Skeleton className="h-5 w-20 rounded-full" />
            <Skeleton className="h-5 w-24 rounded-full" />
          </div>
        </div>
        <Skeleton className="h-8 w-28" />
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="flex flex-col gap-2.5 rounded-xl border bg-card px-5 py-[18px]">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-8 w-16" />
            <Skeleton className="h-3 w-36" />
          </div>
        ))}
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-6">
          <CardSkeleton rows={3} rowClass="h-5" />
          <CardSkeleton rows={6} rowClass="h-10" />
        </div>
        <div className="space-y-6">
          <CardSkeleton rows={5} rowClass="h-8" />
          <CardSkeleton rows={4} rowClass="h-4" />
        </div>
      </div>
    </div>
  )
}

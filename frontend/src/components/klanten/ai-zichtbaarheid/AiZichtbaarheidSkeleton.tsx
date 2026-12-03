import { Skeleton } from "@/components/ui/skeleton"

/** Volgt de vorm van de KPI-tegels, de platformtabel en de promptlijst, zolang er nog niets te tonen is. */
export function AiZichtbaarheidSkeleton({ label = "AI-zichtbaarheid laden" }: { label?: string }) {
  return (
    <div className="flex flex-col gap-6" aria-busy="true" aria-label={label}>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {Array.from({ length: 5 }, (_, index) => (
          <div key={index} className="flex flex-col gap-2 rounded-xl border bg-card px-5 py-[18px]">
            <Skeleton className="h-3.5 w-28 max-w-full" />
            <Skeleton className="h-8 w-20" />
            <Skeleton className="h-3 w-32 max-w-full opacity-70" />
          </div>
        ))}
      </div>

      <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <div className="space-y-2">
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-3.5 w-[28rem] max-w-full" />
        </div>
        <div className="space-y-1">
          <Skeleton className="h-8 w-full" />
          {Array.from({ length: 4 }, (_, index) => (
            <Skeleton key={index} className="h-10 w-full opacity-60" />
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-3 rounded-xl border bg-card px-6 py-5">
        <div className="space-y-2">
          <Skeleton className="h-5 w-44" />
          <Skeleton className="h-3.5 w-[32rem] max-w-full" />
        </div>
        {Array.from({ length: 5 }, (_, index) => (
          <div key={index} className="flex items-center justify-between gap-3 py-1.5">
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-4 w-80 max-w-full" />
              <Skeleton className="h-3 w-56 max-w-full opacity-60" />
            </div>
            <Skeleton className="h-6 w-24 rounded-full" />
          </div>
        ))}
      </div>
    </div>
  )
}

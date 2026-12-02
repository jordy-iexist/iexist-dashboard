import { Skeleton } from "@/components/ui/skeleton"

/** Volgt de vorm van de clusterkaarten links en de clustertabel rechts, zolang er nog niets te tonen is. */
export function ClustersSkeleton({ label = "Clusters laden" }: { label?: string }) {
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[340px_minmax(0,1fr)]" aria-busy="true" aria-label={label}>
      <div className="flex flex-col gap-3">
        {Array.from({ length: 5 }, (_, index) => (
          <div key={index} className="flex flex-col gap-2 rounded-[10px] border bg-card px-4 py-3.5">
            <div className="flex items-center justify-between gap-3">
              <Skeleton className="h-4 w-36 max-w-full" />
              {index === 0 && <Skeleton className="h-4 w-16 rounded-full" />}
            </div>
            <Skeleton className="h-3 w-40 max-w-full opacity-70" />
            <Skeleton className="h-3 w-32 max-w-full opacity-60" />
          </div>
        ))}
      </div>

      <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <div className="space-y-2">
          <Skeleton className="h-5 w-48 max-w-full" />
          <Skeleton className="h-3.5 w-[32rem] max-w-full" />
        </div>
        <div className="space-y-1">
          <Skeleton className="h-8 w-full" />
          {Array.from({ length: 7 }, (_, index) => (
            <Skeleton key={index} className="h-10 w-full opacity-60" />
          ))}
          <Skeleton className="h-10 w-full" />
        </div>
      </div>
    </div>
  )
}

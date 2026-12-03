import { Skeleton } from "@/components/ui/skeleton"

/** Volgt de vorm van de tegels, de aannames en de tabel terwijl het potentieel wordt opgehaald. */
export function PotentieelSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Omzetpotentieel laden">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="flex flex-col gap-2.5 rounded-xl border bg-card px-5 py-[18px]">
            <Skeleton className="h-4 w-32 max-w-full" />
            <Skeleton className="h-8 w-24" />
            <Skeleton className="h-3 w-28 max-w-full" />
          </div>
        ))}
      </div>

      <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <div className="space-y-2">
          <Skeleton className="h-5 w-28 max-w-full" />
          <Skeleton className="h-3.5 w-[26rem] max-w-full" />
        </div>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }, (_, index) => (
            <div key={index} className="flex flex-col gap-2 rounded-lg border px-4 py-3">
              <Skeleton className="h-3.5 w-24 max-w-full" />
              <Skeleton className="h-6 w-16" />
              <Skeleton className="h-3 w-20 max-w-full" />
            </div>
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <div className="space-y-2">
          <Skeleton className="h-5 w-48 max-w-full" />
          <Skeleton className="h-3.5 w-[30rem] max-w-full" />
        </div>
        <div className="space-y-1">
          <Skeleton className="h-8 w-full" />
          {Array.from({ length: 6 }, (_, index) => (
            <Skeleton key={index} className="h-10 w-full opacity-60" />
          ))}
        </div>
        <Skeleton className="h-14 w-full opacity-60" />
      </div>
    </div>
  )
}

import { Suspense } from "react"

import { GoogleUpdatesPage } from "@/components/google-updates/GoogleUpdatesPage"
import { GoogleUpdatesSkeleton } from "@/components/google-updates/GoogleUpdatesSkeleton"

export const metadata = {
  title: "Google-updates",
}

export default function GoogleUpdatesRoute() {
  return (
    <Suspense fallback={<GoogleUpdatesSkeleton />}>
      <GoogleUpdatesPage />
    </Suspense>
  )
}

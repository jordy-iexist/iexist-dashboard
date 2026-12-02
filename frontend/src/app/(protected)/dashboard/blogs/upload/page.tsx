import { BlogUploadTabs } from "@/components/blogs/BlogUploadTabs"
import { RecentCsvUploads } from "@/components/blogs/RecentCsvUploads"

export const metadata = {
  title: "Blogs aanmaken",
}

export default async function BlogsUploadPage() {
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Content</p>
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Blogs aanmaken</h1>
          <p className="text-sm text-muted-foreground">
            Upload een CSV-bestand of vul rijen handmatig in om blogs te genereren
          </p>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
        <div className="min-w-0">
          <BlogUploadTabs />
        </div>
        <aside className="min-w-0">
          <RecentCsvUploads />
        </aside>
      </div>
    </div>
  )
}

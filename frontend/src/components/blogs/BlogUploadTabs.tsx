"use client"

import { useState } from "react"
import { FileSpreadsheet, PencilLine } from "lucide-react"

import { CsvUpload } from "@/components/CsvUpload"
import { ManualBlogEntry } from "@/components/ManualBlogEntry"
import { cn } from "@/lib/utils"

type Tab = "csv" | "manual"

const TABS: { id: Tab; label: string; icon: typeof FileSpreadsheet }[] = [
  { id: "csv", label: "CSV uploaden", icon: FileSpreadsheet },
  { id: "manual", label: "Handmatig invullen", icon: PencilLine },
]

export function BlogUploadTabs() {
  const [activeTab, setActiveTab] = useState<Tab>("csv")
  const [refreshKey, setRefreshKey] = useState(0)

  return (
    <div className="space-y-4">
      <div role="group" aria-label="Manier van aanmaken" className="inline-flex max-w-full items-center gap-0.5 rounded-full border bg-card p-0.5">
        {TABS.map(({ id, label, icon: Icon }) => {
          const active = activeTab === id
          return (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              aria-pressed={active}
              className={cn(
                "inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                active ? "bg-foreground text-background" : "text-muted-foreground hover:bg-muted hover:text-foreground"
              )}
            >
              <Icon className="size-4" aria-hidden="true" />
              {label}
            </button>
          )
        })}
      </div>

      {activeTab === "csv" ? (
        <CsvUpload key={`csv-${refreshKey}`} />
      ) : (
        <ManualBlogEntry onSuccess={() => setRefreshKey((k) => k + 1)} />
      )}
    </div>
  )
}

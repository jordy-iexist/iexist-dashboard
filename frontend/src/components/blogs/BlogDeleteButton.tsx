"use client"

import { useState } from "react"
import { useRouter } from "next/navigation"
import { Trash2 } from "lucide-react"

import { Button } from "@/components/ui/button"

type Props = {
  blogId: string
}

export function BlogDeleteButton({ blogId }: Props) {
  const router = useRouter()
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)

  async function handleDelete() {
    if (!window.confirm("Weet je zeker dat je deze blog wilt verwijderen?")) {
      return
    }

    setDeleting(true)
    setError(null)

    try {
      const response = await fetch(`/api/blogs/${blogId}`, {
        method: "DELETE",
      })

      if (!response.ok) {
        const data = (await response.json().catch(() => null)) as
          | { error?: string }
          | null
        setError(data?.error ?? "Kon blog niet verwijderen.")
        return
      }

      router.push("/dashboard/blogs")
    } catch {
      setError("Er is een fout opgetreden.")
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <Button
        variant="destructive"
        size="sm"
        onClick={handleDelete}
        disabled={deleting}
      >
        <Trash2 aria-hidden="true" />
        {deleting ? "Verwijderen..." : "Verwijder blog"}
      </Button>
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
    </div>
  )
}

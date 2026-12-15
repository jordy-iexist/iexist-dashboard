"use client"

// Belletje met meldingen voor het hele bureau (klaar, mislukt of overgeslagen bij automatische
// scans). Staat in de kop van de sidebar, die op elke pagina onder (protected) zichtbaar is.
// Ververst elke 60 s zolang het tabblad zichtbaar is. Bij openen gaat POST /notifications/seen
// en valt het aantal ongelezen naar 0. Werkt de API (nog) niet, dan blijft het belletje stil.

import Link from "next/link"
import { Bell, CircleAlert } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { formatRelativeTime, type DashboardNotification, type NotificationList } from "@/lib/notifications"
import { cn } from "@/lib/utils"

const POLL_MS = 60_000

function isNotificationList(payload: unknown): payload is NotificationList {
  return !!payload && typeof payload === "object" && Array.isArray((payload as NotificationList).items)
}

/** Laatste meldingen; null bij elke fout (geen backend, endpoint bestaat nog niet, ...). */
async function fetchNotifications(): Promise<NotificationList | null> {
  try {
    const response = await fetch("/api/notifications", { cache: "no-store" })
    if (!response.ok) return null
    const payload = (await response.json().catch(() => null)) as unknown
    if (!isNotificationList(payload)) return null
    return { items: payload.items, unread: typeof payload.unread === "number" ? payload.unread : 0 }
  } catch {
    return null
  }
}

function NotificationItem({
  item,
  unread,
  now,
  onNavigate,
}: {
  item: DashboardNotification
  unread: boolean
  now: number
  onNavigate: () => void
}) {
  const content = (
    <>
      <span className="flex items-center gap-2 text-xs text-muted-foreground">
        {unread && <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-foreground" />}
        {unread && <span className="sr-only">Nieuw: </span>}
        <span className="min-w-0 flex-1 truncate">{item.customer_name || "Bureau"}</span>
        <span className="shrink-0">{formatRelativeTime(item.created_at, now)}</span>
      </span>
      <span
        className={cn(
          "flex items-start gap-1.5 text-sm",
          unread ? "font-semibold" : "font-medium",
          item.kind === "scan_failed" && "text-red-700 dark:text-red-300"
        )}
      >
        {item.kind === "scan_failed" && <CircleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />}
        <span className="min-w-0 break-words">{item.title}</span>
      </span>
      {item.body && <span className="line-clamp-2 text-[13px] text-muted-foreground">{item.body}</span>}
    </>
  )

  const className = "flex flex-col gap-0.5 px-3 py-2.5"
  if (!item.link) return <div className={className}>{content}</div>

  const linkClass = cn(className, "outline-none hover:bg-muted/60 focus-visible:bg-muted/60")
  return item.link.startsWith("/") ? (
    <Link href={item.link} className={linkClass} onClick={onNavigate}>
      {content}
    </Link>
  ) : (
    <a href={item.link} className={linkClass} onClick={onNavigate}>
      {content}
    </a>
  )
}

export function Meldingen({ className }: { className?: string }) {
  const [data, setData] = useState<NotificationList | null>(null)
  const [open, setOpen] = useState(false)
  // Tijdstip voor de relatieve tijden; bijgewerkt bij ophalen en openen, niet tijdens render.
  const [now, setNow] = useState(0)
  // Hoeveel meldingen (de nieuwste) ongelezen waren toen de lijst openging.
  const [unreadAtOpen, setUnreadAtOpen] = useState(0)

  // Setters in een callback na het ophalen, niet direct in de effect.
  const load = useCallback(() => {
    return fetchNotifications().then((list) => {
      if (!list) return
      setData(list)
      setNow(Date.now())
    })
  }, [])

  // Ophalen bij laden en elke 60 s; gepauzeerd zolang het tabblad verborgen is.
  useEffect(() => {
    let timer: number | undefined
    const stop = () => {
      if (timer !== undefined) window.clearInterval(timer)
      timer = undefined
    }
    const start = () => {
      stop()
      timer = window.setInterval(() => void load(), POLL_MS)
    }
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        void load()
        start()
      } else {
        stop()
      }
    }

    void load()
    if (document.visibilityState === "visible") start()
    document.addEventListener("visibilitychange", onVisibility)
    return () => {
      stop()
      document.removeEventListener("visibilitychange", onVisibility)
    }
  }, [load])

  function onOpenChange(next: boolean) {
    setOpen(next)
    if (!next || !data) return
    setNow(Date.now())
    setUnreadAtOpen(data.unread)
    setData((current) => (current ? { ...current, unread: 0 } : current))
    void (async () => {
      try {
        await fetch("/api/notifications/seen", { method: "POST", cache: "no-store" })
      } catch {
        // Stil; de volgende keer openen probeert het opnieuw.
      }
      await load()
    })()
  }

  const unread = data?.unread ?? 0
  const items = data?.items ?? []
  const label = unread > 0 ? `Meldingen, ${unread} ongelezen` : "Meldingen"

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label={label}
          title={label}
          className={cn("relative size-7 text-white/70 hover:bg-white/10 hover:text-white", className)}
        >
          <Bell />
          {unread > 0 && (
            <span
              aria-hidden="true"
              className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-white px-1 text-[10px] leading-none font-semibold text-black"
            >
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent side="right" align="start" sideOffset={8} className="w-80 p-0">
        <div className="border-b px-3 py-2.5 text-sm font-semibold">Meldingen</div>
        {items.length === 0 ? (
          <p className="px-3 py-6 text-center text-[13px] text-muted-foreground">Nog geen meldingen</p>
        ) : (
          <ul className="max-h-[min(24rem,70vh)] divide-y overflow-y-auto">
            {items.map((item, index) => (
              <li key={item.id}>
                <NotificationItem
                  item={item}
                  unread={index < unreadAtOpen}
                  now={now}
                  onNavigate={() => setOpen(false)}
                />
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  )
}

// Meldingen voor het hele bureau (belletje in de sidebar): types van `/api/notifications`.

export type NotificationKind = "scan_completed" | "scan_failed" | "scan_skipped"

export type DashboardNotification = {
  id: string
  customer_website_id: string | null
  customer_name: string | null
  kind: NotificationKind
  title: string
  body: string | null
  link: string | null
  /** ISO 8601 (UTC). */
  created_at: string
}

export type NotificationList = {
  /** Nieuwste eerst. */
  items: DashboardNotification[]
  unread: number
}

const relative = new Intl.RelativeTimeFormat("nl-NL", { numeric: "auto" })
const dayFormat = new Intl.DateTimeFormat("nl-NL", {
  timeZone: "Europe/Amsterdam",
  day: "numeric",
  month: "short",
})

/** "zojuist", "5 minuten geleden", "gisteren", daarna "15 dec". `now` in ms. */
export function formatRelativeTime(value: string, now: number) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ""
  const seconds = Math.round((date.getTime() - now) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 60) return "zojuist"
  if (abs < 3600) return relative.format(Math.round(seconds / 60), "minute")
  if (abs < 86400) return relative.format(Math.round(seconds / 3600), "hour")
  if (abs < 7 * 86400) return relative.format(Math.round(seconds / 86400), "day")
  return dayFormat.format(date).replace(/\.$/, "")
}

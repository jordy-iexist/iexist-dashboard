import { CircleAlert, CircleCheck, CircleX } from "lucide-react"

import { Pill } from "@/components/livegang/shared"
import type { AiChecks } from "@/lib/launch-checklist"

const ICONS = {
  ok: <CircleCheck className="size-5 shrink-0 text-green-600 dark:text-green-400" aria-hidden="true" />,
  warning: <CircleAlert className="size-5 shrink-0 text-amber-500 dark:text-amber-400" aria-hidden="true" />,
  error: <CircleX className="size-5 shrink-0 text-red-600 dark:text-red-400" aria-hidden="true" />,
}

/** Sitebrede techniek-controles uit dezelfde ronde: die horen bij de actiepunten, niet bij AI-vindbaarheid. */
const TECHNICAL_CHECKS = new Set(["robots_unreachable", "robots_syntax", "robots_redirects", "http_redirect"])

export function AiChecksTab({ checks }: { checks: AiChecks | null }) {
  if (!checks) {
    return <p className="text-sm text-muted-foreground">De AI-vindbaarheidschecks zijn nog niet uitgevoerd.</p>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <p className="text-4xl font-bold tabular-nums text-foreground">{checks.score}</p>
        <p className="text-[13px] text-muted-foreground">
          AI-vindbaarheidsscore
          <br />
          (ok = 1, waarschuwing = ½, fout = 0)
        </p>
      </div>

      <ul className="grid gap-3 md:grid-cols-2">
        {checks.checks.filter((check) => !TECHNICAL_CHECKS.has(check.key)).map((check) => (
          <li key={check.key} className="flex gap-3 rounded-xl border bg-card px-6 py-5">
            {ICONS[check.status]}
            <div className="min-w-0 space-y-1">
              <p className="text-sm font-semibold">{check.label}</p>
              <p className="text-[13px] text-muted-foreground">{check.message}</p>
            </div>
          </li>
        ))}
      </ul>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">
          Toegang per bot (robots.txt, homepage)
        </h3>
        <div className="flex flex-wrap gap-2">
          {checks.bots.map((bot) => (
            <Pill key={bot.bot} tone={bot.allowed ? "green" : "red"}>
              <span className="font-mono">{bot.bot}</span>
              <span className="opacity-70">· {bot.label}</span>
            </Pill>
          ))}
        </div>
      </section>
    </div>
  )
}

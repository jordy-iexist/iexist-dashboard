import { X } from "lucide-react"

import { Card, CardHeader, Dot, SectionLabel, type DotTone } from "@/components/livegang/scan/ui"
import type { AiCheck, AiChecks } from "@/lib/launch-checklist"

/** Sitebrede techniek-controles uit dezelfde ronde: die horen bij de actiepunten, niet bij AI-vindbaarheid. */
const TECHNICAL_CHECKS = new Set(["robots_unreachable", "robots_syntax", "robots_redirects", "http_redirect"])

const STATUS: Record<AiCheck["status"], { tone: DotTone; label: string; order: number; text: string }> = {
  error: { tone: "red", label: "Fout", order: 0, text: "text-red-700 dark:text-red-400" },
  warning: { tone: "amber", label: "Aandacht", order: 1, text: "text-amber-700 dark:text-amber-400" },
  ok: { tone: "green", label: "In orde", order: 2, text: "text-muted-foreground" },
}

/** De controles die de tab AI-vindbaarheid toont (zonder de techniek-controles), niet-in-orde bovenaan. */
export function visibleAiChecks(checks: AiChecks): AiCheck[] {
  return checks.checks
    .filter((check) => !TECHNICAL_CHECKS.has(check.key))
    .map((check, index) => ({ check, index }))
    .sort((a, b) => STATUS[a.check.status].order - STATUS[b.check.status].order || a.index - b.index)
    .map(({ check }) => check)
}

/** Aantal getoonde controles per uitkomst (voor de tegel op het Overzicht en de kop van de tab). */
export function countAiChecks(checks: AiChecks): Record<AiCheck["status"], number> {
  const counts = { ok: 0, warning: 0, error: 0 }
  for (const check of visibleAiChecks(checks)) counts[check.status] += 1
  return counts
}

export function AiChecksTab({ checks }: { checks: AiChecks | null }) {
  if (!checks) {
    return (
      <Card>
        <p className="text-[13px] text-muted-foreground">De AI-vindbaarheidschecks zijn nog niet uitgevoerd.</p>
      </Card>
    )
  }

  const list = visibleAiChecks(checks)
  const counts = countAiChecks(checks)
  const blocked = checks.bots.filter((bot) => !bot.allowed)
  const allowed = checks.bots.filter((bot) => bot.allowed)

  return (
    <div className="space-y-5">
      <Card className="flex flex-wrap items-center gap-x-10 gap-y-4 px-6 py-5">
        <div>
          <p className="text-[13px] text-muted-foreground">AI-vindbaarheid</p>
          <p className="text-4xl font-semibold tabular-nums">
            {checks.score}
            <span className="text-2xl font-normal text-muted-foreground"> / 100</span>
          </p>
        </div>
        <ul className="space-y-1 text-[13px]">
          {(["ok", "warning", "error"] as const).map((status) => (
            <li key={status} className="flex items-center gap-2">
              <Dot tone={STATUS[status].tone} />
              {counts[status]} {STATUS[status].label.toLowerCase()}
            </li>
          ))}
        </ul>
        <p className="min-w-0 flex-1 basis-72 text-[13px] text-muted-foreground">
          Score over de controles hieronder: in orde telt 1, aandacht een half en fout 0.
        </p>
      </Card>

      <Card flush>
        <CardHeader title="Controles" description="Wat niet in orde is, staat bovenaan." />
        <ul className="divide-y">
          {list.map((check) => {
            const status = STATUS[check.status]
            return (
              <li
                key={check.key}
                className="grid gap-x-6 gap-y-1 px-5 py-3 text-[13px] md:grid-cols-[minmax(0,14rem)_minmax(0,1fr)_3rem_5.5rem] md:items-baseline"
              >
                <span className="font-medium">{check.label}</span>
                <span className="text-muted-foreground">{check.message}</span>
                <span className="text-muted-foreground tabular-nums md:text-right">{check.code ?? ""}</span>
                <span className={`inline-flex items-center gap-2 md:justify-end ${status.text}`}>
                  <Dot tone={status.tone} />
                  {status.label}
                </span>
              </li>
            )
          })}
          {list.length === 0 && (
            <li className="px-5 py-6 text-center text-[13px] text-muted-foreground">Geen controles om te tonen.</li>
          )}
        </ul>
      </Card>

      <Card flush>
        <CardHeader title="Toegang per bot" description="Volgens robots.txt, voor de homepage." />
        <div className="grid gap-6 px-5 py-4 md:grid-cols-[minmax(0,16rem)_minmax(0,1fr)]">
          <div className="space-y-2">
            <SectionLabel>Geblokkeerd ({blocked.length})</SectionLabel>
            {blocked.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">Geen enkele bot.</p>
            ) : (
              <ul className="space-y-1 text-[13px]">
                {blocked.map((bot) => (
                  <li key={bot.bot} className="flex items-baseline gap-2">
                    <X className="size-3.5 shrink-0 translate-y-0.5 text-red-600 dark:text-red-400" aria-hidden="true" />
                    <span>
                      {bot.bot} <span className="text-muted-foreground">· {bot.label}</span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="space-y-2">
            <SectionLabel>Toegestaan ({allowed.length})</SectionLabel>
            {allowed.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">Geen enkele bot.</p>
            ) : (
              <ul className="flex flex-wrap gap-x-1 gap-y-1 text-[13px]">
                {allowed.map((bot, index) => (
                  <li key={bot.bot}>
                    {bot.bot}
                    <span className="text-muted-foreground"> ({bot.label})</span>
                    {index < allowed.length - 1 && (
                      <span aria-hidden="true" className="px-1 text-muted-foreground">
                        ·
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </Card>
    </div>
  )
}

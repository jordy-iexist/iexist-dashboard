"use client"

// Kaart "Automatische scans" op het klantprofiel (alleen bij een bestaande klant). Bovenaan de
// hoofdschakelaar per klant, daaronder per scan een eigen schakelaar met ritme, dag en tijd,
// gegroepeerd zoals de backend ze aanlevert, en onderaan de vaste rondes die al automatisch
// draaien (vast tijdstip, per klant aan/uit of een frequentie; los van de hoofdschakelaar).
// Opslaan gaat per regel; elk antwoord van de backend is de hele kaart.

import Link from "next/link"
import { Loader2 } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { selectClass, Switch } from "@/components/klanten/analyses/form-controls"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  CADENCE_LABELS,
  DAYS_OF_MONTH,
  fetchScanSchedules,
  FIXED_OPTION_LABELS,
  formatDay,
  formatMoment,
  RUN_STATUS_LABELS,
  saveFixedScan,
  saveScanSchedule,
  SCAN_GROUPS,
  setAutoScansEnabled,
  settingsKey,
  settingsOf,
  TIME_OPTIONS,
  usesWeekday,
  WEEKDAY_LABELS,
  withCadence,
  type Cadence,
  type CustomerScanSchedules,
  type FixedScan,
  type ScanSchedule,
  type ScheduleSettings,
} from "@/lib/scan-schedules"
import { cn } from "@/lib/utils"

const linkClass = "font-medium text-foreground underline underline-offset-2 hover:no-underline"

function errorText(error: unknown, fallback: string) {
  return error instanceof Error && error.message ? error.message : fallback
}

// --- Statusregel ----------------------------------------------------------------------------------

/** "Volgende: ma 22 dec 06:00 · Laatste: voltooid 15 dec — Bekijk", plus de reden bij mislukt/overgeslagen. */
function StatusLine({ schedule, active }: { schedule: ScanSchedule; active: boolean }) {
  const pieces: React.ReactNode[] = []

  const retryUntil = formatMoment(schedule.retry_until)
  const next = formatMoment(schedule.next_run_at)
  if (schedule.enabled && retryUntil) {
    pieces.push(<span key="retry">Wacht op lopende scan, uiterlijk {retryUntil}</span>)
  } else if (schedule.enabled && active && next) {
    pieces.push(<span key="next">Volgende: {next}</span>)
  }

  if (schedule.last_status) {
    const when =
      schedule.last_status === "queued" ? formatMoment(schedule.last_run_at) : formatDay(schedule.last_run_at)
    pieces.push(
      <span key="last">
        Laatste: {RUN_STATUS_LABELS[schedule.last_status]}
        {when && ` ${when}`}
        {schedule.last_link && (
          <>
            {" — "}
            <Link href={schedule.last_link} className={linkClass}>
              Bekijk
            </Link>
          </>
        )}
      </span>
    )
  }

  const message =
    (schedule.last_status === "failed" || schedule.last_status === "skipped") && schedule.last_message
      ? schedule.last_message
      : null

  if (pieces.length === 0 && !message) return null
  return (
    <div className="space-y-0.5 text-xs text-muted-foreground">
      {pieces.length > 0 && (
        <p>
          {pieces.map((piece, index) => (
            <span key={index}>
              {index > 0 && " · "}
              {piece}
            </span>
          ))}
        </p>
      )}
      {message && (
        <p className={cn(schedule.last_status === "failed" && "text-red-700 dark:text-red-300")}>{message}</p>
      )}
    </div>
  )
}

// --- Eén scan -------------------------------------------------------------------------------------

function ScheduleRow({
  customerId,
  schedule,
  active,
  onSaved,
}: {
  customerId: string
  schedule: ScanSchedule
  /** Hoofdschakelaar van de klant; uit = regel gedimd, maar wel instelbaar. */
  active: boolean
  onSaved: (data: CustomerScanSchedules) => void
}) {
  const saved = settingsOf(schedule)
  const savedKey = settingsKey(saved)
  const [draft, setDraft] = useState<ScheduleSettings>(saved)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Na opslaan (van deze of een andere regel) komt de kaart opnieuw binnen. Alleen als de
  // opgeslagen instelling van déze regel verandert, gaat de invoer terug naar de nieuwe stand.
  const [prevKey, setPrevKey] = useState(savedKey)
  if (savedKey !== prevKey) {
    setPrevKey(savedKey)
    setDraft(saved)
  }

  const dirty = settingsKey(draft) !== savedKey
  const unavailable = !schedule.available
  // Niet beschikbaar: alleen uitzetten kan nog (als hij toch aan staat).
  const locked = unavailable && !schedule.enabled
  const idBase = `scan-${schedule.scan_type}`

  async function save(next: ScheduleSettings) {
    setBusy(true)
    setError(null)
    try {
      onSaved(await saveScanSchedule(customerId, schedule.scan_type, next))
      return true
    } catch (err) {
      setError(errorText(err, "Kon de planning niet opslaan."))
      return false
    } finally {
      setBusy(false)
    }
  }

  // De schakelaar slaat direct op, samen met eventueel gewijzigd ritme, dag en tijd.
  // Mislukt dat, dan springt hij terug; de andere invoer blijft staan.
  async function toggle(enabled: boolean) {
    setDraft((current) => ({ ...current, enabled }))
    const ok = await save({ ...draft, enabled })
    if (!ok) setDraft((current) => ({ ...current, enabled: !enabled }))
  }

  const cadences = schedule.allowed_cadences.length > 0 ? schedule.allowed_cadences : [schedule.cadence]
  const times = TIME_OPTIONS.includes(draft.time_of_day) ? TIME_OPTIONS : [draft.time_of_day, ...TIME_OPTIONS]
  const controlsDisabled = busy || locked

  return (
    <li className="space-y-2 py-3">
      <div className={cn("space-y-2", !active && "opacity-60")}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Switch
            id={`${idBase}-switch`}
            checked={draft.enabled && !locked}
            onCheckedChange={(enabled) => void toggle(enabled)}
            disabled={controlsDisabled}
            label={schedule.label}
          />
          {busy && <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Opslaan…" />}
          {dirty && !busy && !locked && (
            <Button size="sm" className="ml-auto h-7 font-semibold" onClick={() => void save(draft)}>
              Opslaan
            </Button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 pl-11">
          <select
            aria-label={`Ritme van ${schedule.label}`}
            className={cn(selectClass, "h-8 w-auto")}
            value={draft.cadence}
            disabled={controlsDisabled}
            onChange={(e) =>
              setDraft((current) =>
                withCadence(current, e.target.value as Cadence, {
                  weekday: schedule.weekday,
                  day_of_month: schedule.day_of_month,
                })
              )
            }
          >
            {cadences.map((cadence) => (
              <option key={cadence} value={cadence}>
                {CADENCE_LABELS[cadence] ?? cadence}
              </option>
            ))}
          </select>

          {usesWeekday(draft.cadence) ? (
            <select
              aria-label={`Weekdag van ${schedule.label}`}
              className={cn(selectClass, "h-8 w-auto")}
              value={draft.weekday ?? 0}
              disabled={controlsDisabled}
              onChange={(e) => setDraft((current) => ({ ...current, weekday: Number(e.target.value) }))}
            >
              {WEEKDAY_LABELS.map((label, index) => (
                <option key={label} value={index}>
                  {label}
                </option>
              ))}
            </select>
          ) : (
            <select
              aria-label={`Dag van de maand van ${schedule.label}`}
              className={cn(selectClass, "h-8 w-auto")}
              value={draft.day_of_month ?? 1}
              disabled={controlsDisabled}
              onChange={(e) => setDraft((current) => ({ ...current, day_of_month: Number(e.target.value) }))}
            >
              {DAYS_OF_MONTH.map((day) => (
                <option key={day} value={day}>
                  dag {day}
                </option>
              ))}
            </select>
          )}

          <span className="text-[13px] text-muted-foreground">om</span>
          <select
            aria-label={`Tijd van ${schedule.label}`}
            className={cn(selectClass, "h-8 w-auto")}
            value={draft.time_of_day}
            disabled={controlsDisabled}
            onChange={(e) => setDraft((current) => ({ ...current, time_of_day: e.target.value }))}
          >
            {times.map((time) => (
              <option key={time} value={time}>
                {time}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-0.5 pl-11">
          {unavailable && schedule.unavailable_reason && (
            <p className="text-xs text-muted-foreground">{schedule.unavailable_reason}</p>
          )}
          {schedule.cost_hint && <p className="text-xs text-muted-foreground">{schedule.cost_hint}</p>}
          <StatusLine schedule={schedule} active={active} />
        </div>
      </div>

      {error && (
        <p role="alert" className="pl-11 text-[13px] text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
    </li>
  )
}

// --- Vaste rondes ---------------------------------------------------------------------------------

function FixedRow({
  customerId,
  item,
  onSaved,
}: {
  customerId: string
  item: FixedScan
  onSaved: (data: CustomerScanSchedules) => void
}) {
  // Tijdens opslaan toont de regel de nieuwe keuze; mislukt het, dan springt hij terug naar
  // de opgeslagen stand (`item.value`) en staat de fout eronder.
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const value = pending ?? item.value
  const busy = pending !== null
  // Niet beschikbaar: alleen uitzetten kan nog (als hij toch aan staat).
  const locked = !item.available && item.value === "off"
  const disabled = busy || locked
  const id = `fixed-${item.key}`

  async function change(next: string) {
    if (next === item.value) return
    setPending(next)
    setError(null)
    try {
      onSaved(await saveFixedScan(customerId, item.key, next))
    } catch (err) {
      setError(errorText(err, "Kon de instelling niet opslaan."))
    } finally {
      setPending(null)
    }
  }

  const options = item.options.includes(value) ? item.options : [value, ...item.options]

  return (
    <li className="space-y-1 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {item.control === "frequency" ? (
          <>
            <label htmlFor={id} className={cn("pl-11 font-medium", locked && "opacity-70")}>
              {item.label}
            </label>
            <select
              id={id}
              className={cn(selectClass, "h-8 w-auto")}
              value={value}
              disabled={disabled}
              onChange={(e) => void change(e.target.value)}
            >
              {options.map((option) => (
                <option key={option} value={option} disabled={!item.available && option !== "off" && option !== value}>
                  {FIXED_OPTION_LABELS[option] ?? option}
                </option>
              ))}
            </select>
          </>
        ) : (
          <Switch
            id={id}
            checked={value === "on"}
            onCheckedChange={(on) => void change(on ? "on" : "off")}
            disabled={disabled}
            label={item.label}
          />
        )}
        {busy && <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Opslaan…" />}
        <Link
          href={item.link}
          className="ml-auto text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground"
        >
          Naar pagina
        </Link>
      </div>
      <div className="space-y-0.5 pl-11">
        <p className="text-xs text-muted-foreground">{item.description}</p>
        {!item.available && item.unavailable_reason && (
          <p className="text-xs text-muted-foreground">{item.unavailable_reason}</p>
        )}
        {error && (
          <p role="alert" className="text-[13px] text-red-700 dark:text-red-300">
            {error}
          </p>
        )}
      </div>
    </li>
  )
}

function GroupHeading({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="pt-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">{children}</h3>
  )
}

// --- Kaart ----------------------------------------------------------------------------------------

export function AutomatischeScansKaart({ customerId }: { customerId: string }) {
  const [data, setData] = useState<CustomerScanSchedules | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [masterBusy, setMasterBusy] = useState(false)
  const [masterError, setMasterError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setData(await fetchScanSchedules(customerId))
      setLoadError(null)
    } catch (err) {
      setLoadError(errorText(err, "Kon de automatische scans niet laden."))
    }
  }, [customerId])

  useEffect(() => {
    void load()
  }, [load])

  async function toggleMaster(enabled: boolean) {
    setMasterBusy(true)
    setMasterError(null)
    try {
      setData(await setAutoScansEnabled(customerId, enabled))
    } catch (err) {
      setMasterError(errorText(err, "Kon de automatische scans niet aan- of uitzetten."))
    } finally {
      setMasterBusy(false)
    }
  }

  const active = data?.auto_scans_enabled ?? false

  return (
    <div id="automatische-scans" className="min-w-0 scroll-mt-6">
      <ResultCard
        id="profiel-automatische-scans"
        title="Automatische scans"
        description="Per scan een ritme, dag en tijd (Nederlandse tijd). Een scan draait alleen als de hoofdschakelaar én de scan zelf aan staan."
      >
        {!data ? (
          loadError ? (
            <Notice
              tone="red"
              action={
                <Button size="sm" variant="outline" onClick={() => void load()}>
                  Opnieuw
                </Button>
              }
            >
              {loadError}
            </Notice>
          ) : (
            <div className="space-y-3" aria-busy="true">
              <Skeleton className="h-5 w-64" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-3/4" />
              <span className="sr-only">Automatische scans laden…</span>
            </div>
          )
        ) : (
          <div className="flex flex-col gap-3 text-sm">
            <div className="space-y-1 border-b pb-3">
              <div className="flex items-center gap-3">
                <Switch
                  id="auto-scans-master"
                  checked={active}
                  onCheckedChange={(enabled) => void toggleMaster(enabled)}
                  disabled={masterBusy}
                  label="Automatische scans voor deze klant"
                />
                {masterBusy && (
                  <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Opslaan…" />
                )}
              </div>
              {!active && (
                <p className="pl-11 text-[13px] text-muted-foreground">
                  Uit — er draait niets automatisch voor deze klant
                </p>
              )}
              {masterError && (
                <p role="alert" className="pl-11 text-[13px] text-red-700 dark:text-red-300">
                  {masterError}
                </p>
              )}
            </div>

            {SCAN_GROUPS.map((group) => {
              const rows = data.schedules.filter((schedule) => schedule.group === group.key)
              if (rows.length === 0) return null
              return (
                <section key={group.key} aria-label={group.label}>
                  <GroupHeading>{group.label}</GroupHeading>
                  <ul className="divide-y">
                    {rows.map((schedule) => (
                      <ScheduleRow
                        key={schedule.scan_type}
                        customerId={customerId}
                        schedule={schedule}
                        active={active}
                        onSaved={setData}
                      />
                    ))}
                  </ul>
                </section>
              )
            })}

            {data.fixed.length > 0 && (
              <section aria-label="Draait al automatisch" className="border-t pt-1">
                <GroupHeading>Draait al automatisch</GroupHeading>
                <p className="text-xs text-muted-foreground">
                  Vast tijdstip voor alle klanten; los van de schakelaar hierboven
                </p>
                <ul className="divide-y">
                  {data.fixed.map((item) => (
                    <FixedRow key={item.key} customerId={customerId} item={item} onSaved={setData} />
                  ))}
                </ul>
              </section>
            )}
          </div>
        )}
      </ResultCard>
    </div>
  )
}

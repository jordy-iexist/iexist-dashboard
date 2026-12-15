"use client"

import { Bot, ChevronDown, ExternalLink, Loader2, Send } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { CheckDetails } from "@/components/livegang/CheckDetails"
import { ChangesLink } from "@/components/livegang/ChangesWorkspace"
import { IssueDetails } from "@/components/livegang/IssueDetails"
import {
  bucketExtent,
  commonStatus,
  displayPath,
  formatDate,
  hasIssueDetails,
  isSitewide,
  issueDetailData,
  shownCode,
  STATUS_OPTIONS,
  unpushedIds,
  type IssueBucket,
} from "@/components/livegang/scan/issues-logic"
import { SectionLabel, SeverityDot } from "@/components/livegang/scan/ui"
import {
  formatCount,
  ISSUE_STATUS_LABELS,
  valueBoostOf,
  type IssueStatus,
  type LaunchScanIssue,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/**
 * Status als keuzelijst ("Open ▾"). Een gewone `<select>` over een rustige tekst, zodat toetsenbord en mobiel
 * vanzelf werken. `value` null = de punten verschillen ("Gemengd").
 */
export function StatusSelect({
  value,
  onChange,
  disabled = false,
  ariaLabel,
  prefix,
  outline = false,
  className,
}: {
  value: IssueStatus | null
  onChange: (status: IssueStatus) => void
  disabled?: boolean
  ariaLabel: string
  /** Tekst vóór de keuze, bijv. "Status". */
  prefix?: string
  /** Met rand (in de voet van het paneel); zonder rand in de lijst. */
  outline?: boolean
  className?: string
}) {
  const shown = value ? ISSUE_STATUS_LABELS[value] : "Gemengd"
  return (
    <label
      className={cn(
        "relative inline-flex shrink-0 items-center gap-1 rounded-md text-[13px] whitespace-nowrap focus-within:ring-[3px] focus-within:ring-ring/50",
        outline ? "h-9 border bg-card pr-8 pl-3 font-medium" : "h-7 pr-5 pl-1.5 hover:bg-muted",
        disabled && "opacity-60",
        className
      )}
    >
      {prefix && <span className="text-muted-foreground">{prefix}:</span>}
      <span className={cn(!value && "text-muted-foreground")}>{shown}</span>
      <ChevronDown
        className={cn("pointer-events-none absolute size-3.5 text-muted-foreground", outline ? "right-2.5 size-4" : "right-0.5")}
        aria-hidden="true"
      />
      <select
        aria-label={ariaLabel}
        value={value ?? ""}
        disabled={disabled}
        onChange={(e) => {
          if (e.target.value) onChange(e.target.value as IssueStatus)
        }}
        className="absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
      >
        {!value && (
          <option value="" disabled>
            Gemengd
          </option>
        )}
        {STATUS_OPTIONS.map((s) => (
          <option key={s} value={s}>
            {ISSUE_STATUS_LABELS[s]}
          </option>
        ))}
      </select>
    </label>
  )
}

/** Alle punten hebben dezelfde tekst: één keer tonen; anders per pagina. */
function sharedText(values: (string | null | undefined)[]): string | null {
  const first = values[0]?.trim() || null
  if (!first) return values.every((v) => !v?.trim()) ? "" : null
  return values.every((v) => (v?.trim() || null) === first) ? first : null
}

/**
 * Extra's voor het paneel buiten fase 1 (de Monitor): een andere kop boven de uitleg, een zin over de pagina
 * vóór de uitleg en een grijze regel per pagina. Zonder deze prop ziet het paneel eruit als in fase 1.
 */
export type IssueSheetContext = {
  /** Kop boven de uitleg in plaats van "Wat is er aan de hand", bijv. "Wat de monitor zag". */
  descriptionTitle?: string
  /** Zin vóór de uitleg als de soort over één pagina gaat; null = geen. */
  pageEvent?: (url: string) => string | null
  /** Grijze regel onder de pagina in de lijst; null = geen. */
  pageContext?: (url: string) => React.ReactNode
  /** Tekst vóór de datum in de kop, in plaats van "Gevonden op". */
  foundLabel?: string
}

type IssueSheetProps = {
  /** Soort die open staat (met de actuele punten); null = dicht. */
  bucket: IssueBucket | null
  /** Monday-hoofditem van deze soort (bestaat pas na de eerste keer doorzetten). */
  mondayUrl: string | null
  busy: boolean
  /** Voortgang van doorzetten ("3 / 10"), of null. */
  pushing: string | null
  onClose: () => void
  onStatus: (ids: string[], status: IssueStatus) => void
  /** `label`: hoofditem waaronder de punten als subitems komen (voor de bevestiging). */
  onPush: (ids: string[], label?: string) => void
  onPrompt: (issue: LaunchScanIssue) => void
  context?: IssueSheetContext
}

/** Paneel rechts met één soort actiepunt: uitleg, aanpak en de pagina's, met acties per pagina en voor de hele soort. */
export function IssueSheet({
  bucket,
  mondayUrl,
  busy,
  pushing,
  onClose,
  onStatus,
  onPush,
  onPrompt,
  context,
}: IssueSheetProps) {
  return (
    <Sheet open={bucket !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 p-0 sm:max-w-2xl">
        {bucket && (
          <SheetBody
            bucket={bucket}
            mondayUrl={mondayUrl}
            busy={busy}
            pushing={pushing}
            onStatus={onStatus}
            onPush={onPush}
            onPrompt={onPrompt}
            context={context}
          />
        )}
      </SheetContent>
    </Sheet>
  )
}

function SheetBody({
  bucket,
  mondayUrl,
  busy,
  pushing,
  onStatus,
  onPush,
  onPrompt,
  context,
}: Omit<IssueSheetProps, "bucket" | "onClose"> & { bucket: IssueBucket }) {
  const issues = bucket.issues
  const code = shownCode(bucket.code)
  const ruleCode = shownCode(bucket.rule)
  const description = sharedText(issues.map((i) => i.description))
  // Eén pagina: de zin over die pagina (Monitor) staat vóór de uitleg.
  const singleUrl = issues.length === 1 ? issues[0].url : null
  const event = singleUrl && context?.pageEvent ? context.pageEvent(singleUrl) : null
  const shownDescription = [event, description].filter(Boolean).join(" ") || null
  const recommendation = sharedText(issues.map((i) => i.recommendation))
  // Verschilt de tekst per actiepunt, dan staat hij bij elke pagina (alleen het deel dat verschilt).
  const perIssueText: TextParts = { description: description === null, recommendation: recommendation === null }
  const unpushed = unpushedIds(issues)
  const status = commonStatus(issues)
  const found = formatDate(issues.map((i) => i.created_at).sort()[0])
  const sitewide = isSitewide(bucket)
  const ids = issues.map((i) => i.id)

  return (
    <>
      <SheetHeader className="gap-1 border-b px-6 pt-5 pb-4">
        <p className="pr-8 text-xs text-muted-foreground">
          {[code, bucket.sectionLabel, `${ruleCode ? `${ruleCode} ` : ""}${bucket.ruleLabel}`].filter(Boolean).join(" · ")}
        </p>
        <SheetTitle className="pr-8 text-lg leading-snug">{bucket.label}</SheetTitle>
        <SheetDescription asChild>
          <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
            <SeverityDot severity={bucket.severity} className="text-foreground" />
            <span className="tabular-nums">{bucketExtent(bucket)}</span>
            {found && (
              <span>
                {context?.foundLabel ?? "Gevonden op"} {found}
              </span>
            )}
          </div>
        </SheetDescription>
      </SheetHeader>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-5">
        {(shownDescription || recommendation) && (
          <div className="space-y-4">
            {shownDescription && (
              <div className="space-y-1">
                <h3 className="text-[13px] font-semibold">{context?.descriptionTitle ?? "Wat is er aan de hand"}</h3>
                <p className="text-[13px] leading-relaxed text-foreground/90">{shownDescription}</p>
              </div>
            )}
            {recommendation && (
              <div className="rounded-lg border bg-muted/40 px-4 py-3">
                <h3 className="text-[13px] font-semibold">Aanpak</h3>
                <p className="mt-1 text-[13px] leading-relaxed text-foreground/90">{recommendation}</p>
              </div>
            )}
          </div>
        )}

        {sitewide ? (
          <SitewideIssue
            issue={issues[0]}
            showText={perIssueText}
            busy={busy}
            onStatus={(next) => onStatus([issues[0].id], next)}
            onPush={() => onPush([issues[0].id])}
            onPrompt={() => onPrompt(issues[0])}
          />
        ) : (
          <div className="space-y-2">
            <SectionLabel>
              {issues.every((i) => !i.url) ? "Actiepunten" : "Pagina's"} ({issues.length})
            </SectionLabel>
            <ul className="divide-y rounded-xl border bg-card">
              {issues.map((issue) => (
                <PageRow
                  key={issue.id}
                  issue={issue}
                  bucketLabel={bucket.label}
                  showText={perIssueText}
                  pageContext={issue.url && context?.pageContext ? context.pageContext(issue.url) : null}
                  busy={busy}
                  onStatus={(next) => onStatus([issue.id], next)}
                  onPush={() => onPush([issue.id])}
                  onPrompt={() => onPrompt(issue)}
                />
              ))}
            </ul>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t px-6 py-4">
        {issues.length === 1 && (
          <Button variant="outline" onClick={() => onPrompt(issues[0])}>
            <Bot className={cn(issues[0].fix_prompt_at && "text-primary")} aria-hidden="true" />
            Prompt voor Claude
          </Button>
        )}
        {unpushed.length > 0 && (
          <Button variant="outline" disabled={busy} onClick={() => onPush(unpushed, bucket.label)}>
            {pushing ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
            {pushing ? `Doorzetten… ${pushing}` : `Doorzetten naar Monday (${unpushed.length})`}
          </Button>
        )}
        {mondayUrl && (
          <a
            href={mondayUrl}
            target="_blank"
            rel="noreferrer noopener"
            title="Hoofditem in Monday openen"
            className="inline-flex h-9 items-center gap-1 px-1 text-[13px] text-primary hover:underline"
          >
            Monday-item <ExternalLink className="size-3.5" aria-hidden="true" />
          </a>
        )}
        <StatusSelect
          outline
          prefix={issues.length > 1 ? "Status (alle)" : "Status"}
          value={status}
          disabled={busy}
          onChange={(next) => onStatus(ids, next)}
          ariaLabel={issues.length > 1 ? `Status van alle ${issues.length} punten` : "Status"}
          className="ml-auto"
        />
      </div>
    </>
  )
}

type TextParts = { description: boolean; recommendation: boolean }

type RowProps = {
  issue: LaunchScanIssue
  busy: boolean
  onStatus: (status: IssueStatus) => void
  onPush: () => void
  onPrompt: () => void
}

/** Knoppen per actiepunt: status, prompt, Monday, Aanpassingen (en eventueel het uitklappen van de details). */
function IssueActions({ issue, busy, onStatus, onPush, onPrompt, children }: RowProps & { children?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      <StatusSelect value={issue.status} disabled={busy} onChange={onStatus} ariaLabel="Status" className="-ml-1.5" />
      <button
        type="button"
        onClick={onPrompt}
        title={issue.fix_prompt_at ? "Prompt voor Claude (al gemaakt)" : "Prompt voor Claude maken"}
        className={cn(
          "inline-flex h-7 items-center gap-1 rounded-md px-1 hover:text-primary focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          issue.fix_prompt_at ? "text-primary" : "text-muted-foreground"
        )}
      >
        <Bot className="size-3.5" aria-hidden="true" />
        Prompt
      </button>
      {issue.external_url ? (
        <a
          href={issue.external_url}
          target="_blank"
          rel="noreferrer noopener"
          title="Item in Monday openen"
          className="inline-flex h-7 items-center gap-1 text-primary hover:underline"
        >
          Monday <ExternalLink className="size-3" aria-hidden="true" />
        </a>
      ) : (
        <button
          type="button"
          disabled={busy}
          onClick={onPush}
          title="Doorzetten naar Monday"
          className="inline-flex h-7 items-center gap-1 rounded-md px-1 text-muted-foreground hover:text-primary focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-50"
        >
          <Send className="size-3.5" aria-hidden="true" />
          Doorzetten
        </button>
      )}
      {issue.url && <ChangesLink url={issue.url} />}
      {children}
    </div>
  )
}

function IssueText({ issue, parts }: { issue: LaunchScanIssue; parts: TextParts }) {
  if (!(parts.description && issue.description) && !(parts.recommendation && issue.recommendation)) return null
  return (
    <div className="space-y-2 text-[13px]">
      {parts.description && issue.description && <p className="text-foreground/90">{issue.description}</p>}
      {parts.recommendation && issue.recommendation && (
        <p className="rounded-lg border bg-muted/40 px-3 py-2">
          <span className="font-medium">Aanpak: </span>
          {issue.recommendation}
        </p>
      )}
    </div>
  )
}

function IssueDetailBlock({ issue }: { issue: LaunchScanIssue }) {
  const data = issueDetailData(issue)
  if (data !== null) return <CheckDetails itemKey={issue.issue_type} details={data} />
  if (issue.issue_type.startsWith("c4_")) return null
  return <IssueDetails details={issue.details} />
}

function ValueBoostLine({ issue }: { issue: LaunchScanIssue }) {
  const boost = valueBoostOf(issue.details)
  if (!boost) return null
  return (
    <p
      className="mt-0.5 inline-flex cursor-help items-center gap-1.5 text-xs text-muted-foreground"
      title={
        boost.from
          ? `Prioriteit verhoogd (was ${boost.from}): deze pagina heeft verkeer of backlinks volgens Ahrefs.`
          : "Deze pagina heeft verkeer of backlinks volgens Ahrefs."
      }
    >
      <span aria-hidden="true" className="inline-block size-1.5 rounded-full bg-blue-500" />
      Pagina met waarde · {formatCount(boost.org_traffic ?? 0)} bezoeken · {formatCount(boost.refdomains ?? 0)} domeinen
    </p>
  )
}

function PageRow({
  issue,
  bucketLabel,
  showText,
  pageContext = null,
  ...actions
}: RowProps & { bucketLabel: string; showText: TextParts; pageContext?: React.ReactNode }) {
  const ownText = (showText.description && !!issue.description) || (showText.recommendation && !!issue.recommendation)
  const expandable = ownText || hasIssueDetails(issue)
  // De titel kan extra informatie bevatten, bijv. "(72 tekens)"; alleen tonen als hij iets toevoegt.
  const extraTitle = issue.title && issue.title !== bucketLabel ? issue.title : null
  return (
    <li className="px-4 py-3">
      <Collapsible className="group/page">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            {issue.url ? (
              <a
                href={issue.url}
                target="_blank"
                rel="noreferrer noopener"
                title={`${issue.url} openen in een nieuw tabblad`}
                className="text-[13px] font-medium break-all hover:text-primary hover:underline"
              >
                {displayPath(issue.url)}
              </a>
            ) : (
              <p className="text-[13px] font-medium">{issue.title}</p>
            )}
            {issue.url && extraTitle && <p className="mt-0.5 text-xs break-words text-muted-foreground">{extraTitle}</p>}
            {pageContext && <p className="mt-0.5 text-xs text-muted-foreground">{pageContext}</p>}
            <ValueBoostLine issue={issue} />
          </div>
          {issue.url && (
            <a
              href={issue.url}
              target="_blank"
              rel="noreferrer noopener"
              aria-label="Pagina openen"
              title="Pagina openen"
              className="mt-0.5 shrink-0 text-muted-foreground hover:text-primary"
            >
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </a>
          )}
        </div>
        <div className="mt-1.5">
          <IssueActions issue={issue} {...actions}>
            {expandable && (
              <CollapsibleTrigger className="ml-auto inline-flex h-7 items-center gap-1 rounded-md px-1 text-muted-foreground hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
                Details
                <ChevronDown className="size-3.5 transition-transform group-data-[state=open]/page:rotate-180" aria-hidden="true" />
              </CollapsibleTrigger>
            )}
          </IssueActions>
        </div>
        {expandable && (
          <CollapsibleContent className="mt-2 space-y-3">
            <IssueText issue={issue} parts={showText} />
            <IssueDetailBlock issue={issue} />
          </CollapsibleContent>
        )}
      </Collapsible>
    </li>
  )
}

/** Sitebreed punt zonder URL: geen paginalijst, de details staan direct open. */
function SitewideIssue({ issue, showText, ...actions }: RowProps & { showText: TextParts }) {
  return (
    <div className="space-y-3">
      <SectionLabel>Sitebreed</SectionLabel>
      <div className="space-y-3 rounded-xl border bg-card px-4 py-3">
        <div>
          <p className="text-[13px] font-medium">{issue.title}</p>
          <ValueBoostLine issue={issue} />
        </div>
        <IssueActions issue={issue} {...actions} />
        <IssueText issue={issue} parts={showText} />
        <IssueDetailBlock issue={issue} />
      </div>
    </div>
  )
}

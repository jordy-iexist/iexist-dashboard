"use client"

import { Check, ChevronDown, Copy, Loader2, RefreshCw, ThumbsDown, ThumbsUp, Trash2, Upload } from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import {
  ReplacedDefaultTypes,
  SchemaEntities,
  SchemaOmitted,
  SchemaPlaceholders,
  SchemaProblems,
  SchemaScriptView,
  SchemaStaleNotice,
  SchemaTargetInfo,
  type SchemaEditState,
} from "@/components/livegang/SchemaMarkupParts"
import { SchemaTypePicker } from "@/components/livegang/SchemaTypePicker"
import {
  expectedTypes,
  joinTypes,
  presentTypes,
  schemaTypeLabel,
  targetTypesOf,
  typesToMake,
} from "@/components/livegang/scan/geo-schema-logic"
import { ActionMenu, SectionLabel, type ActionMenuItem } from "@/components/livegang/scan/ui"
import {
  createSchemaMarkup,
  fetchSchemaOverview,
  formatDateTime,
  PAGE_TYPE_LABELS,
  placeSchemaMarkup,
  removeSchemaMarkup,
  reviewSchemaMarkup,
  saveSchemaMarkupContent,
  type LaunchScanPage,
  type SchemaMarkupResponse,
  type SchemaReviewStatus,
} from "@/lib/launch-checklist"

const SOURCE_LABELS: Record<string, string> = { rule: "regel", ai: "AI", manual: "handmatig" }

type PlacementAction = "place" | "remove"
/** Vraagt eerst een bevestiging: plaatsen/verwijderen, handmatige wijzigingen overschrijven of weggooien. */
type ConfirmAction = PlacementAction | "regenerate" | "close"
type Busy = PlacementAction | SchemaReviewStatus | null

const linkClass = "break-all font-medium underline underline-offset-2 hover:no-underline"
const confirmBox =
  "shrink-0 space-y-2 border-t border-amber-200 bg-amber-50 px-6 py-3 text-[13px] text-amber-950 dark:border-amber-500/30 dark:bg-amber-900/20 dark:text-amber-100"

function shortDate(value: string | null | undefined): string {
  if (!value) return "—"
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })
}

export type SchemaPageSheetProps = {
  /** Nulmeting (bron van de pagina's en de schemavoorstellen). */
  scanId: string
  page: LaunchScanPage
  onClose: () => void
  /** Na elk antwoord met een voorstel: voorstel, beoordeling en plaatsing in de rij bijwerken. */
  onResult: (pageId: string, result: SchemaMarkupResponse) => void
  /** Paginatype wijzigen (geldt ook voor volgende scans); gooit bij een fout niet, de lijst toont hem. */
  onChangePageType: (page: LaunchScanPage, pageType: string) => Promise<void>
  /** Eigen schema-types zetten (null = automatisch); gooit bij een fout. */
  onApplyTargetTypes: (pageIds: string[], types: string[] | null) => Promise<number>
  /** Het paginatype wordt opgeslagen. */
  savingType: boolean
}

/**
 * Paneel rechts voor één pagina op de tab Schema: paginatype, aanwezig schema, wat er gemaakt wordt, het
 * JSON-LD-voorstel met de controle, en onderaan kopiëren, afkeuren en goedkeuren. Plaatsen in Rank Math,
 * van de site halen en opnieuw genereren staan onder ⋯ (met bevestiging). Een voorstel wordt alleen gemaakt
 * na "Schema genereren"; bij openen wordt alleen het opgeslagen voorstel opgehaald. Mount per pagina (`key`).
 */
export function SchemaPageSheet({
  scanId,
  page,
  onClose,
  onResult,
  onChangePageType,
  onApplyTargetTypes,
  savingType,
}: SchemaPageSheetProps) {
  const [result, setResult] = useState<SchemaMarkupResponse | null>(null)
  // loading = opgeslagen voorstel ophalen; generating = model maakt een (nieuw) voorstel.
  const [phase, setPhase] = useState<"loading" | "ready" | "generating">("loading")
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmAction | null>(null)
  const [busy, setBusy] = useState<Busy>(null)
  const [edit, setEdit] = useState<SchemaEditState>({ editing: false, dirty: false })
  const [editingType, setEditingType] = useState(false)
  // Alleen het antwoord op de laatste aanvraag telt.
  const requestRef = useRef(0)
  const onResultRef = useRef(onResult)
  useEffect(() => {
    onResultRef.current = onResult
  })

  // Bij openen: alleen het opgeslagen voorstel (zonder modelaanroep).
  useEffect(() => {
    const id = ++requestRef.current
    fetchSchemaOverview(scanId, [page.id]).then(
      (data) => {
        if (id !== requestRef.current) return
        setResult(data.items.find((item) => item.page_id === page.id)?.result ?? null)
        setPhase("ready")
      },
      (err: unknown) => {
        if (id !== requestRef.current) return
        setError((err as Error).message)
        setPhase("ready")
      }
    )
  }, [scanId, page.id])

  function accept(next: SchemaMarkupResponse, id: number) {
    // Ook na sluiten doorgeven, zodat de rij in de lijst klopt.
    onResultRef.current(page.id, next)
    if (id !== requestRef.current) return false
    setResult(next)
    return true
  }

  function generate(regenerate: boolean) {
    // Een handmatig bewerkt voorstel wordt overschreven: eerst bevestigen.
    if (regenerate && result?.edited && confirm !== "regenerate") {
      setError(null)
      setConfirm("regenerate")
      return
    }
    const id = ++requestRef.current
    setPhase("generating")
    setError(null)
    setCopied(false)
    setConfirm(null)
    createSchemaMarkup(scanId, page.id, regenerate).then(
      (next) => {
        if (accept(next, id)) setPhase("ready")
      },
      (err: unknown) => {
        if (id !== requestRef.current) return
        setError((err as Error).message)
        setPhase("ready")
      }
    )
  }

  function runPlacement(action: PlacementAction) {
    const id = ++requestRef.current
    setBusy(action)
    setError(null)
    const call = action === "place" ? placeSchemaMarkup : removeSchemaMarkup
    call(scanId, page.id).then(
      (next) => {
        if (accept(next, id)) {
          setConfirm(null)
          setBusy(null)
        }
      },
      (err: unknown) => {
        if (id !== requestRef.current) return
        setError((err as Error).message)
        setConfirm(null)
        setBusy(null)
      }
    )
  }

  function review(status: SchemaReviewStatus) {
    const id = ++requestRef.current
    setBusy(status)
    setError(null)
    reviewSchemaMarkup(scanId, page.id, status).then(
      (next) => {
        if (accept(next, id)) setBusy(null)
      },
      (err: unknown) => {
        if (id !== requestRef.current) return
        setError((err as Error).message)
        setBusy(null)
      }
    )
  }

  /** Slaat het bewerkte blok op; het resultaat gaat terug naar de weergave, een fout ook (die toont hem). */
  async function saveContent(jsonld: string) {
    const id = ++requestRef.current
    setError(null)
    setCopied(false)
    const next = await saveSchemaMarkupContent(scanId, page.id, jsonld)
    accept(next, id)
    return next
  }

  function onEditStateChange(state: SchemaEditState) {
    setEdit(state)
    if (!state.dirty) setConfirm((current) => (current === "close" ? null : current))
  }

  function askConfirm(action: PlacementAction) {
    setError(null)
    setConfirm(action)
  }

  function requestClose() {
    if (edit.dirty) {
      setError(null)
      setConfirm("close")
    } else {
      onClose()
    }
  }

  async function copyScript() {
    if (!result?.script) return
    try {
      await navigator.clipboard.writeText(result.script)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setError("Kopiëren naar het klembord is mislukt.")
    }
  }

  const typeLabel = PAGE_TYPE_LABELS[page.page_type ?? "overig"] ?? page.page_type ?? "Overig"
  const present = presentTypes(page)
  const make = typesToMake(page)
  const expected = expectedTypes(page)
  const hasScript = !!result && !result.nothing_missing && !!result.script
  const placement = result?.placement ?? null
  const canPlace = hasScript && !!result?.can_place
  const blockedReason = hasScript && !result?.can_place ? (result?.place_blocked_reason ?? "").trim() : ""
  const reviewStatus = result?.review_status ?? "pending"
  const working = phase !== "ready" || busy !== null
  const locked = working || confirm !== null || edit.editing
  // Elk type op het hoogste niveau wordt een eigen schema in Rank Math.
  const schemaTypes = result?.types ?? []
  const replacesDefaults = result?.replaces_default_types ?? []
  const placeFirst = reviewStatus === "approved" && canPlace && !placement?.current

  const pageLink = (
    <a href={page.url} target="_blank" rel="noreferrer noopener" className={linkClass}>
      {page.url}
    </a>
  )

  // De handlers gebruiken refs: de lijst alleen doorgeven, niet tijdens het renderen uitlezen (React-compiler).
  const menuItems: ActionMenuItem[] = [
    ...(result
      ? [
          {
            label: result.nothing_missing ? "Opnieuw controleren" : "Opnieuw genereren",
            icon: <RefreshCw aria-hidden="true" />,
            disabled: locked,
            onSelect: () => generate(true),
          },
        ]
      : []),
    ...(hasScript
      ? [
          {
            label: placement ? "Opnieuw plaatsen in Rank Math" : "Plaats in Rank Math",
            icon: <Upload aria-hidden="true" />,
            disabled: locked || !canPlace,
            title: !canPlace ? blockedReason || "Plaatsen via Rank Math kan niet voor deze pagina." : undefined,
            onSelect: () => askConfirm("place"),
          },
        ]
      : []),
    ...(placement
      ? [
          {
            label: "Verwijder van site",
            icon: <Trash2 aria-hidden="true" />,
            danger: true,
            disabled: locked,
            onSelect: () => askConfirm("remove"),
          },
        ]
      : []),
  ]

  return (
    <Sheet open onOpenChange={(open) => !open && requestClose()}>
      <SheetContent className="w-full gap-0 sm:max-w-[560px]">
        <SheetHeader className="gap-1 border-b px-6 pt-5 pb-4">
          <p className="truncate pr-6 text-xs text-muted-foreground">
            {page.path} · {typeLabel}
          </p>
          <SheetTitle className="pr-6 text-base leading-snug">{page.title || page.path}</SheetTitle>
          <SheetDescription asChild>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
              <span className="inline-flex items-center gap-1 text-foreground">
                Type via {SOURCE_LABELS[page.page_type_source ?? "rule"] ?? "regel"} ·
                {editingType ? (
                  <select
                    autoFocus
                    aria-label="Paginatype"
                    value={page.page_type ?? "overig"}
                    disabled={savingType}
                    onChange={(e) => {
                      void onChangePageType(page, e.target.value).then(() => setEditingType(false))
                    }}
                    onBlur={() => !savingType && setEditingType(false)}
                    className="h-7 rounded-md border bg-card px-1.5 text-xs"
                  >
                    {Object.entries(PAGE_TYPE_LABELS).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <button
                    type="button"
                    onClick={() => setEditingType(true)}
                    className="font-medium underline-offset-2 hover:underline"
                  >
                    Wijzigen
                  </button>
                )}
                {savingType && <Loader2 className="size-3 animate-spin" aria-hidden="true" />}
              </span>
              <span>
                Klikdiepte {page.click_depth ?? "∞"} · {page.inlinks ?? "—"} inlinks
              </span>
              {result && !result.nothing_missing && <span>Gemaakt op {shortDate(result.generated_at)}</span>}
            </div>
          </SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
          <section className="space-y-1">
            <h3 className="text-[13px] font-semibold">Aanwezig schema</h3>
            <p className="text-[13px] text-muted-foreground">
              {present.length > 0 ? `${joinTypes(present)}.` : "Geen schema gevonden op de pagina."}
            </p>
          </section>

          {page.indexable ? (
            <section className="space-y-1 rounded-lg border bg-[#f9fafb] px-4 py-3 dark:bg-muted/40">
              <div className="flex items-baseline justify-between gap-3">
                <h3 className="text-[13px] font-semibold">Te maken</h3>
                <SchemaTypePicker
                  value={targetTypesOf(page)}
                  heading="Schema-types voor deze pagina"
                  onApply={async (types) => {
                    await onApplyTargetTypes([page.id], types)
                  }}
                  autoHint={
                    <>
                      Automatisch voor {typeLabel}: {expected.map(schemaTypeLabel).join(", ") || "geen vaste types"}.
                    </>
                  }
                  note={
                    result && !result.nothing_missing
                      ? "Het bestaande voorstel blijft staan; genereer daarna opnieuw voor de nieuwe types."
                      : undefined
                  }
                  trigger={
                    <button type="button" className="text-xs font-medium underline-offset-2 hover:underline">
                      Types kiezen
                    </button>
                  }
                />
              </div>
              <p className="text-[13px]">
                {make.types.length === 0
                  ? "Niets: het verwachte schema staat al op de pagina."
                  : make.own
                    ? `${joinTypes(make.types)} (eigen keuze voor deze pagina).`
                    : `${joinTypes(make.types)} (verwacht voor een ${typeLabel.toLowerCase()}).`}
              </p>
            </section>
          ) : (
            <p className="text-[13px] text-muted-foreground">
              Deze pagina is niet indexeerbaar{page.indexability_reason ? ` (${page.indexability_reason})` : ""}; schema
              maken kan alleen voor indexeerbare pagina&apos;s.
            </p>
          )}

          {page.indexable && (
            <section className="space-y-2">
              <h3 className="text-[13px] font-semibold">Voorstel (JSON-LD)</h3>

              {phase === "loading" && <p className="text-[13px] text-muted-foreground">Voorstel ophalen…</p>}
              {phase === "generating" && (
                <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                  Schema maken… dit kan even duren.
                </p>
              )}

              {phase === "ready" && !result && !error && (
                <p className="text-[13px] text-muted-foreground">
                  Nog geen voorstel. Met &quot;Schema genereren&quot; maakt de AI een JSON-LD-blok voor de types hierboven.
                </p>
              )}

              {phase === "ready" && result?.nothing_missing && (
                <p className="text-[13px] text-muted-foreground">
                  {result.notes || "Het verwachte schema voor dit paginatype staat al op de pagina."} Er is niets gemaakt.
                </p>
              )}

              {phase === "ready" && result && !result.nothing_missing && (
                <div className="min-w-0 space-y-3">
                  <SchemaStaleNotice stale={result.stale} />
                  <SchemaPlaceholders placeholders={result.placeholders} />
                  <SchemaScriptView
                    result={result}
                    preClassName="max-h-[45dvh]"
                    onSave={saveContent}
                    editDisabled={working || confirm !== null}
                    onEditStateChange={onEditStateChange}
                  />
                  {result.problems.length > 0 ? (
                    <SchemaProblems problems={result.problems} />
                  ) : (
                    <p className="text-xs text-muted-foreground">Gecontroleerd: geen fouten gevonden.</p>
                  )}
                  <p className="text-xs text-muted-foreground">
                    {reviewStatus === "approved"
                      ? `Goedgekeurd${result.reviewed_at ? ` op ${formatDateTime(result.reviewed_at)}` : ""}.`
                      : reviewStatus === "rejected"
                        ? `Afgekeurd${result.reviewed_at ? ` op ${formatDateTime(result.reviewed_at)}` : ""}.`
                        : "Wacht op akkoord."}
                  </p>
                  <SchemaOmitted omitted={result.omitted} />
                  {result.notes && <p className="text-xs text-muted-foreground">{result.notes}</p>}
                  <Collapsible className="group/graph rounded-lg border">
                    <CollapsibleTrigger className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-[13px] font-medium focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
                      Schema van de pagina na plaatsen
                      <ChevronDown
                        className="size-4 transition-transform group-data-[state=open]/graph:rotate-180"
                        aria-hidden="true"
                      />
                    </CollapsibleTrigger>
                    <CollapsibleContent className="space-y-2 border-t px-3 py-2">
                      <SchemaTargetInfo result={result} />
                      <SchemaEntities result={result} />
                    </CollapsibleContent>
                  </Collapsible>
                  <p className="text-xs text-muted-foreground">
                    Plaatsen: met Rank Math via ⋯ hieronder, of zelf via het Schema-tabblad van de pagina (aangepast
                    schema importeren); anders in een HTML-widget onderaan de pagina in Elementor.
                  </p>
                </div>
              )}

              {phase === "ready" && placement && (
                <div className="space-y-0.5 text-xs">
                  <SectionLabel>Op de site</SectionLabel>
                  <p>
                    Geplaatst in Rank Math op {formatDateTime(placement.placed_at)}
                    {placement.site_name ? ` (${placement.site_name})` : ""}.{" "}
                    {placement.verified ? (
                      <span className="text-muted-foreground">Zichtbaar op de pagina.</span>
                    ) : (
                      <span className="text-amber-800 dark:text-amber-300">
                        Nog niet teruggevonden op de pagina, mogelijk door caching;{" "}
                        <a href={page.url} target="_blank" rel="noreferrer noopener" className={linkClass}>
                          controleer de pagina
                        </a>
                        .
                      </span>
                    )}
                  </p>
                  {!placement.current && (
                    <p className="text-amber-800 dark:text-amber-300">
                      Het voorstel is na het plaatsen {result?.edited ? "gewijzigd" : "opnieuw gegenereerd"}; op de site
                      staat nog de vorige versie. Plaats opnieuw om de site bij te werken.
                    </p>
                  )}
                </div>
              )}

              {phase === "ready" && blockedReason && <p className="text-xs text-muted-foreground">{blockedReason}</p>}
            </section>
          )}
        </div>

        {phase === "ready" && (confirm === "regenerate" || confirm === "close") && (
          <div className={confirmBox}>
            {confirm === "regenerate" ? (
              <>
                <p className="font-medium">Handmatige wijzigingen overschrijven?</p>
                <p className="text-xs">
                  Dit voorstel is handmatig bewerkt{result?.edited_at ? ` op ${formatDateTime(result.edited_at)}` : ""}.
                  Opnieuw genereren maakt een nieuw voorstel en die wijzigingen gaan verloren.
                </p>
              </>
            ) : (
              <>
                <p className="font-medium">Niet-opgeslagen wijzigingen weggooien?</p>
                <p className="text-xs">Het bewerkte blok is nog niet opgeslagen. Bij sluiten gaan de wijzigingen verloren.</p>
              </>
            )}
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <Button size="sm" variant="outline" onClick={() => setConfirm(null)}>
                {confirm === "close" ? "Verder bewerken" : "Annuleren"}
              </Button>
              {confirm === "regenerate" ? (
                <Button size="sm" onClick={() => generate(true)}>
                  Opnieuw genereren
                </Button>
              ) : (
                <Button size="sm" variant="destructive" onClick={onClose}>
                  Sluiten zonder opslaan
                </Button>
              )}
            </div>
          </div>
        )}

        {(confirm === "place" || confirm === "remove") && (
          <div className={confirmBox}>
            {confirm === "place" ? (
              <>
                <p className="font-medium">Schema op de live site zetten?</p>
                <p className="text-xs">
                  Dit schema komt via Rank Math direct op de live pagina {pageLink}
                  {placement ? "; het eerder geplaatste schema wordt vervangen." : "."}
                </p>
                {schemaTypes.length > 0 && (
                  <p className="text-xs">
                    {schemaTypes.length === 1
                      ? `Komt als één schema in Rank Math: ${schemaTypes[0]}`
                      : `Komt als ${schemaTypes.length} aparte schema's in Rank Math: ${schemaTypes.join(", ")}`}
                  </p>
                )}
                {replacesDefaults.length > 0 && (
                  <div className="space-y-1">
                    <p className="text-xs">Het standaardschema van Rank Math voor deze pagina vervalt:</p>
                    <ReplacedDefaultTypes types={replacesDefaults} />
                  </div>
                )}
              </>
            ) : (
              <>
                <p className="font-medium">Schema van de live site verwijderen?</p>
                <p className="text-xs">Het geplaatste schema wordt uit Rank Math op de live pagina {pageLink} verwijderd.</p>
              </>
            )}
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => setConfirm(null)}>
                Annuleren
              </Button>
              <Button
                size="sm"
                variant={confirm === "remove" ? "destructive" : "default"}
                disabled={busy !== null}
                onClick={() => runPlacement(confirm)}
              >
                {busy === "place" || busy === "remove" ? <Loader2 className="animate-spin" aria-hidden="true" /> : null}
                {confirm === "remove" ? (busy ? "Verwijderen…" : "Verwijderen") : busy ? "Plaatsen…" : "Plaatsen"}
              </Button>
            </div>
          </div>
        )}

        {error && (
          <p role="alert" className="shrink-0 border-t px-6 py-3 text-[13px] text-red-700 dark:text-red-400">
            {error}
          </p>
        )}

        {page.indexable && (
          <div className="flex shrink-0 flex-wrap items-center gap-2 border-t px-6 py-4">
            {(!!result || !!placement) && <ActionMenu items={menuItems} align="start" ariaLabel="Meer schema-acties" />}
            {hasScript ? (
              <>
                <Button variant="outline" disabled={working} onClick={() => void copyScript()}>
                  {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />} {copied ? "Gekopieerd" : "Kopiëren"}
                </Button>
                <Button
                  variant="outline"
                  disabled={locked || reviewStatus === "rejected"}
                  onClick={() => review("rejected")}
                >
                  {busy === "rejected" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ThumbsDown aria-hidden="true" />}
                  {reviewStatus === "rejected" ? "Afgekeurd" : "Afkeuren"}
                </Button>
                <span className="ml-auto" />
                {placeFirst ? (
                  <Button
                    disabled={locked}
                    onClick={() => {
                      setError(null)
                      setConfirm("place")
                    }}
                  >
                    <Upload aria-hidden="true" /> {placement ? "Opnieuw plaatsen" : "Plaats in Rank Math"}
                  </Button>
                ) : (
                  <Button disabled={locked || reviewStatus === "approved"} onClick={() => review("approved")}>
                    {busy === "approved" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ThumbsUp aria-hidden="true" />}
                    {reviewStatus === "approved" ? "Goedgekeurd" : "Goedkeuren"}
                  </Button>
                )}
              </>
            ) : (
              <>
                <span className="ml-auto" />
                {!result?.nothing_missing && (
                  <Button disabled={locked} onClick={() => generate(!!result)}>
                    {phase === "generating" && <Loader2 className="animate-spin" aria-hidden="true" />}
                    Schema genereren
                  </Button>
                )}
              </>
            )}
          </div>
        )}
      </SheetContent>
    </Sheet>
  )
}

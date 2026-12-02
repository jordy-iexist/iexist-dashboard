"use client"

import { useEffect, useMemo, useState } from "react"
import { CheckCircle2, Plus, Trash2 } from "lucide-react"

import { ErrorNote } from "@/components/analytics/states"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { checkboxClass, selectClass } from "@/components/klanten/analyses/form-controls"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import {
  DEFAULT_PROMPT_TEMPLATE,
  parsePromptFieldsFromTemplate,
} from "@/components/CsvUpload"
import { type CustomersResponse } from "@/lib/customer-types"

type ManualRow = {
  id: string
  fields: Record<string, string>
  generateImage: boolean
  customerWebsiteId: string
}

const textareaClass =
  "w-full min-w-0 resize-y rounded-md border border-input bg-card px-3 py-2 font-mono text-sm leading-relaxed shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-input/30"

const cellInputClass =
  "h-8 w-full min-w-[120px] rounded-md border border-transparent bg-transparent px-2 text-sm outline-none transition-[color,box-shadow] placeholder:text-muted-foreground hover:border-input focus-visible:border-ring focus-visible:bg-card focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50"

const thClass =
  "bg-muted p-2 text-left text-xs font-semibold whitespace-nowrap text-muted-foreground first:rounded-l-md last:rounded-r-md"

function makeEmptyRow(fields: string[]): ManualRow {
  return {
    id: crypto.randomUUID(),
    fields: Object.fromEntries(fields.map((f) => [f, ""])),
    generateImage: false,
    customerWebsiteId: "",
  }
}

function syncRowsToFields(rows: ManualRow[], fields: string[]): ManualRow[] {
  return rows.map((row) => ({
    ...row,
    fields: Object.fromEntries(fields.map((f) => [f, row.fields[f] ?? ""])),
  }))
}

export function ManualBlogEntry({ onSuccess }: { onSuccess?: () => void }) {
  const [template, setTemplate] = useState(DEFAULT_PROMPT_TEMPLATE)
  const [rows, setRows] = useState<ManualRow[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<{ jobs_queued: number; skipped_rows: number } | null>(null)
  const [customers, setCustomers] = useState<{ id: string; name: string }[]>([])

  useEffect(() => {
    let cancelled = false
    fetch("/api/customers", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .then((payload: CustomersResponse | null) => {
        if (!cancelled && payload?.websites) {
          setCustomers(
            payload.websites.map(({ id, name }) => ({ id, name }))
          )
        }
      })
      .catch(() => {
        // Klant-select is optioneel; zonder lijst blijft de kolom leeg.
      })
    return () => {
      cancelled = true
    }
  }, [])

  const { fields, error: templateError } = useMemo(
    () => parsePromptFieldsFromTemplate(template),
    [template]
  )

  const syncedRows = useMemo(() => {
    if (rows.length === 0) return [makeEmptyRow(fields)]
    return syncRowsToFields(rows, fields)
  }, [fields]) // eslint-disable-line react-hooks/exhaustive-deps

  const currentRows = rows.length === 0 ? syncedRows : rows

  const ensureRows = () => {
    if (rows.length === 0) setRows(syncedRows)
  }

  const updateField = (rowId: string, field: string, value: string) => {
    ensureRows()
    setRows((prev) =>
      (prev.length === 0 ? syncedRows : prev).map((r) =>
        r.id === rowId ? { ...r, fields: { ...r.fields, [field]: value } } : r
      )
    )
  }

  const updateImage = (rowId: string, checked: boolean) => {
    ensureRows()
    setRows((prev) =>
      (prev.length === 0 ? syncedRows : prev).map((r) =>
        r.id === rowId ? { ...r, generateImage: checked } : r
      )
    )
  }

  const updateCustomer = (rowId: string, customerWebsiteId: string) => {
    ensureRows()
    setRows((prev) =>
      (prev.length === 0 ? syncedRows : prev).map((r) =>
        r.id === rowId ? { ...r, customerWebsiteId } : r
      )
    )
  }

  const addRow = () => {
    setRows((prev) => {
      const base = prev.length === 0 ? syncedRows : prev
      return [...base, makeEmptyRow(fields)]
    })
  }

  const removeRow = (rowId: string) => {
    setRows((prev) => {
      const base = prev.length === 0 ? syncedRows : prev
      const next = base.filter((r) => r.id !== rowId)
      return next.length === 0 ? [makeEmptyRow(fields)] : next
    })
  }

  const canSubmit =
    !submitting &&
    !templateError &&
    fields.length > 0 &&
    currentRows.some((r) => fields.every((f) => r.fields[f]?.trim()))

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!canSubmit) return

    setSubmitting(true)
    setError(null)
    setSuccess(null)

    const apiRows = currentRows.map((r) => ({
      ...r.fields,
      __generate_image: r.generateImage,
      ...(r.customerWebsiteId
        ? { __customer_website_id: r.customerWebsiteId }
        : {}),
    }))

    try {
      const res = await fetch("/api/csv/manual", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ template, rows: apiRows }),
      })

      const data = await res.json().catch(() => null)

      if (!res.ok) {
        const msg =
          data && typeof (data as { error?: string }).error === "string"
            ? (data as { error: string }).error
            : "Verwerken mislukt. Probeer het opnieuw."
        setError(msg)
        return
      }

      const payload = data as { jobs_queued: number; skipped_rows: number }
      setSuccess({ jobs_queued: payload.jobs_queued, skipped_rows: payload.skipped_rows ?? 0 })
      setRows([makeEmptyRow(fields)])
      onSuccess?.()
    } catch {
      setError("Er is een fout opgetreden. Probeer het opnieuw.")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <ResultCard
        id="manual-template-card"
        title={<label htmlFor="manual-template">Prompt template</label>}
        description={
          <>
            Gebruik {"{"}
            <span className="font-mono">placeholders</span>
            {"}"} voor de velden die je per rij wil invullen.
          </>
        }
      >
        <div className="space-y-2">
          <textarea
            id="manual-template"
            value={template}
            onChange={(e) => {
              setTemplate(e.target.value)
              setRows([])
            }}
            rows={4}
            className={textareaClass}
            disabled={submitting}
          />
          {templateError ? (
            <p className="text-xs text-red-700 dark:text-red-300">{templateError}</p>
          ) : fields.length > 0 ? (
            <p className="text-xs break-words text-muted-foreground">Velden: {fields.join(", ")}</p>
          ) : null}
        </div>
      </ResultCard>

      {!templateError && fields.length > 0 && (
        <ResultCard id="manual-rows" title="Rijen" description="Elke volledig ingevulde rij wordt een blog.">
          <div className="-mx-2 overflow-x-auto px-2">
            <table className="w-full text-[13px]">
              <thead>
                <tr>
                  <th className={`${thClass} w-10`}>#</th>
                  {fields.map((field) => (
                    <th key={field} className={`${thClass} min-w-[140px]`}>
                      {field}
                    </th>
                  ))}
                  <th className={thClass}>Klant (optioneel)</th>
                  <th className={`${thClass} text-center`}>Afbeelding</th>
                  <th className={`${thClass} w-10`}>
                    <span className="sr-only">Acties</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {currentRows.map((row, rowIndex) => (
                  <tr key={row.id} className="border-b">
                    <td className="px-2 py-2 align-middle text-xs text-muted-foreground tabular-nums">{rowIndex + 1}</td>
                    {fields.map((field) => (
                      <td key={field} className="px-1 py-2 align-middle">
                        <input
                          type="text"
                          value={row.fields[field] ?? ""}
                          onChange={(e) => updateField(row.id, field, e.target.value)}
                          className={cellInputClass}
                          disabled={submitting}
                          placeholder={field}
                          aria-label={`${field} (rij ${rowIndex + 1})`}
                        />
                      </td>
                    ))}
                    <td className="px-2 py-2 align-middle">
                      <select
                        value={row.customerWebsiteId}
                        onChange={(e) => updateCustomer(row.id, e.target.value)}
                        className={`${selectClass} h-8 min-w-[140px]`}
                        disabled={submitting}
                        aria-label="Klant"
                      >
                        <option value="">Geen klant</option>
                        {customers.map((customer) => (
                          <option key={customer.id} value={customer.id}>
                            {customer.name}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="px-2 py-2 align-middle">
                      <input
                        type="checkbox"
                        checked={row.generateImage}
                        onChange={(e) => updateImage(row.id, e.target.checked)}
                        className={`${checkboxClass} mx-auto`}
                        disabled={submitting}
                        aria-label="Afbeelding genereren"
                      />
                    </td>
                    <td className="px-1 py-2 align-middle">
                      {currentRows.length > 1 && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          onClick={() => removeRow(row.id)}
                          className="text-muted-foreground hover:text-red-600 dark:hover:text-red-400"
                          aria-label="Rij verwijderen"
                        >
                          <Trash2 aria-hidden="true" />
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div>
            <Button type="button" variant="outline" size="sm" onClick={addRow} disabled={submitting}>
              <Plus aria-hidden="true" />
              Rij toevoegen
            </Button>
          </div>
        </ResultCard>
      )}

      {error && <ErrorNote>{error}</ErrorNote>}

      {success && (
        <Notice
          tone="neutral"
          icon={<CheckCircle2 className="size-4 shrink-0 text-green-600 dark:text-green-400" aria-hidden="true" />}
        >
          Gelukt! {success.jobs_queued} blog{success.jobs_queued === 1 ? "" : "s"} worden verwerkt.
          {success.skipped_rows > 0 && ` ${success.skipped_rows} onvolledige rijen overgeslagen.`}
        </Notice>
      )}

      <Button type="submit" disabled={!canSubmit} className="font-semibold">
        {submitting ? "Verwerken..." : "Genereren"}
      </Button>
    </form>
  )
}

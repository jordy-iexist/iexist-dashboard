// Soort klant (los van "Branche / categorie"): bepaalt onder welk kopje de klant in de
// klantkiezer en de klantenlijst staat. Eén plek voor waarden, labels en kleuren.

export const CUSTOMER_KINDS = ["klant", "affiliate", "lead"] as const

export type CustomerKind = (typeof CUSTOMER_KINDS)[number]

/** Label in tabs, badges en het profiel. */
export const CUSTOMER_KIND_LABELS: Record<CustomerKind, string> = {
  klant: "Klant",
  affiliate: "Affiliate/Intern",
  lead: "Lead",
}

/** Kopje boven de groep in de klantkiezer (tab Alle). */
export const CUSTOMER_KIND_HEADINGS: Record<CustomerKind, string> = {
  klant: "Klant",
  affiliate: "Affiliate / Intern",
  lead: "Lead",
}

/** Lege tab in de klantkiezer. */
export const CUSTOMER_KIND_EMPTY: Record<CustomerKind, { title: string; hint: string }> = {
  klant: { title: "Nog geen klanten", hint: "Leg een klant vast via Nieuwe klant." },
  affiliate: {
    title: "Nog geen affiliates of interne sites",
    hint: "Leg er een vast via Nieuwe klant.",
  },
  lead: { title: "Nog geen leads", hint: "Leg een lead vast via Nieuwe klant." },
}

/** Kleur van het stipje voor elke soort. */
export const CUSTOMER_KIND_DOT_CLASSES: Record<CustomerKind, string> = {
  klant: "bg-green-600",
  affiliate: "bg-indigo-500",
  lead: "bg-amber-600",
}

export function isCustomerKind(value: unknown): value is CustomerKind {
  return typeof value === "string" && (CUSTOMER_KINDS as readonly string[]).includes(value)
}

/** Onbekend of ontbrekend (oudere backend) = klant. */
export function normalizeKind(value: unknown): CustomerKind {
  return isCustomerKind(value) ? value : "klant"
}

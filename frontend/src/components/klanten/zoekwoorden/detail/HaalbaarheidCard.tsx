import { ResultCard, formatInt, shortUrl } from "@/components/klanten/analyses/result-parts"
import { InfoRow } from "@/components/klanten/zoekwoorden/detail/IntentCard"
import { Pill } from "@/components/livegang/shared"
import type { KeywordDetailData } from "@/lib/keyword-detail"

const dash = <span className="text-muted-foreground/60">—</span>

/** Pad van een URL ("/webshops"); de homepage is "/". */
function pathOf(url: string) {
  try {
    const parsed = new URL(url)
    return `${parsed.pathname}${parsed.search}` || "/"
  } catch {
    return shortUrl(url)
  }
}

/** "34 tegenover mediaan 44 – haalbaar met 10 à 15 relevante links" */
function drText(data: KeywordDetailData) {
  const { customer_dr, median_dr, dr_verdict } = data.feasibility
  if (customer_dr == null && median_dr == null) return dr_verdict ?? null
  const base =
    median_dr == null
      ? formatInt(customer_dr)
      : `${formatInt(customer_dr)} tegenover mediaan ${formatInt(median_dr)}`
  return dr_verdict ? `${base} – ${dr_verdict}` : base
}

/** Kaart "Haalbaarheid voor {klant}": DR, bestaande pagina, interne links en (binnenkort) de verwachte positie. */
export function HaalbaarheidCard({ data, customerName }: { data: KeywordDetailData; customerName: string }) {
  const { existing_page, internal_links } = data.feasibility
  const dr = drText(data)

  return (
    <ResultCard id="haalbaarheid" title={`Haalbaarheid voor ${customerName}`}>
      <dl className="space-y-3 text-[13px]">
        <InfoRow label="Domain Rating">{dr ?? dash}</InfoRow>
        <InfoRow label="Bestaande pagina">
          {existing_page ? (
            <>
              <a
                href={existing_page.url}
                target="_blank"
                rel="noopener noreferrer"
                title={existing_page.url}
                className="underline-offset-2 hover:underline"
              >
                {pathOf(existing_page.url)}
              </a>{" "}
              {existing_page.position == null
                ? "rankt niet op dit zoekwoord"
                : `staat op positie ${formatInt(existing_page.position)}`}
            </>
          ) : (
            "Geen pagina die op dit zoekwoord rankt – nieuwe pagina nodig"
          )}
        </InfoRow>
        <InfoRow label="Interne links">
          {internal_links.length > 0 ? (
            <>
              Mogelijk vanaf {formatInt(internal_links.length)} {internal_links.length === 1 ? "pagina" : "pagina's"}
              <ul className="mt-1 space-y-0.5 text-xs font-normal text-muted-foreground">
                {internal_links.map((link) => (
                  <li key={link.url} className="min-w-0 truncate">
                    <a
                      href={link.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={link.title ? `${link.title}\n${link.url}` : link.url}
                      className="underline-offset-2 hover:text-foreground hover:underline"
                    >
                      {link.title || pathOf(link.url)}
                    </a>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            dash
          )}
        </InfoRow>
        <InfoRow label="Verwachte positie">
          <span title="Binnenkort: hiervoor zijn eerdere resultaten nodig.">
            <Pill>Binnenkort</Pill>
          </span>
        </InfoRow>
      </dl>
    </ResultCard>
  )
}

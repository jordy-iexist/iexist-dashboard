import { ArrowRight } from "lucide-react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import type { MergedExample } from "@/lib/keyword-opportunities"

/** Zoveel varianten noemen we in het voorbeeld; de rest wordt "en n andere". */
const MAX_NAMED_VARIANTS = 3

const NUMBER_WORDS = ["nul", "één", "twee", "drie", "vier", "vijf", "zes", "zeven", "acht", "negen", "tien"]

function numberWord(value: number) {
  return NUMBER_WORDS[value] ?? String(value)
}

/** `"a", "b" en "c"`, met "en n andere" als het er meer zijn. */
function quotedList(keywords: string[]) {
  const named = keywords.slice(0, MAX_NAMED_VARIANTS + 1).map((keyword) => `“${keyword}”`)
  const rest = keywords.length - named.length
  if (rest > 0) return `${named.join(", ")} en ${rest} andere`
  if (named.length <= 1) return named.join("")
  return `${named.slice(0, -1).join(", ")} en ${named[named.length - 1]}`
}

function ExampleBlock({ example }: { example: MergedExample }) {
  const keywords = [example.keyword, ...example.variants]
  const reason =
    example.method === "ai"
      ? "horen volgens Claude op één pagina"
      : "hebben hetzelfde parent topic in Ahrefs"
  return (
    <div className="rounded-lg bg-blue-50 px-4 py-3 text-[13px] dark:bg-blue-950/30">
      <p className="text-xs font-semibold text-blue-800 dark:text-blue-300">
        {example.method === "ai" ? "Samengevoegd (AI)" : "Samengevoegd (parent topic)"}
      </p>
      <p className="mt-1.5">
        {quotedList(keywords)} {reason}. Eén pagina, geen {numberWord(keywords.length)} – voorkomt kannibalisatie.
      </p>
    </div>
  )
}

/** Kaart "Voorkomen dat je dubbel bouwt": een echt voorbeeld van samenvoegen en de twee regels. */
export function DubbelBouwenCard({ example }: { example: MergedExample | null }) {
  return (
    <ResultCard id="dubbel-bouwen" title="Voorkomen dat je dubbel bouwt">
      {example && example.variants.length > 0 ? (
        <ExampleBlock example={example} />
      ) : (
        <p className="rounded-lg border border-dashed px-4 py-3 text-[13px] text-muted-foreground">
          In deze lijst hoefden geen zoekwoorden te worden samengevoegd.
        </p>
      )}
      <ul className="space-y-2 text-[13px]">
        <li className="flex gap-2">
          <ArrowRight className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
          Elke kans checkt eerst of er al een pagina op het onderwerp rankt
        </li>
        <li className="flex gap-2">
          <ArrowRight className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
          Bij twijfel beoordeelt Claude of zoekwoorden op één pagina horen
        </li>
      </ul>
    </ResultCard>
  )
}

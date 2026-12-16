// Aanvulling op een beantwoord voorstel: samenvatting "Eerder afgesproken" bovenaan de klantpagina.
// Per eerder punt (of onderdeel zonder punten) de naam, de uitkomst (Akkoord, Niet akkoord of
// Doorgevoerd) en de opmerking van de klant; zonder knoppen. Inklapbaar met <details>, zodat het
// zonder hooks werkt (openbare pagina, voorbeeld in het dashboard en de bevestiging).

import { Check, ChevronDown } from "lucide-react"

import { earlierGroups, type EarlierEntry, type PublicProposalItem } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { ChoicePill } from "./ProposalItemCard"
import { DONE_LABEL, type ClientTexts } from "./texts"
import { focusRing, kop } from "./theme"

/** "Doorgevoerd": navy tekst met een gele stip met vinkje. */
function DonePill() {
  return (
    <span className="inline-flex items-center gap-1.5 text-[13px] leading-[18px] font-bold whitespace-nowrap text-[#161D35]">
      <span
        aria-hidden="true"
        className="flex size-3.5 shrink-0 items-center justify-center rounded-full bg-[#FAB806] [print-color-adjust:exact]"
      >
        <Check className="size-2.5" strokeWidth={3.5} />
      </span>
      {DONE_LABEL}
    </span>
  )
}

function EntryPill({ entry }: { entry: EarlierEntry }) {
  return entry.done ? <DonePill /> : <ChoicePill choice={entry.choice} />
}

/** "3 akkoord · 1 niet akkoord · 2 doorgevoerd" */
function countsLine(entries: EarlierEntry[]): string {
  let done = 0
  let akkoord = 0
  let niet = 0
  let vraag = 0
  for (const entry of entries) {
    if (entry.done) done += 1
    else if (entry.choice === "akkoord") akkoord += 1
    else if (entry.choice === "niet_akkoord") niet += 1
    else if (entry.choice === "vraag") vraag += 1
  }
  return [
    done > 0 ? `${done} doorgevoerd` : "",
    akkoord > 0 ? `${akkoord} akkoord` : "",
    niet > 0 ? `${niet} niet akkoord` : "",
    vraag > 0 ? `${vraag} vraag` : "",
  ]
    .filter(Boolean)
    .join(" · ")
}

export function EarlierAgreed({
  items,
  texts,
  defaultOpen = false,
  className,
}: {
  items: readonly PublicProposalItem[]
  texts: ClientTexts
  defaultOpen?: boolean
  className?: string
}) {
  const groups = earlierGroups(items)
  if (groups.length === 0) return null
  const entries = groups.flatMap((group) => group.entries)
  const line = countsLine(entries)

  return (
    <details
      open={defaultOpen}
      className={cn(
        "group rounded-xl border border-(--klant-lijn) bg-white print:break-inside-avoid",
        className
      )}
    >
      <summary
        className={cn(
          "flex cursor-pointer list-none items-start justify-between gap-4 rounded-xl p-5 @xl:px-6 [&::-webkit-details-marker]:hidden",
          focusRing
        )}
      >
        <span className="min-w-0">
          <span className={cn(kop, "block text-lg leading-[26px] text-(--klant-navy)")}>{texts.earlierTitle}</span>
          {line && <span className="mt-1 block text-[13px] leading-[18px] text-(--klant-zacht)">{line}</span>}
        </span>
        <ChevronDown
          aria-hidden="true"
          className="mt-1 size-5 shrink-0 text-(--klant-navy) transition-transform group-open:rotate-180 print:hidden"
        />
      </summary>

      <div className="border-t border-(--klant-lijn) px-5 pt-4 pb-5 @xl:px-6">
        <p className="text-[13px] leading-[18px] text-(--klant-stil)">{texts.earlierIntro}</p>
        <ul className="mt-4 space-y-4">
          {groups.map((group) => {
            const single = group.entries.length === 1 && group.entries[0].id === group.itemId
            return (
              <li key={group.itemId}>
                {single ? (
                  <EntryRow entry={group.entries[0]} texts={texts} bold />
                ) : (
                  <>
                    <p className="text-[15px] leading-[22px] font-bold break-words text-(--klant-navy)">{group.title}</p>
                    <ul className="mt-2 space-y-2 border-l-2 border-(--klant-lijn) pl-4">
                      {group.entries.map((entry) => (
                        <li key={entry.id}>
                          <EntryRow entry={entry} texts={texts} />
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </li>
            )
          })}
        </ul>
      </div>
    </details>
  )
}

function EntryRow({ entry, texts, bold = false }: { entry: EarlierEntry; texts: ClientTexts; bold?: boolean }) {
  const comment = entry.comment?.trim()
  return (
    <div>
      <div className="flex flex-col gap-1 @md:flex-row @md:items-baseline @md:justify-between @md:gap-4">
        <p
          className={cn(
            "min-w-0 text-[15px] leading-[22px] break-words text-(--klant-navy)",
            bold && "font-bold"
          )}
        >
          {entry.label}
        </p>
        <EntryPill entry={entry} />
      </div>
      {comment && (
        <p className="mt-1 text-sm leading-[21px] break-words whitespace-pre-line text-(--klant-zacht)">
          {texts.yourComment} &ldquo;{comment}&rdquo;
        </p>
      )}
    </div>
  )
}

/** Kop boven de nieuwe onderdelen en punten van een aanvulling. */
export function NewForApprovalHeading({ texts, className }: { texts: ClientTexts; className?: string }) {
  return (
    <div className={className}>
      <h2 className={cn(kop, "text-[22px] leading-7 text-(--klant-navy) @xl:text-2xl @xl:leading-[30px]")}>
        {texts.newForApproval}
      </h2>
      <p className="mt-1 text-[15px] leading-[22px] text-(--klant-zacht)">{texts.newForApprovalIntro}</p>
    </div>
  )
}

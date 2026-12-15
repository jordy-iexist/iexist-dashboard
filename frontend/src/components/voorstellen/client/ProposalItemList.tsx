// De onderdelen gegroepeerd per categorie (in volgorde van eerste voorkomen), met een tussenkop
// en het aantal onderdelen. Zonder hooks: de toestand per onderdeel komt van buiten.

import { groupByCategory, type ProposalChoice, type PublicProposalItem } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { ProposalItemCard, type ItemCardMode } from "./ProposalItemCard"
import { onderdelenText, type ClientTexts } from "./texts"
import { kop } from "./theme"

type Props = {
  items: PublicProposalItem[]
  texts: ClientTexts
  mode: ItemCardMode
  /** Toestand per onderdeel-id; ontbreekt hij, dan geldt de waarde uit het onderdeel zelf. */
  choices?: Record<string, ProposalChoice | null>
  comments?: Record<string, string>
  errors?: Record<string, string | null>
  missingComments?: ReadonlySet<string>
  onChoose?: (itemId: string, choice: ProposalChoice) => void
  onCommentChange?: (itemId: string, value: string) => void
  onCommentBlur?: (itemId: string) => void
}

export function ProposalItemList({
  items,
  texts,
  mode,
  choices,
  comments,
  errors,
  missingComments,
  onChoose,
  onCommentChange,
  onCommentBlur,
}: Props) {
  const groups = groupByCategory(items)
  const numbers = new Map(groups.flatMap((group) => group.items).map((item, index) => [item.id, index + 1]))

  return (
    <div className="space-y-12">
      {groups.map((group, groupIndex) => {
        const headingId = `categorie-${groupIndex}`
        return (
          <section key={group.label} aria-labelledby={headingId}>
            <h2
              id={headingId}
              className={cn(
                kop,
                "flex flex-col gap-0.5 text-[22px] leading-7 text-(--klant-navy) print:break-after-avoid @xl:flex-row @xl:items-baseline @xl:gap-3 @xl:text-2xl @xl:leading-[30px]"
              )}
            >
              {group.label}
              <span className="font-[family-name:var(--font-klant-tekst)] text-[15px] leading-[22px] font-normal text-(--klant-stil)">
                {onderdelenText(group.items.length)}
              </span>
            </h2>
            <div className="mt-4 space-y-4">
              {group.items.map((item) => (
                <ProposalItemCard
                  key={item.id}
                  item={item}
                  number={numbers.get(item.id) ?? item.position}
                  total={items.length}
                  choice={choices && item.id in choices ? choices[item.id] : item.choice}
                  comment={comments && item.id in comments ? comments[item.id] : (item.comment ?? "")}
                  texts={texts}
                  mode={mode}
                  error={errors?.[item.id] ?? null}
                  commentMissing={missingComments?.has(item.id) ?? false}
                  onChoose={onChoose ? (choice) => onChoose(item.id, choice) : undefined}
                  onCommentChange={onCommentChange ? (value) => onCommentChange(item.id, value) : undefined}
                  onCommentBlur={onCommentBlur ? () => onCommentBlur(item.id) : undefined}
                />
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}

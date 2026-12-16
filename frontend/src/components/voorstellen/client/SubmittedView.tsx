// Na het versturen (Figma 114:1752 desktop, 115:1995 mobiel): navy kop met vinkje, een kaart met
// de tellingen die over de kop valt (per keuze: een onderdeel, of een punt van een pagina), en
// daaronder de onderdelen alleen-lezen, bij een pagina met de uitkomst per punt. Zonder hooks; de
// afdrukknop komt van buiten (alleen op de openbare pagina). Rendert de hele pagina-inhoud,
// inclusief de kop; de wrapper (achtergrond, lettertypen, kleuren) komt van de aanroeper.

import { Check } from "lucide-react"

import {
  choiceUnits,
  countChoices,
  currentRoundItems,
  isExtension,
  formatLongDate,
  formatTime,
  type ProposalChoice,
  type PublicProposal,
} from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { EarlierAgreed } from "./EarlierAgreed"
import { BrandBand, ProposalTopBar } from "./ProposalHeader"
import { ProposalItemList } from "./ProposalItemList"
import { ChoicePill } from "./ProposalItemCard"
import { CONTACT, clientTexts } from "./texts"
import { focusRing, kop } from "./theme"

function submittedLine(proposal: PublicProposal): string {
  const date = formatLongDate(proposal.submitted_at)
  const time = formatTime(proposal.submitted_at)
  const name = proposal.submitted_name?.trim()
  if (!date) return name ? `Verstuurd door ${name}.` : ""
  return `Verstuurd op ${date}${time ? ` om ${time}` : ""}${name ? ` door ${name}` : ""}.`
}

export function SubmittedView({ proposal, actions }: { proposal: PublicProposal; actions?: React.ReactNode }) {
  const texts = clientTexts(proposal.form_of_address)
  // Bij een aanvulling tellen en tonen we alleen de huidige ronde; het eerdere staat eronder.
  const items = currentRoundItems(proposal.items)
  const counts = countChoices(choiceUnits(items).map((unit) => unit.choice))
  const line = submittedLine(proposal)
  const rows = (["akkoord", "vraag", "niet_akkoord"] as ProposalChoice[]).filter((choice) => counts[choice] > 0)
  const link = cn("rounded-sm font-bold text-(--klant-navy) underline-offset-2 hover:underline", focusRing)

  return (
    <div>
      <section aria-labelledby="voorstel-bevestiging">
        <BrandBand innerClassName="pb-[104px] @2xl:pb-[144px] print:pb-6">
          <ProposalTopBar />
          <div className="mt-10 text-center @2xl:mt-14">
            <div className="mx-auto flex size-14 items-center justify-center rounded-full bg-(--klant-geel) @2xl:size-[72px] print:border print:border-(--klant-navy)">
              <Check aria-hidden="true" className="size-7 text-(--klant-navy) @2xl:size-8" strokeWidth={2.5} />
            </div>
            <h1
              id="voorstel-bevestiging"
              className={cn(
                kop,
                "mx-auto mt-5 max-w-[760px] text-[26px] leading-[33px] text-white @2xl:mt-4 @2xl:text-[40px] @2xl:leading-[48px] print:text-(--klant-navy)"
              )}
            >
              {texts.thanks}
            </h1>
            <p className="mt-3 text-base text-white/72 @2xl:mt-4 @2xl:text-lg print:text-(--klant-zacht)">
              Akkoord op aanpassingen voor {proposal.customer_name}
            </p>
            {line && <p className="mt-3 text-sm text-white/72 @2xl:mt-4 @2xl:text-[15px] print:text-(--klant-zacht)">{line}</p>}
          </div>
        </BrandBand>

        <div className="px-5 @2xl:px-6">
          <div className="relative mx-auto -mt-[72px] w-full max-w-[720px] rounded-[15px] bg-white px-5 py-3 shadow-[0_12px_32px_rgba(22,29,53,0.08)] @2xl:px-8 print:mt-0 print:border print:border-(--klant-lijn) print:shadow-none">
            {rows.length > 0 && (
              <ul className="divide-y divide-(--klant-lijn)">
                {rows.map((choice) => (
                  <li key={choice} className="flex flex-col gap-1 py-4 @xl:flex-row @xl:items-baseline @xl:gap-5">
                    <span className="flex shrink-0 items-center gap-2 @xl:w-[170px]">
                      <ChoicePill choice={choice} />
                      <span className="text-[13px] font-bold text-(--klant-navy) tabular-nums">· {counts[choice]}</span>
                    </span>
                    <span className="text-[15px] leading-[22px] text-(--klant-zacht)">{texts.afterChoice[choice]}</span>
                  </li>
                ))}
              </ul>
            )}
            <div
              className={cn(
                "flex flex-col gap-4 py-4 @xl:flex-row @xl:items-center @xl:justify-between",
                rows.length > 0 && "border-t border-(--klant-lijn)"
              )}
            >
              <p className="text-sm leading-5 text-(--klant-zacht)">
                Vragen? Bel{" "}
                <a href={CONTACT.phoneHref} className={link}>
                  {CONTACT.phoneLabel}
                </a>{" "}
                of mail{" "}
                <a href={CONTACT.emailHref} className={link}>
                  {CONTACT.emailLabel}
                </a>
              </p>
              {actions && <div className="flex shrink-0 print:hidden [&>*]:w-full @xl:[&>*]:w-auto">{actions}</div>}
            </div>
          </div>
        </div>
      </section>

      <div className="mx-auto w-full max-w-[908px] px-5 pt-12 pb-16 @2xl:px-6 @2xl:pt-14 @2xl:pb-20">
        <h2 className={cn(kop, "text-2xl leading-[30px] text-(--klant-navy)")}>{texts.choicesPerItem}</h2>
        <div className="mt-8">
          <ProposalItemList items={items} texts={texts} mode="readonly" />
        </div>
        {isExtension(proposal) && <EarlierAgreed items={proposal.items} texts={texts} className="mt-12" />}
      </div>
    </div>
  )
}

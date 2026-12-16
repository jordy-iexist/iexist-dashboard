// Alleen-lezen voorbeeld van de klantpagina voor het interne scherm: dezelfde weergave als de
// klant ziet (iExist-stijl), met uitgeschakelde keuzeknoppen, zonder naamveld en zonder vaste
// balk. De indeling volgt de breedte van de container (niet van het venster), zodat hij in het
// dashboard past. Lettertypen en kleuren staan op de wrapper; het dashboard blijft Inter.

import { choiceUnits, countChoices, currentRoundItems, isExtension, type PublicProposal } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { EarlierAgreed, NewForApprovalHeading } from "./EarlierAgreed"
import { BrandBand, ProposalHeader, ProposalTopBar, StepsCard } from "./ProposalHeader"
import { ProposalItemList } from "./ProposalItemList"
import { ContactCard, NextSteps, ProposalSummary } from "./ProposalSummary"
import { SubmittedView } from "./SubmittedView"
import { clientTexts } from "./texts"
import { klantThemeClass, klantThemeStyle } from "./theme"

export function ProposalPreview({ proposal }: { proposal: PublicProposal }) {
  const texts = clientTexts(proposal.form_of_address)
  // Bij een aanvulling alleen de huidige ronde (zoals op de klantpagina).
  const items = currentRoundItems(proposal.items)
  const counts = countChoices(choiceUnits(items).map((unit) => unit.choice))

  return (
    <div
      className={cn("@container overflow-clip rounded-xl border border-slate-200 bg-(--klant-bg)", klantThemeClass)}
      style={klantThemeStyle}
    >
      {proposal.state === "submitted" ? (
        <SubmittedView proposal={proposal} />
      ) : (
        <>
          <BrandBand innerClassName="pb-20 @2xl:pb-28">
            <ProposalTopBar />
            <ProposalHeader proposal={proposal} />
          </BrandBand>
          <div className="mx-auto w-full max-w-[1248px] px-5 pb-8 @2xl:px-6 @2xl:pb-10">
            <StepsCard texts={texts} className="-mt-10 @2xl:-mt-14" />
            <div className="mt-10 grid gap-10 @4xl:grid-cols-[minmax(0,1fr)_280px] @5xl:grid-cols-[minmax(0,1fr)_300px]">
              <div className="min-w-0">
                {isExtension(proposal) && (
                  <>
                    <EarlierAgreed items={proposal.items} texts={texts} className="mb-10" />
                    <NewForApprovalHeading texts={texts} className="mb-8" />
                  </>
                )}
                <ProposalItemList items={items} texts={texts} mode="disabled" />
              </div>
              <aside className="space-y-4 @4xl:sticky @4xl:top-4 @4xl:self-start">
                <ProposalSummary counts={counts} texts={texts} idPrefix="voorbeeld" />
                <NextSteps texts={texts} idPrefix="voorbeeld" />
                <ContactCard texts={texts} preparedBy={proposal.prepared_by} idPrefix="voorbeeld" />
              </aside>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

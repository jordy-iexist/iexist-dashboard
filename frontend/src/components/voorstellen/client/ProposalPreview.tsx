// Alleen-lezen voorbeeld van de klantpagina voor het interne scherm: dezelfde weergave als de
// klant ziet, met uitgeschakelde keuzeknoppen, zonder naamveld en zonder vaste balk. De indeling
// volgt de breedte van de container (niet van het venster), zodat hij in het dashboard past.

import { countChoices, type PublicProposal } from "@/lib/proposal-share"

import { ProposalHeader, ProposalTopBar } from "./ProposalHeader"
import { ProposalItemList } from "./ProposalItemList"
import { NextSteps, ProposalSummary } from "./ProposalSummary"
import { SubmittedView } from "./SubmittedView"
import { clientTexts } from "./texts"

export function ProposalPreview({ proposal }: { proposal: PublicProposal }) {
  const texts = clientTexts(proposal.form_of_address)
  const counts = countChoices(proposal.items.map((item) => item.choice))

  return (
    <div className="@container overflow-clip rounded-xl border border-slate-200 bg-slate-50 text-slate-900">
      <ProposalTopBar />
      <div className="px-4 py-6 @2xl:px-6 @2xl:py-8">
        {proposal.state === "submitted" ? (
          <SubmittedView proposal={proposal} />
        ) : (
          <div className="grid gap-8 @4xl:grid-cols-[minmax(0,1fr)_280px]">
            <div className="min-w-0">
              <ProposalHeader proposal={proposal} />
              <div className="mt-8">
                <ProposalItemList items={proposal.items} texts={texts} mode="disabled" />
              </div>
            </div>
            <aside className="space-y-4 @4xl:sticky @4xl:top-4 @4xl:self-start">
              <ProposalSummary counts={counts} texts={texts} idPrefix="voorbeeld" />
              <NextSteps texts={texts} idPrefix="voorbeeld" />
            </aside>
          </div>
        )}
      </div>
    </div>
  )
}

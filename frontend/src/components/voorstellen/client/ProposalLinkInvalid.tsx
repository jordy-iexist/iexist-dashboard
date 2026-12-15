// "Deze link werkt niet (meer)" (Figma 115:1995, overige schermen): voor een onbekend of
// ingetrokken token. Zonder hooks; gebruikt door app/share/voorstel/[token]/not-found.tsx.

import { cn } from "@/lib/utils"

import { BrandBand, ProposalTopBar } from "./ProposalHeader"
import { ContactLines } from "./ProposalSummary"
import { kop, klantThemeClass, klantThemeStyle } from "./theme"

export function ProposalLinkInvalid() {
  return (
    <div className={cn("@container min-h-screen bg-(--klant-bg)", klantThemeClass)} style={klantThemeStyle}>
      <BrandBand innerClassName="pb-24 @2xl:pb-28">
        <ProposalTopBar />
      </BrandBand>
      <main className="px-5 pb-16 @2xl:px-6">
        <section
          aria-labelledby="link-werkt-niet"
          className="relative mx-auto -mt-16 w-full max-w-[560px] rounded-[15px] bg-white p-6 shadow-[0_12px_32px_rgba(22,29,53,0.08)] @2xl:-mt-20 @2xl:p-10"
        >
          <h1
            id="link-werkt-niet"
            className={cn(kop, "text-[22px] leading-7 text-(--klant-navy) @2xl:text-[26px] @2xl:leading-[33px]")}
          >
            Deze link werkt niet (meer)
          </h1>
          <p className="mt-3 text-[15px] leading-6 text-(--klant-zacht)">
            Het voorstel is ingetrokken, of de link is niet helemaal goed overgenomen. Neem contact met ons op, dan
            sturen we je een nieuwe link.
          </p>
          <ContactLines className="mt-6 @md:flex-row @md:gap-8" />
        </section>
      </main>
    </div>
  )
}

// Merk-kop van de klantpagina (Figma 112:711 desktop, 113:1062 mobiel): navy band met logo,
// eyebrow, titel, intro en meta, plus de stappenkaart die half over de kop valt. Zonder hooks.
// De indeling volgt container queries (`@…`), zodat hij ook in het voorbeeld in het dashboard past;
// de dichtstbijzijnde @container is de wrapper van de pagina of van het voorbeeld.

import { formatLongDate, type PublicProposal } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { IExistLogo } from "./IExistLogo"
import type { ClientTexts } from "./texts"
import { kop } from "./theme"

/** Navy band over de volle breedte, inhoud max 1200px. In print wit met donkere tekst. */
export function BrandBand({
  children,
  className,
  innerClassName,
}: {
  children: React.ReactNode
  className?: string
  innerClassName?: string
}) {
  return (
    <div className={cn("bg-(--klant-navy) text-white print:bg-white print:text-(--klant-navy)", className)}>
      <div className={cn("mx-auto w-full max-w-[1248px] px-5 pt-6 @2xl:px-6 @2xl:pt-7", innerClassName)}>
        {children}
      </div>
    </div>
  )
}

/** Bovenbalk: logo links, "Akkoord op aanpassingen" rechts (vanaf tablet). */
export function ProposalTopBar({ className }: { className?: string }) {
  return (
    <div className={cn("flex items-center justify-between gap-4", className)}>
      <IExistLogo className="w-[100px] @2xl:w-[120px]" />
      <span className="hidden text-[15px] text-white/55 @2xl:inline print:text-(--klant-zacht)">
        Akkoord op aanpassingen
      </span>
    </div>
  )
}

/** Eyebrow, titel, intro en meta (binnen de navy band). */
export function ProposalHeader({ proposal }: { proposal: PublicProposal }) {
  const created = formatLongDate(proposal.created_on)
  const replyBy = formatLongDate(proposal.reply_by)
  const preparedBy = proposal.prepared_by?.trim() ?? ""

  return (
    <header className="mt-12 max-w-[800px] @2xl:mt-[72px]">
      <p
        className={cn(
          kop,
          "text-[13px] leading-[18px] tracking-[1.5px] text-(--klant-geel) uppercase print:text-(--klant-zacht)"
        )}
      >
        Voorstel<span className="hidden @2xl:inline"> voor {proposal.customer_name}</span>
        {created ? ` · ${created}` : ""}
      </p>
      <h1
        className={cn(
          kop,
          "mt-3 text-[28px] leading-[35px] text-white @2xl:mt-[18px] @2xl:text-[44px] @2xl:leading-[52px] print:text-(--klant-navy)"
        )}
      >
        Akkoord op aanpassingen voor {proposal.customer_name}
      </h1>
      {proposal.intro.trim() && (
        <p className="mt-4 text-base leading-[25px] whitespace-pre-line text-white/72 @2xl:text-lg @2xl:leading-[29px] print:text-(--klant-zacht)">
          {proposal.intro}
        </p>
      )}
      {(preparedBy || replyBy) && (
        <dl className="mt-5 flex flex-col gap-2 border-t border-white/12 pt-5 text-[15px] @2xl:flex-row @2xl:gap-10 print:border-(--klant-lijn)">
          {preparedBy && (
            <div className="flex flex-wrap gap-x-2 @2xl:flex-col @2xl:gap-0.5">
              <dt className="text-white/72 @2xl:text-sm print:text-(--klant-zacht)">Opgesteld door</dt>
              <dd className="font-bold text-white print:text-(--klant-navy)">{preparedBy}</dd>
            </div>
          )}
          {replyBy && (
            <div className="flex flex-wrap gap-x-2 @2xl:flex-col @2xl:gap-0.5">
              <dt className="text-white/72 @2xl:text-sm print:text-(--klant-zacht)">Graag reageren vóór</dt>
              <dd className="font-bold text-white print:text-(--klant-navy)">{replyBy}</dd>
            </div>
          )}
        </dl>
      )}
    </header>
  )
}

/** Uitleg in drie stappen; valt met een negatieve marge half over de kop (Figma 112:739). */
export function StepsCard({ texts, className }: { texts: ClientTexts; className?: string }) {
  return (
    <ol
      aria-label="Zo werkt het"
      className={cn(
        "relative grid gap-5 rounded-[15px] bg-white p-5 shadow-[0_12px_32px_rgba(22,29,53,0.08)] @3xl:grid-cols-3 @3xl:gap-10 @3xl:px-8 @3xl:py-7 print:hidden",
        className
      )}
    >
      {texts.steps.map((step, index) => (
        <li key={step.title} className="flex items-start gap-4">
          <span
            aria-hidden="true"
            className={cn(
              kop,
              "flex size-8 shrink-0 items-center justify-center rounded-full bg-(--klant-geel) text-sm text-(--klant-navy) @3xl:size-10 @3xl:text-base"
            )}
          >
            {index + 1}
          </span>
          <div className="min-w-0">
            <p className={cn(kop, "text-base leading-[22px] text-(--klant-navy)")}>{step.title}</p>
            <p className="mt-1 text-sm leading-[21px] text-(--klant-zacht)">{step.text}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

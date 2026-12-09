// Na het versturen (Figma 137:6115): bevestiging en daaronder de onderdelen alleen-lezen.
// Zonder hooks; de printknop komt van buiten (alleen op de openbare pagina).

import { Check } from "lucide-react"

import {
  countChoices,
  formatLongDate,
  formatTime,
  type ProposalChoice,
  type PublicProposal,
} from "@/lib/proposal-share"

import { ProposalItemList } from "./ProposalItemList"
import { ChoicePill } from "./ProposalItemCard"
import { clientTexts } from "./texts"

function submittedLine(proposal: PublicProposal): string {
  const date = formatLongDate(proposal.submitted_at)
  const time = formatTime(proposal.submitted_at)
  const name = proposal.submitted_name?.trim()
  if (!date) return name ? `Verstuurd door ${name}.` : ""
  return `Verstuurd op ${date}${time ? ` om ${time}` : ""}${name ? ` door ${name}` : ""}.`
}

export function SubmittedView({ proposal, actions }: { proposal: PublicProposal; actions?: React.ReactNode }) {
  const texts = clientTexts(proposal.form_of_address)
  const counts = countChoices(proposal.items.map((item) => item.choice))
  const line = submittedLine(proposal)
  const rows = (["akkoord", "vraag", "niet_akkoord"] as ProposalChoice[]).filter((choice) => counts[choice] > 0)

  return (
    <div className="space-y-8">
      <section
        aria-labelledby="voorstel-bevestiging"
        className="mx-auto w-full max-w-[620px] rounded-2xl border border-slate-200 bg-white px-5 py-8 text-center sm:px-10 print:border-0 print:py-0"
      >
        <div className="mx-auto flex size-14 items-center justify-center rounded-full bg-green-50">
          <Check aria-hidden="true" className="size-6 text-green-600" strokeWidth={3} />
        </div>
        <h1 id="voorstel-bevestiging" className="mt-5 text-2xl font-bold tracking-tight text-slate-900">
          {texts.thanks}
        </h1>
        <p className="mt-1 text-sm text-slate-500">Akkoord op aanpassingen voor {proposal.customer_name}</p>
        {line && <p className="mt-3 text-sm text-slate-600">{line}</p>}

        {rows.length > 0 && (
          <ul className="mt-6 divide-y divide-slate-100 text-left">
            {rows.map((choice) => (
              <li key={choice} className="flex items-start gap-3 py-3">
                <span className="flex shrink-0 items-center gap-1">
                  <ChoicePill choice={choice} />
                  <span className="text-[11px] font-semibold text-slate-700 tabular-nums">· {counts[choice]}</span>
                </span>
                <span className="text-sm text-slate-700">{texts.afterChoice[choice]}</span>
              </li>
            ))}
          </ul>
        )}

        {actions && <div className="mt-6 flex justify-center print:hidden">{actions}</div>}
      </section>

      <ProposalItemList items={proposal.items} texts={texts} mode="readonly" />
    </div>
  )
}

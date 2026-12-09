// Bovenbalk en kop van de klantpagina (Figma 137:5631 / 137:5922). Zonder hooks.

import { formatLongDate, type PublicProposal } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

export function ProposalTopBar({ className }: { className?: string }) {
  return (
    <div className={cn("border-b border-slate-200 bg-white", className)}>
      <div className="mx-auto flex h-12 w-full max-w-[1200px] items-center gap-3 px-4 sm:px-6">
        <span className="text-base font-bold tracking-tight text-slate-900">iExist</span>
        <span className="text-xs text-slate-500">Akkoord op aanpassingen</span>
      </div>
    </div>
  )
}

export function ProposalHeader({ proposal }: { proposal: PublicProposal }) {
  const created = formatLongDate(proposal.created_on)
  const replyBy = formatLongDate(proposal.reply_by)
  const preparedBy = proposal.prepared_by?.trim() ?? ""

  return (
    <header>
      <p className="text-[11px] font-semibold tracking-wide text-indigo-600 uppercase">
        Voorstel{created ? ` · ${created}` : ""}
      </p>
      <h1 className="mt-1.5 text-2xl leading-tight font-bold tracking-tight text-slate-900 sm:text-[32px]">
        Akkoord op aanpassingen voor {proposal.customer_name}
      </h1>
      {proposal.intro.trim() && (
        <p className="mt-3 text-[15px] leading-relaxed whitespace-pre-line text-slate-600">{proposal.intro}</p>
      )}
      {(preparedBy || replyBy) && (
        <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs text-slate-600">
          {preparedBy && (
            <span>
              Opgesteld door: <span className="font-medium text-slate-900">{preparedBy}</span>
            </span>
          )}
          {replyBy && (
            <span>
              Graag reageren vóór: <span className="font-medium text-slate-900">{replyBy}</span>
            </span>
          )}
        </div>
      )}
    </header>
  )
}

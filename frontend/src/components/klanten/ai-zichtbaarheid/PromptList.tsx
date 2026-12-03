import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import type { AiVisibilityPrompt } from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"

const BADGE_GREEN = "bg-[#ecfdf3] text-[#027a48] dark:bg-green-900/30 dark:text-green-300"
const BADGE_RED = "bg-[#fef3f2] text-[#b42318] dark:bg-red-900/30 dark:text-red-300"

export function PromptBadge({ badge }: { badge: AiVisibilityPrompt["badge"] }) {
  const className = "px-2.5 py-1 text-xs"
  if (badge.kind === "mentioned") {
    return (
      <Pill className={cn(className, BADGE_GREEN)}>
        {badge.rank != null ? `Genoemd als #${badge.rank}` : "Genoemd"}
      </Pill>
    )
  }
  if (badge.kind === "cited") return <Pill className={cn(className, BADGE_GREEN)}>Geciteerd</Pill>
  return <Pill className={cn(className, BADGE_RED)}>Niet genoemd</Pill>
}

/** Kaart "Prompts & antwoorden" (Figma 11:1520); klik op een prompt kiest de vermelding hieronder. */
export function PromptList({
  prompts,
  selectedId,
  onSelect,
}: {
  prompts: AiVisibilityPrompt[]
  selectedId: number | null
  onSelect: (promptId: number) => void
}) {
  return (
    <ResultCard
      id="ai-prompts"
      title="Prompts & antwoorden"
      description="Gevolgd in ProRankTracker. Klik op een prompt om het volledige antwoord per platform te zien."
    >
      {prompts.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          Er worden nog geen prompts gevolgd. Kies prompts via &quot;Prompts beheren&quot; en zet ze in ProRankTracker.
        </p>
      ) : (
        <ul className="-mx-2 flex flex-col">
          {prompts.map((prompt) => {
            const selected = prompt.prompt_id === selectedId
            return (
              <li key={prompt.prompt_id} className="border-b border-[#eef0f3] last:border-b-0 dark:border-border">
                <button
                  type="button"
                  onClick={() => onSelect(prompt.prompt_id)}
                  aria-pressed={selected}
                  className={cn(
                    "flex w-full items-center gap-3 rounded-md px-2 py-2.5 text-left transition-colors hover:bg-muted/60 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                    selected && "bg-[#eef2ff] hover:bg-[#e0e7ff] dark:bg-indigo-500/15 dark:hover:bg-indigo-500/20"
                  )}
                >
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="text-sm font-semibold break-words">“{prompt.prompt}”</span>
                    {prompt.summary && (
                      <span className="truncate text-xs text-muted-foreground" title={prompt.summary}>
                        {prompt.summary}
                      </span>
                    )}
                  </span>
                  <PromptBadge badge={prompt.badge} />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </ResultCard>
  )
}

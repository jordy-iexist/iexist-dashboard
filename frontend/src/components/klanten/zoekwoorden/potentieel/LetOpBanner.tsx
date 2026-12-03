import { LET_OP_TEXT } from "@/lib/keyword-potential"

/** Gele balk onderaan: het is een schatting, geen belofte. */
export function LetOpBanner() {
  return (
    <p
      role="note"
      className="flex flex-wrap gap-x-4 gap-y-1 rounded-xl border border-amber-300 bg-amber-50 px-5 py-3.5 text-[13px] text-amber-900 dark:border-amber-500/50 dark:bg-amber-900/20 dark:text-amber-200"
    >
      <span className="font-semibold">Let op</span>
      <span className="min-w-0 flex-1">{LET_OP_TEXT}</span>
    </p>
  )
}

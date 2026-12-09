// Vaste teksten van de klantpagina, in de aanspreekvorm van de klant ("je" of "u").

import type { ChoiceCounts, ProposalChoice } from "@/lib/proposal-share"

export type Address = "je" | "u"

export type ClientTexts = {
  yourChoices: string
  yourName: string
  namePlaceholder: string
  autoSaved: string
  commentPlaceholder: string
  questionLabel: string
  thanks: string
  afterChoice: Record<ProposalChoice, string>
  missingQuestion: (count: number) => string
  missingName: string
}

export function clientTexts(address: Address): ClientTexts {
  const u = address === "u"
  return {
    yourChoices: u ? "Uw keuzes" : "Jouw keuzes",
    yourName: u ? "Uw naam" : "Je naam",
    namePlaceholder: "Voor- en achternaam",
    autoSaved: u
      ? "U kunt ook later verder: uw keuzes worden automatisch bewaard."
      : "Je kunt ook later verder: je keuzes worden automatisch bewaard.",
    commentPlaceholder: u ? "Typ hier uw opmerking…" : "Typ hier je opmerking…",
    questionLabel: u ? "Wat wilt u weten?" : "Wat wil je weten?",
    thanks: u ? "Bedankt, uw keuzes zijn verstuurd" : "Bedankt, je keuzes zijn verstuurd",
    afterChoice: {
      akkoord: "We voeren de aanpassing door.",
      niet_akkoord: "We doen niets. Een toelichting helpt ons wel.",
      vraag: u ? "We nemen contact met u op." : "We nemen contact met je op.",
    },
    missingQuestion: (count) =>
      count === 1
        ? `Bij 1 vraag staat nog niet wat ${u ? "u wilt" : "je wilt"} weten.`
        : `Bij ${count} vragen staat nog niet wat ${u ? "u wilt" : "je wilt"} weten.`,
    missingName: u ? "Vul uw naam in." : "Vul je naam in.",
  }
}

export const CHOICE_LABELS: Record<ProposalChoice, string> = {
  akkoord: "Akkoord",
  niet_akkoord: "Niet akkoord",
  vraag: "Vraag",
}

/** "Nog 3 onderdelen beoordelen." of "" als alles beoordeeld is. */
export function missingRatingsText(pending: number): string {
  if (pending <= 0) return ""
  return pending === 1 ? "Nog 1 onderdeel beoordelen." : `Nog ${pending} onderdelen beoordelen.`
}

/** "4 van 8 beoordeeld" */
export function progressText(counts: ChoiceCounts): string {
  return `${counts.total - counts.pending} van ${counts.total} beoordeeld`
}

/** "2 akkoord · 1 niet · 1 vraag" (korte regel voor de balk op mobiel). */
export function shortCountsText(counts: ChoiceCounts): string {
  return `${counts.akkoord} akkoord · ${counts.niet_akkoord} niet · ${counts.vraag} vraag`
}

export function onderdelenText(count: number): string {
  return count === 1 ? "1 onderdeel" : `${count} onderdelen`
}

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
  /** Uitleg in drie stappen onder de kop. */
  steps: { title: string; text: string }[]
  /** Contactblok in de zijkolom; met de naam van de opsteller als die bekend is. */
  contactText: (preparedBy: string) => string
  /** Voor de opgeslagen opmerking in alleen-lezen: "Je opmerking:". */
  yourComment: string
  /** Kop boven de onderdelen op de bevestiging. */
  choicesPerItem: string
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
    steps: [
      {
        title: "Lees het voorstel",
        text: u
          ? "Per onderdeel ziet u wat er nu staat en wat we voorstellen."
          : "Per onderdeel zie je wat er nu staat en wat we voorstellen.",
      },
      {
        title: "Kies per onderdeel",
        text: u
          ? "Akkoord, niet akkoord of een vraag. Uw keuze wordt meteen bewaard."
          : "Akkoord, niet akkoord of een vraag. Je keuze wordt meteen bewaard.",
      },
      {
        title: u ? "Verstuur uw keuzes" : "Verstuur je keuzes",
        text: u
          ? "Vul uw naam in en verstuur. Daarna gaan we aan de slag."
          : "Vul je naam in en verstuur. Daarna gaan we aan de slag.",
      },
    ],
    contactText: (preparedBy) => {
      const call = u
        ? "Belt of mailt u gerust, dan lopen we het samen door."
        : "Bel of mail gerust, dan lopen we het samen door."
      const name = preparedBy.trim()
      if (!name) return call
      return `${name} heeft dit voorstel opgesteld. ${u ? "Belt of mailt u" : "Bel of mail"} gerust, dan lopen we het samen door.`
    },
    yourComment: u ? "Uw opmerking:" : "Je opmerking:",
    choicesPerItem: u ? "Uw keuzes per onderdeel" : "Je keuzes per onderdeel",
  }
}

/** Contactgegevens van het bureau (contactblok, bevestiging en de pagina "link werkt niet"). */
export const CONTACT = {
  phoneHref: "tel:0341700284",
  phoneLabel: "0341 700 284",
  emailHref: "mailto:info@iexist.nl",
  emailLabel: "info@iexist.nl",
} as const

export const CHOICE_LABELS: Record<ProposalChoice, string> = {
  akkoord: "Akkoord",
  niet_akkoord: "Niet akkoord",
  vraag: "Vraag",
}

/** Statuslabel op de kaart: na een vraag staat er "Vraag gesteld". */
export const STATUS_LABELS: Record<ProposalChoice, string> = {
  akkoord: "Akkoord",
  niet_akkoord: "Niet akkoord",
  vraag: "Vraag gesteld",
}

export const PENDING_LABEL = "Nog niet beoordeeld"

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

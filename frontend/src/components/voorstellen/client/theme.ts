// Huisstijl van de klantpagina (Figma "Klant – voorstel (iExist-stijl)", kleuren uit de
// Elementor-kit van iexist.nl). De kleuren staan als CSS-variabelen op de wrapper, niet in de
// globale @theme, zodat het dashboard er niets van merkt. Gebruik: `bg-(--klant-navy)`.
// Lettertypen in de lange vorm met vierkante haken en var(): de korte vorm met ronde haken ziet
// tailwind-merge (cn) als font-weight en gooit hem weg naast font-bold.
// De keuzekleuren (akkoord/niet akkoord/vraag) staan in `CHOICE_TONE` als vaste waarden, omdat
// `ChoicePill` ook buiten de wrapper (in het dashboard) gebruikt wordt.

import type { CSSProperties } from "react"

import type { ProposalChoice } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { klantFontVariables } from "./fonts"

export const klantThemeStyle = {
  "--klant-navy": "#161D35",
  "--klant-geel": "#FAB806",
  "--klant-geel-hover": "#FFCF4B",
  "--klant-tekst": "#161D35",
  "--klant-zacht": "#575D6E",
  "--klant-stil": "#80869A",
  "--klant-bg": "#F2F2F2",
  "--klant-vlak": "#F7F7F8",
  "--klant-lijn": "#E3E4E8",
  "--klant-rand": "#CDD0D7",
} as CSSProperties

/** Op de wrapper: lettertypen, basislettertype Nunito en tekstkleur. */
export const klantThemeClass = cn(
  klantFontVariables,
  "font-[family-name:var(--font-klant-tekst)] text-(--klant-tekst) antialiased"
)

/** Montserrat 700 voor koppen (Nunito is het basislettertype van de wrapper). */
export const kop = "font-[family-name:var(--font-klant-kop)] font-bold"

/** Zichtbare focus: navy ring met witte rand ertussen (ook op de gevulde keuzeknoppen). */
export const focusRing =
  "outline-none focus-visible:ring-2 focus-visible:ring-[#161D35] focus-visible:ring-offset-2 focus-visible:ring-offset-white"

/** Vaste kleuren per keuze: tekst, stip/streep en de gevulde knop. */
export const CHOICE_TONE: Record<ProposalChoice, { text: string; fill: string; button: string }> = {
  akkoord: {
    text: "text-[#15803D]",
    fill: "bg-[#15803D]",
    button: "border-[#15803D] bg-[#15803D] text-white hover:bg-[#126B33]",
  },
  niet_akkoord: {
    text: "text-[#DC2626]",
    fill: "bg-[#DC2626]",
    button: "border-[#DC2626] bg-[#DC2626] text-white hover:bg-[#B91C1C]",
  },
  vraag: {
    text: "text-[#C2410C]",
    fill: "bg-[#C2410C]",
    button: "border-[#C2410C] bg-[#C2410C] text-white hover:bg-[#9A3412]",
  },
}

/** Grijze stip bij "Nog niet beoordeeld" / "Nog open". */
export const PENDING_FILL = "bg-[#80869A]"

/** Hoofdknop: gele pil met wit pijlbolletje (zoals op iexist.nl). */
export const primaryButtonClass = cn(
  "inline-flex items-center gap-3 rounded-full py-3 pr-3 pl-6 text-base leading-7 font-bold text-[#161D35] transition-colors",
  "bg-[#FAB806] bg-[linear-gradient(180deg,rgba(255,255,255,.55),rgba(250,184,6,.55))] enabled:hover:bg-[#FFCF4B]",
  "disabled:cursor-not-allowed disabled:opacity-45",
  focusRing
)

/** Secundaire knop: omlijnde navy pil. */
export const secondaryButtonClass = cn(
  "inline-flex h-11 items-center justify-center gap-2 rounded-full border-[1.5px] border-[#161D35] bg-white px-5 text-[15px] font-bold text-[#161D35] transition-colors hover:bg-[#F7F7F8]",
  focusRing
)

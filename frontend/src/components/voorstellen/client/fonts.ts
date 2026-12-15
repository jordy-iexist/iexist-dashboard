// Lettertypen van de klantpagina (iExist-huisstijl): Montserrat voor koppen, Nunito voor tekst.
// Alleen geladen waar de klantweergave staat (openbare pagina, not-found, voorbeeld in het
// dashboard); de root layout en de rest van het dashboard blijven Inter.

import { Montserrat, Nunito } from "next/font/google"

const montserrat = Montserrat({
  subsets: ["latin"],
  weight: ["700"],
  variable: "--font-klant-kop",
  display: "swap",
})

const nunito = Nunito({
  subsets: ["latin"],
  weight: ["400", "600", "700"],
  variable: "--font-klant-tekst",
  display: "swap",
})

/** Zet `--font-klant-kop` en `--font-klant-tekst` op het element. */
export const klantFontVariables = `${montserrat.variable} ${nunito.variable}`

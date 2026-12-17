/** Gedeelde types van de grafieklaag; los van Recharts zodat aanroepers het niet hoeven te importeren. */

export type ChartSeries = {
  /** Data-key in `ChartDatum`. */
  key: string
  label: string
  /** CSS-kleur, bij voorkeur uit `theme.ts` (`seriesColor(i)` of `STATUS_COLORS`). */
  color: string
}

/** Eén punt op de x-as (een meting). `x` is uniek (scan-id), `xLabel` is wat de lezer ziet. */
export type ChartDatum = {
  x: string
  xLabel: string
  [seriesKey: string]: string | number | null
}

/** Vlakband tussen twee waarden per punt (bijv. ± een meetmarge); `lowKey`/`highKey` zijn keys in `ChartDatum`. */
export type ChartBand = {
  lowKey: string
  highKey: string
  /** CSS-kleur; de band wordt licht (doorschijnend) getekend. */
  color: string
  label?: string
}

/** Verticale markering vóór het punt met `x` (bijv. een regelset-wissel); `color` standaard grijs. */
export type ChartMarker = { x: string; label: string; color?: string }

/** Horizontale vlakband over de hele breedte, van `from` tot `to` op de y-as (bijv. "top 3"). */
export type ChartYBand = { from: number; to: number; label?: string; color: string }

/** Losse stip met label op één punt (bijv. een URL-wissel). */
export type ChartPointMarker = { x: string; y: number; label: string }

/** Exacte waarde met eenheid, voor tooltips en directe labels. */
export type ValueFormatter = (value: number, seriesKey: string) => string

/** Korte notatie voor as-labels. */
export type TickFormatter = (value: number) => string

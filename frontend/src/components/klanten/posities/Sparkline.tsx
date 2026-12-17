import type { PositionPoint } from "@/lib/positions"

/** Niet in de top 100 telt in het mini-verloop als 101 (de lijn zakt naar de bodem). */
const OUT_OF_TOP = 101

const TONES = {
  up: "#0ca30c",
  down: "#d03b3b",
  flat: "#98a2b3",
} as const

/**
 * Mini-verloop van een zoekwoord (alleen SVG, geen grafiekbibliotheek): hoger in het vakje is een
 * betere positie. Groen bij gestegen, rood bij gedaald, grijs bij gelijk of onbekend.
 */
export function Sparkline({
  points,
  trend,
  width = 120,
  height = 24,
}: {
  points: PositionPoint[]
  trend: number | null
  width?: number
  height?: number
}) {
  const values = points.map((p) => p.position ?? OUT_OF_TOP)
  if (values.length < 2) {
    return <span className="text-[13px] text-muted-foreground" aria-label="nog geen verloop">—</span>
  }
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const pad = 2
  const step = (width - pad * 2) / (values.length - 1)
  const d = values
    .map((v, i) => {
      const x = pad + i * step
      // Lagere positie = hoger in beeld.
      const y = pad + ((v - min) / span) * (height - pad * 2)
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(" ")
  const color = trend == null || trend === 0 ? TONES.flat : trend > 0 ? TONES.up : TONES.down
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true" className="block">
      <path d={d} fill="none" stroke={color} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

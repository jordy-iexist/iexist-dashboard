import { depthOn, type DepthLimit, type PositionPoint } from "@/lib/positions"

const TONES = {
  up: "#0ca30c",
  down: "#d03b3b",
  flat: "#98a2b3",
} as const

/**
 * Mini-verloop van een zoekwoord (alleen SVG, geen grafiekbibliotheek): hoger in het vakje is een
 * betere positie. Groen bij gestegen, rood bij gedaald, grijs bij gelijk of onbekend. Niet gevonden
 * telt als diepte + 1 van die dag (de lijn zakt naar de bodem): 101 vóór 16 dec 2026, 31 daarna.
 * Zonder `depthLimit` (oudere backend) altijd 101.
 */
export function Sparkline({
  points,
  trend,
  depthLimit,
  width = 120,
  height = 24,
}: {
  points: PositionPoint[]
  trend: number | null
  depthLimit?: DepthLimit | null
  width?: number
  height?: number
}) {
  const values = points.map((p) => p.position ?? depthOn(p.date, depthLimit) + 1)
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

import { useEffect, useRef, useState } from 'react'
import { count, day } from '../format'

// Stacked bars per day: held (bottom) and step-up (top). One axis, recessive grid,
// 2px surface gap between segments, 4px rounded data end, hover tooltip per day.
const SERIES = [
  { key: 'hold', label: 'Held', color: 'var(--hold)' },
  { key: 'step_up', label: 'Step-up', color: 'var(--step)' },
]

function niceMax(v) {
  if (v <= 4) return 4
  const step = Math.pow(10, Math.floor(Math.log10(v)))
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step
  return 10 * step
}

const topRounded = (x, y, w, h, r) => {
  r = Math.min(r, h, w / 2)
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`
}

export default function BarChart({ data, height = 260 }) {
  const ref = useRef(null)
  const [width, setWidth] = useState(600)
  const [hover, setHover] = useState(null)

  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(240, e.contentRect.width)))
    ro.observe(ref.current)
    return () => ro.disconnect()
  }, [])

  const pad = { l: 34, r: 4, t: 8, b: 28 }
  const iw = width - pad.l - pad.r, ih = height - pad.t - pad.b
  const max = niceMax(Math.max(1, ...data.map((d) => d.hold + d.step_up)))
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * max)
  const slot = iw / Math.max(1, data.length)
  const bw = Math.min(36, slot * 0.62)
  const y = (v) => pad.t + ih - (v / max) * ih
  const labelEvery = Math.ceil(data.length / Math.max(1, Math.floor(iw / 56)))

  return (
    <div className="chart" ref={ref}>
      <svg width={width} height={height} role="img" aria-label="Flagged transactions per day, held and step-up">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--line)" strokeWidth={t === 0 ? 1 : 0.6} />
            <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--ink-3)">{Number.isInteger(t) ? t : ''}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const cx = pad.l + slot * i + slot / 2, x = cx - bw / 2
          let base = 0
          const total = d.hold + d.step_up
          const visible = SERIES.filter((s) => d[s.key] > 0)
          return (
            <g key={d.day} opacity={hover === null || hover === i ? 1 : 0.45}>
              {visible.map((s, j) => {
                const v = d[s.key]
                const y0 = y(base), y1 = y(base + v)
                base += v
                const isTop = j === visible.length - 1
                const h = Math.max(1, y0 - y1 - (j > 0 ? 2 : 0))        // 2px gap above the segment below
                return isTop
                  ? <path key={s.key} d={topRounded(x, y1, bw, h, 4)} fill={s.color} />
                  : <rect key={s.key} x={x} y={y1} width={bw} height={h} fill={s.color} />
              })}
              {i % labelEvery === 0 && (
                <text x={cx} y={height - 8} textAnchor="middle" fontSize="11" fill="var(--ink-3)">{day(d.day)}</text>
              )}
              <rect x={pad.l + slot * i} y={pad.t} width={slot} height={ih} fill="transparent"
                    onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <title>{`${day(d.day)}: ${total} flagged`}</title>
              </rect>
            </g>
          )
        })}
      </svg>
      {hover !== null && data[hover] && (
        <div className="tooltip" style={{ left: pad.l + slot * hover + slot / 2, top: y(data[hover].hold + data[hover].step_up) }}>
          <b>{day(data[hover].day)}</b><br />
          Held {count(data[hover].hold)} · Step-up {count(data[hover].step_up)}
        </div>
      )}
    </div>
  )
}

export const ChartLegend = () => (
  <div className="legend">
    {SERIES.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label}</span>)}
  </div>
)

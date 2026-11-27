import { useEffect, useMemo, useRef, useState } from 'react'

/** The width of the box a chart sits in (never less than `minimum`), so the chart fills its card instead of keeping a fixed size. */
function useFit(minimum: number) {
  const ref = useRef<HTMLDivElement>(null)
  const [available, setAvailable] = useState(0)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const measure = () => setAvailable(Math.floor(node.clientWidth))
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  return { ref, width: Math.max(minimum, available) }
}

export const PALETTE = ['#356AE6', '#0F9D91', '#D97706', '#DC2626', '#7C6BC4', '#2FA3B8', '#E58A3A', '#64748B', '#C2417A', '#5BA03A', '#3B86A8', '#A3742B']

export type Row = [string, number]

const nice = (max: number) => {
  if (max <= 0) return { top: 1, step: 0.25 }
  const raw = max / 5
  const pow = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((candidate) => candidate >= raw) ?? raw
  return { top: Math.ceil(max / step) * step, step }
}

/** 1,200,000 -> 1.2M for axis ticks; whole numbers otherwise. */
export const compact = (value: number) => {
  const abs = Math.abs(value)
  if (abs >= 1e9) return `${+(value / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${+(value / 1e6).toFixed(2)}M`
  if (abs >= 1e3) return `${+(value / 1e3).toFixed(1)}K`
  return String(+value.toFixed(2))
}
export const full = (value: number) => value.toLocaleString('en-US', { maximumFractionDigits: 2 })

export function BarChart({ rows, colorEach = false, height = 220, label = 'Bar chart' }: { rows: Row[]; colorEach?: boolean; height?: number; label?: string }) {
  const { ref, width } = useFit(Math.max(320, rows.length * 38 + 60))
  const { top, step } = useMemo(() => nice(Math.max(...rows.map((row) => row[1]), 0)), [rows])
  const plotH = height - 70
  const bar = (width - 56) / Math.max(rows.length, 1)
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, at) => at * step)
  return (
    <div className="chart-scroll" ref={ref}>
      <svg className="chart" viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label}>
        {ticks.map((tick) => {
          const y = 10 + plotH - (tick / top) * plotH
          return (
            <g key={tick}>
              <line x1="48" x2={width - 8} y1={y} y2={y} stroke="#EAF0F6" />
              <text x="44" y={y + 3} textAnchor="end" fontSize="9" fill="#94A3B8">{compact(tick)}</text>
            </g>
          )
        })}
        {rows.map(([name, value], at) => {
          const h = (value / top) * plotH
          const x = 52 + at * bar + bar * 0.15
          return (
            <g key={`${name}-${at}`}>
              <rect x={x} y={10 + plotH - h} width={bar * 0.7} height={Math.max(h, 0)} fill={colorEach ? PALETTE[at % PALETTE.length] : PALETTE[0]} rx="2"><title>{`${name}: ${full(value)}`}</title></rect>
              <text transform={`translate(${x + bar * 0.35} ${plotH + 22}) rotate(${rows.length > 6 ? -40 : 0})`} textAnchor={rows.length > 6 ? 'end' : 'middle'} fontSize="9" fill="#718096">{name.length > 18 ? `${name.slice(0, 17)}…` : name}</text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}

export function GroupedBarChart({ categories, series, height = 220 }: { categories: string[]; series: { name: string; color: string; values: number[] }[]; height?: number }) {
  const { ref, width } = useFit(Math.max(320, categories.length * 70 + 60))
  const { top, step } = useMemo(() => nice(Math.max(...series.flatMap((item) => item.values), 0)), [series])
  const plotH = height - 70
  const group = (width - 56) / Math.max(categories.length, 1)
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, at) => at * step)
  return (
    <div className="chart-scroll" ref={ref}>
      <div className="chart-legend">{series.map((item) => <span key={item.name}><i style={{ background: item.color }} />{item.name}</span>)}</div>
      <svg className="chart" viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label="Grouped bar chart">
        {ticks.map((tick) => {
          const y = 10 + plotH - (tick / top) * plotH
          return <g key={tick}><line x1="48" x2={width - 8} y1={y} y2={y} stroke="#EAF0F6" /><text x="44" y={y + 3} textAnchor="end" fontSize="9" fill="#94A3B8">{compact(tick)}</text></g>
        })}
        {categories.map((name, at) => (
          <g key={name}>
            {series.map((item, index) => {
              const h = (item.values[at] / top) * plotH
              const w = (group * 0.7) / series.length
              const x = 52 + at * group + group * 0.15 + index * w
              return <rect key={item.name} x={x} y={10 + plotH - h} width={w - 2} height={Math.max(h, 0)} fill={item.color} rx="2"><title>{`${name} ${item.name}: ${full(item.values[at])}`}</title></rect>
            })}
            <text x={52 + at * group + group / 2} y={plotH + 24} textAnchor="middle" fontSize="10" fill="#718096">{name}</text>
          </g>
        ))}
      </svg>
    </div>
  )
}

const arc = (cx: number, cy: number, r: number, from: number, to: number) => {
  const point = (angle: number) => [cx + r * Math.cos(angle), cy + r * Math.sin(angle)]
  const [x1, y1] = point(from)
  const [x2, y2] = point(to)
  return `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${to - from > Math.PI ? 1 : 0} 1 ${x2} ${y2} Z`
}

export function PieChart({ rows, height = 220 }: { rows: Row[]; height?: number }) {
  const shown = rows.filter((row) => row[1] > 0)
  const total = shown.reduce((sum, row) => sum + row[1], 0)
  if (!total) return <p className="empty">No Record Found</p>
  let angle = -Math.PI / 2
  return (
    <div className="pie-wrap">
      <svg className="chart" viewBox="0 0 220 220" width={height} height={height} role="img" aria-label="Pie chart">
        {shown.length === 1 ? <circle cx="110" cy="110" r="90" fill={PALETTE[0]} /> : shown.map(([name, value], at) => {
          const next = angle + (value / total) * Math.PI * 2
          const path = arc(110, 110, 90, angle, next)
          angle = next
          return <path key={`${name}-${at}`} d={path} fill={PALETTE[at % PALETTE.length]} stroke="#fff" strokeWidth="1"><title>{`${name}: ${full(value)} (${((value / total) * 100).toFixed(1)}%)`}</title></path>
        })}
      </svg>
      <ul className="pie-legend">
        {shown.slice(0, 12).map(([name, value], at) => <li key={`${name}-${at}`}><i style={{ background: PALETTE[at % PALETTE.length] }} />{name} <b>{((value / total) * 100).toFixed(1)}%</b></li>)}
        {shown.length > 12 ? <li className="muted">+ {shown.length - 12} more in the table</li> : null}
      </ul>
    </div>
  )
}

export function AreaChart({ rows, height = 220 }: { rows: Row[]; height?: number }) {
  const { ref, width } = useFit(Math.max(320, rows.length * 60 + 60))
  const { top, step } = useMemo(() => nice(Math.max(...rows.map((row) => row[1]), 0)), [rows])
  const plotH = height - 60
  const x = (at: number) => 56 + (rows.length === 1 ? (width - 80) / 2 : (at * (width - 80)) / (rows.length - 1))
  const y = (value: number) => 10 + plotH - (value / top) * plotH
  const line = rows.map(([, value], at) => `${at === 0 ? 'M' : 'L'} ${x(at)} ${y(value)}`).join(' ')
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, at) => at * step)
  if (!rows.length) return <p className="empty">No Record Found</p>
  return (
    <div className="chart-scroll" ref={ref}>
      <svg className="chart" viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label="Area chart">
        {ticks.map((tick) => <g key={tick}><line x1="52" x2={width - 8} y1={y(tick)} y2={y(tick)} stroke="#EAF0F6" /><text x="48" y={y(tick) + 3} textAnchor="end" fontSize="9" fill="#94A3B8">{compact(tick)}</text></g>)}
        <path d={`${line} L ${x(rows.length - 1)} ${10 + plotH} L ${x(0)} ${10 + plotH} Z`} fill="#356AE6" opacity="0.15" />
        <path d={line} fill="none" stroke="#356AE6" strokeWidth="2" />
        {rows.map(([name, value], at) => (
          <g key={name}>
            <circle cx={x(at)} cy={y(value)} r="3.5" fill="#356AE6"><title>{`${name}: ${full(value)}`}</title></circle>
            <text x={x(at)} y={plotH + 28} textAnchor="middle" fontSize="9" fill="#718096">{name.slice(0, 3)}</text>
          </g>
        ))}
      </svg>
    </div>
  )
}

export type LineSeries = { name: string; color: string; values: (number | null)[]; dashed?: boolean; step?: boolean }

/** A line chart over named points (days of a month), one or more series; a point with no value breaks the line. */
export function LineChart({ labels, series, height = 240, unit = 'h', label = 'Line chart' }: { labels: string[]; series: LineSeries[]; height?: number; unit?: string; label?: string }) {
  const { ref, width } = useFit(Math.max(360, labels.length * 20 + 70))
  const { top, step } = useMemo(() => nice(Math.max(...series.flatMap((item) => item.values.map((value) => value ?? 0)), 0)), [series])
  const left = 44, plotW = width - left - 14, plotH = height - 56
  const x = (index: number) => left + (labels.length > 1 ? index / (labels.length - 1) : 0.5) * plotW
  const y = (value: number) => 12 + plotH - (value / top) * plotH
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, at) => at * step)
  const path = (item: LineSeries) => {
    let out = ''
    let previous: number | null = null
    item.values.forEach((value, index) => {
      if (value === null) { previous = null; return }
      if (previous === null) out += `M${x(index)} ${y(value)}`
      else out += item.step ? `H${x(index)}V${y(value)}` : `L${x(index)} ${y(value)}`
      previous = value
    })
    return out
  }
  return (
    <div className="chart-scroll" ref={ref}>
      <svg className="chart" viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label}>
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={left} x2={width - 8} y1={y(tick)} y2={y(tick)} stroke="#EAF0F6" />
            <text x={left - 4} y={y(tick) + 3} textAnchor="end" fontSize="9" fill="#94A3B8">{compact(tick)}{unit}</text>
          </g>
        ))}
        {labels.map((name, index) => (index % (labels.length > 16 ? 2 : 1) === 0 ? <text key={`${name}-${index}`} x={x(index)} y={plotH + 30} textAnchor="middle" fontSize="9" fill="#718096">{name}</text> : null))}
        {series.map((item) => (
          <g key={item.name}>
            <path d={path(item)} fill="none" stroke={item.color} strokeWidth="2" strokeDasharray={item.dashed ? '5 4' : undefined} strokeLinejoin="round" />
            {item.values.map((value, index) => (value === null ? null : <circle key={index} cx={x(index)} cy={y(value)} r="2.4" fill={item.color}><title>{`${item.name}, ${labels[index]}: ${+value.toFixed(2)}${unit}`}</title></circle>))}
          </g>
        ))}
      </svg>
      <div className="legend">{series.map((item) => <span key={item.name}><i className="swatch" style={{ background: item.color }} />{item.name}</span>)}</div>
    </div>
  )
}

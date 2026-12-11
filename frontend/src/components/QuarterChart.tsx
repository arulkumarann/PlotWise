import { useMemo } from 'react'
import { Area, Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Layout } from '../lib/api'
import { qLabel } from '../lib/format'

/** Units sold per quarter (bars) and area-weighted price per sqft (line) for one or many layouts. */
export function QuarterChart({ layouts, height = 320 }: { layouts: Layout[]; height?: number }) {
  const data = useMemo(() => {
    const units: Record<string, number> = {}
    const val: Record<string, number> = {}
    const w: Record<string, number> = {}
    for (const l of layouts) {
      const m = l.metrics
      for (const [k, n] of Object.entries(m.units ?? {})) units[k] = (units[k] ?? 0) + n
      for (const [k, p] of Object.entries(m.ppsf ?? {})) {
        const n = (m.units ?? {})[k] ?? 1
        val[k] = (val[k] ?? 0) + p * n
        w[k] = (w[k] ?? 0) + n
      }
    }
    const keys = [...new Set([...Object.keys(units), ...Object.keys(val)])].sort()
    let cum = 0
    return keys.map((k) => {
      cum += units[k] ?? 0
      return { q: qLabel(k), units: units[k] ?? 0, cum, ppsf: w[k] ? Math.round(val[k] / w[k]) : null }
    })
  }, [layouts])

  if (!data.length) return <div className="grid h-48 place-items-center text-sm text-muted">No sales to chart yet.</div>
  const tick = { fontSize: 11, fill: 'rgb(var(--muted))', fontFamily: 'JetBrains Mono' }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={data} margin={{ top: 10, right: 8, left: -8, bottom: 0 }}>
        <defs>
          <linearGradient id="gBar" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="rgb(47 91 255)" stopOpacity={0.95} />
            <stop offset="100%" stopColor="rgb(124 155 255)" stopOpacity={0.6} />
          </linearGradient>
          <linearGradient id="gCum" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="rgb(22 163 74)" stopOpacity={0.25} />
            <stop offset="100%" stopColor="rgb(22 163 74)" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 5" stroke="rgb(var(--line))" vertical={false} />
        <XAxis dataKey="q" tick={tick} tickLine={false} axisLine={false} />
        <YAxis yAxisId="u" tick={tick} tickLine={false} axisLine={false} allowDecimals={false} />
        <YAxis yAxisId="p" orientation="right" tick={tick} tickLine={false} axisLine={false} tickFormatter={(v) => `₹${v}`} />
        <Tooltip
          contentStyle={{ borderRadius: 16, border: '1px solid rgb(var(--line))', background: 'rgb(var(--card))', fontSize: 12 }}
          formatter={(v: number | string, name: string) => (name === 'Price / sqft' ? [`₹${v}`, name] : [v, name])}
        />
        <Legend wrapperStyle={{ fontSize: 11, fontFamily: 'JetBrains Mono' }} />
        <Area yAxisId="u" type="monotone" dataKey="cum" name="Cumulative plots" stroke="rgb(22 163 74)" fill="url(#gCum)" strokeWidth={2} animationDuration={900} />
        <Bar yAxisId="u" dataKey="units" name="Plots sold" fill="url(#gBar)" radius={[8, 8, 0, 0]} maxBarSize={36} animationDuration={900} />
        <Line yAxisId="p" type="monotone" dataKey="ppsf" name="Price / sqft" stroke="rgb(217 119 6)" strokeWidth={2.5} dot={{ r: 3 }} connectNulls animationDuration={1200} />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

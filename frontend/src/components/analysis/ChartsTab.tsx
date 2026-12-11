import { useMemo, useState } from 'react'
import { motion } from 'framer-motion'
import type { Detail } from '../../lib/api'
import { date, inr, num } from '../../lib/format'
import { QuarterChart } from '../QuarterChart'

export function ChartsTab({ detail }: { detail: Detail }) {
  const [sel, setSel] = useState('')
  const rows = detail.layouts.filter((l) => l.enabled && l.role !== 'subject')
  const shown = useMemo(() => (sel ? rows.filter((l) => l.id === sel) : rows), [sel, rows])
  const sold = shown.reduce((s, l) => s + (l.metrics.total_sold ?? 0), 0)
  const value = shown.reduce((s, l) => s + (l.metrics.total_value ?? 0), 0)
  const sqft = shown.reduce((s, l) => s + (l.metrics.sold_sqft ?? 0), 0)
  const first = shown.map((l) => l.metrics.first_sale).filter(Boolean).sort()[0]
  const last = shown.map((l) => l.metrics.last_sale).filter(Boolean).sort().slice(-1)[0]
  const kpi = [
    ['Plots sold', num(sold)], ['Avg ₹ / sqft', sqft ? inr(value / sqft) : '–'], ['Sale value', inr(value)],
    ['First sale', date(first)], ['Latest sale', date(last)],
  ]
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <select className="input !w-auto !py-2" value={sel} onChange={(e) => setSel(e.target.value)}>
          <option value="">All layouts combined</option>
          {rows.map((l) => <option key={l.id} value={l.id}>{l.project_name}</option>)}
        </select>
      </div>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {kpi.map(([k, v], i) => (
          <motion.div key={k} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05 }} className="card p-5">
            <p className="label">{k}</p><p className="display mt-2 text-4xl">{v}</p>
          </motion.div>
        ))}
      </div>
      <div className="card p-5 sm:p-7">
        <p className="label mb-4">Plots sold and price per quarter</p>
        <QuarterChart layouts={shown} height={360} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {rows.map((l, i) => (
          <motion.button key={l.id} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.04 }} onClick={() => setSel(l.id === sel ? '' : l.id)} className={`card p-5 text-left transition hover:border-brand/50 ${l.id === sel ? '!border-brand' : ''}`}>
            <p className="truncate font-semibold">{l.project_name}</p>
            <p className="truncate text-xs text-muted">{l.developer || '—'}</p>
            <div className="mt-3 flex items-end justify-between"><span className="display text-4xl">{l.metrics.total_sold ?? 0}<span className="ml-1 text-base text-muted">plots</span></span><span className="font-mono text-xs text-brand">{l.metrics.avg_ppsf ? `${inr(l.metrics.avg_ppsf)}/sqft` : ''}</span></div>
          </motion.button>
        ))}
      </div>
    </div>
  )
}

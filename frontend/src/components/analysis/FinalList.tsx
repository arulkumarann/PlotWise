import { useState } from 'react'
import { motion } from 'framer-motion'
import { Download } from 'lucide-react'
import { api, type Detail, type Layout } from '../../lib/api'
import { date, num } from '../../lib/format'
import { marksOf } from '../../lib/map'
import { EditableCell } from '../editors'
import { LocationLink, Mark, NearbyMap } from '../NearbyMap'
import { Empty } from '../ui'
import { useLayoutPatch } from './useLayoutPatch'
import { leftOut } from '../../lib/leads'

type Col = { key: keyof Layout; label: string; type?: 'text' | 'number' | 'date'; w: number; align?: 'left' | 'center' }
const COLS: Col[] = [
  { key: 'developer', label: 'Developer', w: 200 }, { key: 'project_name', label: 'Project', w: 190 },
  { key: 'phase', label: 'Phase', w: 70, align: 'center' }, { key: 'city', label: 'City', w: 100 },
  { key: 'region', label: 'Region', w: 130 }, { key: 'micro_market', label: 'Micro market', w: 140 },
  { key: 'project_type', label: 'Type', w: 80, align: 'center' }, { key: 'current_status', label: 'Status', w: 100, align: 'center' },
  { key: 'launched_sqft', label: 'Launched sqft', type: 'number', w: 110, align: 'center' },
  { key: 'launched_units', label: 'Total plots', type: 'number', w: 110, align: 'center' },
  { key: 'unsold_units', label: 'Unsold', type: 'number', w: 80, align: 'center' },
  { key: 'unit_size_range', label: 'Unit size (sqft)', w: 120, align: 'center' },
  { key: 'launch_bsp', label: 'Launch BSP ₹/sqft', type: 'number', w: 120, align: 'center' },
  { key: 'current_bsp', label: 'Current BSP ₹/sqft', w: 130, align: 'center' },
  { key: 'absorbed_pct', label: '% absorbed', type: 'number', w: 100, align: 'center' },
  { key: 'launch_date', label: 'Launch date', type: 'date', w: 130, align: 'center' },
  { key: 'completion_date', label: 'Completion', type: 'date', w: 130, align: 'center' },
]
const DOT: Record<string, string> = { user: 'bg-brand', rera: 'bg-ok', web: 'bg-[#ec4899]', gemini: 'bg-[#a855f7]', derived: 'bg-warn', tngis: 'bg-[#14b8a6]' }

export function FinalList({ detail }: { detail: Detail }) {
  const patch = useLayoutPatch(detail.analysis.id)
  const [spot, setSpot] = useState<string | null>(null)
  const rows = detail.layouts.filter((l) => l.enabled)
  const marks = marksOf(detail.layouts)
  const a = detail.analysis
  if (!rows.length) return <Empty icon={<Download size={24} />} title="No layouts included">Tick “Include” on a layout in the Plan tab.</Empty>

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
          <span className="label">Final list · click any cell to edit</span>
          {Object.entries({ user: 'you', rera: 'TNRERA', web: 'website (click dot)', gemini: 'Gemini', derived: 'from EC, when no website has it', tngis: 'TNGIS' }).map(([k, l]) => (
            <span key={k} className="flex items-center gap-1.5"><span className={`h-2 w-2 rounded-full ${DOT[k]}`} />{l}</span>
          ))}
        </div>
        <a href={api.exportUrl(a.id)} className="btn btn-primary" download><Download size={15} /> Download Excel</a>
      </div>
      <NearbyMap lead={{ lat: a.subject_lat, lon: a.subject_lon, name: a.subject_name || a.name }} leadWord="The land" active={spot} onPick={setSpot}
        points={rows.filter((l) => l.role !== 'subject').map((l) => ({ id: l.id, mark: marks[l.id], name: l.project_name, lat: l.lat, lon: l.lon, distance_km: l.distance_km }))} />
      <div className="card overflow-x-auto">
        <table className="w-full border-separate border-spacing-0 text-left">
          <thead>
            <tr>
              <th className="th">Map</th>
              {COLS.map((c, i) => <th key={c.key} className={`th ${i === 1 ? 'sticky left-0 z-20 !bg-brand-soft shadow-[1px_0_0_rgb(var(--line))]' : ''}`} style={{ minWidth: c.w }}>{c.label}</th>)}
              <th className="th">Plots sold</th><th className="th">Avg ₹/sqft</th><th className="th">Last sale</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((l, ri) => (
              <motion.tr key={l.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: ri * 0.03 }} className="group" onMouseEnter={() => setSpot(l.id)} onMouseLeave={() => setSpot(null)}>
                <td className="td bg-card/40 group-hover:bg-brand/5"><span className="flex items-center gap-2">{marks[l.id] && <Mark on={spot === l.id}>{marks[l.id]}</Mark>}<LocationLink lat={l.lat} lon={l.lon} name={l.project_name} children="Open" /></span></td>
                {COLS.map((c, i) => {
                  const v = l[c.key] as string | number | null
                  const src = l.provenance[c.key as string]?.source
                  const shown = c.type === 'date' ? (v ? date(String(v)) : '') : c.type === 'number' && v != null ? num(Number(v), c.key === 'absorbed_pct' ? 1 : 0) : undefined
                  return (
                    <td key={c.key} className={`td ${i === 1 ? 'sticky left-0 z-10 bg-card shadow-[1px_0_0_rgb(var(--line))] group-hover:bg-brand-soft' : 'relative bg-card/40 group-hover:bg-brand/5'}`}>
                      {src && (() => {
                        const pv = l.provenance[c.key as string]
                        const tip = `${src}${pv?.confidence ? ` · ${Math.round(pv.confidence * 100)}%` : ''}${pv?.url ? ' · open source' : ''}`
                        const cls = `absolute right-1.5 top-1.5 h-2 w-2 rounded-full ${DOT[src] ?? 'bg-muted'}`
                        return pv?.url ? <a href={pv.url} target="_blank" rel="noreferrer" title={tip} className={`${cls} ring-2 ring-transparent hover:ring-brand/40`} /> : <span title={tip} className={cls} />
                      })()}
                      <EditableCell value={v} type={c.type} align={c.align} display={shown} onSave={(nv) => patch.mutate({ id: l.id, patch: { [c.key]: nv === null ? (c.type ? null : '') : nv } as Partial<Layout> })} />
                    </td>
                  )
                })}
                <td className="td text-center font-semibold" title={leftOut(l.metrics.left_out) || undefined}>
                  {l.metrics.no_data ? <span className="font-normal text-warn">no EC yet</span> : <>{l.metrics.total_sold ?? 0}{l.metrics.unsure && <span className="block text-[10px] font-normal text-warn">not sure</span>}</>}</td>
                <td className="td text-center">{l.metrics.avg_ppsf ? num(l.metrics.avg_ppsf) : '–'}</td>
                <td className="td text-center">{l.metrics.last_sale ? date(l.metrics.last_sale) : '–'}</td>
              </motion.tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">Values you type are never overwritten by a later run. Quarterly absorption and price columns come straight from the EC and appear in the Excel and the Charts tab.</p>
    </div>
  )
}

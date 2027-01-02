import { useState } from 'react'
import { CalendarX2 } from 'lucide-react'
import clsx from 'clsx'
import type { Gap } from '../lib/api'
import { date } from '../lib/format'
import { Mark } from './NearbyMap'

export interface LayoutGaps { id: string; mark?: string; name: string; gaps: Gap[] }

/** Each layout's EC periods that are missing, and why. Those where plots may have been sold come first; the land's older history,
 *  which changes no count, is behind a button. */
export function MissingPeriods({ rows, className }: { rows: LayoutGaps[]; className?: string }) {
  const [all, setAll] = useState(false)
  const pick = (keep: (g: Gap) => boolean) => rows.map((r) => ({ ...r, gaps: r.gaps.filter(keep) })).filter((r) => r.gaps.length > 0)
  const sales = pick((g) => g.sales)
  const shown = all ? pick(() => true) : sales
  const older = rows.reduce((n, r) => n + r.gaps.filter((g) => !g.sales).length, 0)
  if (!sales.length && !older) return null
  const retry = sales.some((r) => r.gaps.some((g) => g.retry))
  return (
    <section className={clsx('rounded-2xl border p-4', sales.length ? 'border-warn/40 bg-warn/10' : 'border-line', className)} aria-label="Missing EC periods">
      <p className="flex items-center gap-2 text-sm font-semibold"><CalendarX2 size={15} className={clsx('shrink-0', sales.length ? 'text-warn' : 'text-muted')} /> {sales.length ? 'Missing EC periods: sold plots may be missing too' : 'No period with plot sales is missing'}</p>
      {retry && <p className="mt-1 text-xs text-muted">Retry searches only the periods marked “can be searched again”.</p>}
      {shown.length > 0 && (
        <ul className="mt-3 grid gap-2.5">
          {shown.map((r) => (
            <li key={r.id} className="flex items-start gap-2.5 text-xs">
              {r.mark && <Mark>{r.mark}</Mark>}
              <div className="min-w-0"><p className="font-semibold">{r.name}</p>
                {r.gaps.map((g) => <p key={g.start + g.end + g.why} className={clsx('mt-0.5', !g.sales && 'text-muted')}><span className="whitespace-nowrap font-mono">{date(g.start)} to {date(g.end)}</span>: {g.why}{g.retry && <span className="text-warn"> (can be searched again)</span>}</p>)}</div>
            </li>
          ))}
        </ul>
      )}
      {older > 0 && <button className="mt-3 text-xs font-semibold text-brand hover:underline" onClick={() => setAll(!all)}>{all ? 'Hide the older land history' : `Show ${older} missing period${older === 1 ? '' : 's'} of older land history`}</button>}
    </section>
  )
}

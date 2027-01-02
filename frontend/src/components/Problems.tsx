import { AlertTriangle, ChevronDown } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import clsx from 'clsx'
import type { Problem } from '../lib/api'
import { Mark } from './NearbyMap'

export interface LayoutProblems { id: string; mark?: string; name: string; problems: Problem[] }

/** The layouts whose details are wrong, worst first. Empty when everything is in order. */
export function withProblems(rows: LayoutProblems[]): LayoutProblems[] {
  const stop = (r: LayoutProblems) => (r.problems.some((p) => p.level === 'stop') ? 0 : 1)
  return rows.filter((r) => r.problems.length > 0).sort((a, b) => stop(a) - stop(b))
}

/** One sentence for the question before a run. */
export function problemSummary(rows: LayoutProblems[]): string {
  const bad = withProblems(rows)
  const stopped = bad.filter((r) => r.problems.some((p) => p.level === 'stop')).length
  const other = bad.length - stopped
  return [stopped ? `${stopped} layout${stopped === 1 ? ' is' : 's are'} not searched until ${stopped === 1 ? 'it is' : 'they are'} corrected` : '',
    other ? `${other} layout${other === 1 ? '' : 's'} may be searched in the wrong place` : ''].filter(Boolean).join(', ')
}

/** What to put right before typing CAPTCHAs for it. */
export function ProblemList({ rows, to, onFix, className }: { rows: LayoutProblems[]; to?: string; onFix?: () => void; className?: string }) {
  const [all, setAll] = useState(false)
  const bad = withProblems(rows)
  if (!bad.length) return null
  const fix = 'text-xs font-semibold text-brand underline'
  return (
    <section className={clsx('rounded-2xl border border-warn/40 bg-warn/10 p-4', className)} aria-label="Layout details to check">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-2 text-sm font-semibold"><AlertTriangle size={15} className="shrink-0 text-warn" /> Check these layouts</p>
        {to ? <Link to={to} className={fix}>Correct them in the plan</Link> : onFix ? <button className={fix} onClick={onFix}>Correct them in the plan</button> : null}
      </div>
      <ul className="mt-3 grid gap-2.5">
        {(all ? bad : bad.slice(0, 4)).map((r) => (
          <li key={r.id} className="flex items-start gap-2.5 text-xs">
            {r.mark && <Mark>{r.mark}</Mark>}
            <div className="min-w-0"><p className="font-semibold">{r.name}{r.problems.some((p) => p.level === 'stop') && <span className="ml-2 text-bad">not searched</span>}</p>
              {r.problems.map((p) => <p key={p.text} className="mt-0.5 text-muted">{p.text}.</p>)}</div>
          </li>
        ))}
      </ul>
      {bad.length > 4 && <button className="mt-3 inline-flex items-center gap-1 text-xs font-semibold text-brand" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${bad.length}`} <ChevronDown size={12} className={clsx(all && 'rotate-180')} /></button>}
    </section>
  )
}

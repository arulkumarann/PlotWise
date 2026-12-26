import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Activity, AlertTriangle, CheckCircle2, CircleDot, ScrollText } from 'lucide-react'
import clsx from 'clsx'
import { api, type LeadsSummary, type LogLine } from '../../lib/api'
import { clock, since } from '../../lib/format'
import { ProgressBar, Spinner } from '../ui'

const LEVEL: Record<LogLine['level'], { dot: string; text: string }> = {
  info: { dot: 'bg-muted/60', text: 'text-ink' },
  ok: { dot: 'bg-ok', text: 'text-ink' },
  warn: { dot: 'bg-warn', text: 'text-warn' },
  error: { dot: 'bg-bad', text: 'text-bad' },
}
const KIND: Record<string, string> = { read: 'Reading', media: 'Media', pin: 'Pin', ec: 'EC', system: 'System' }

/** One line of the activity log. Lines about a lead link to it. */
export function LogRow({ l }: { l: LogLine }) {
  const v = LEVEL[l.level] ?? LEVEL.info
  return (
    <li className="flex items-start gap-3 py-1.5 text-[13px]">
      <span className="mt-0.5 w-[88px] shrink-0 whitespace-nowrap font-mono text-[11px] text-muted">{clock(l.ts)}</span>
      <span className={clsx('mt-1.5 h-2 w-2 shrink-0 rounded-full', v.dot)} />
      <span className="w-[62px] shrink-0 font-mono text-[10px] uppercase tracking-[0.12em] text-muted">{KIND[l.kind] ?? l.kind}</span>
      <span className={clsx('min-w-0 flex-1 break-words', v.text)}>{l.ref ? <Link to={`/app/leads/${l.ref}`} className="hover:underline">{l.message}</Link> : l.message}</span>
    </li>
  )
}

/** What the background reader is doing right now: a progress bar while it reads, and whether it is alive at all. */
export function LiveStatus({ s }: { s: LeadsSummary }) {
  const e = s.extract
  const w = s.worker
  const pct = e.total ? e.done / e.total : 0
  return (
    <div className="card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="label flex items-center gap-2"><Activity size={13} /> Reading messages</p>
        <p className={clsx('flex items-center gap-2 text-xs', w.alive ? 'text-muted' : 'text-bad')}>
          <span className={clsx('h-2 w-2 rounded-full', w.alive ? 'animate-pulse bg-ok' : 'bg-bad')} />
          {w.alive ? `Background reader running, last check ${since(w.last_pass_at)}` : w.enabled ? 'Background reader is not running: restart the service' : 'Background reader is switched off (LEAD_WORKER=0)'}
        </p>
      </div>
      {e.running ? (
        <div className="mt-4">
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
            <p className="text-sm"><strong>{e.done}</strong> of <strong>{e.total}</strong> senders read{e.current && <span className="text-muted"> · last: {e.current}</span>}</p>
            <p className="font-mono text-xs text-muted">{Math.round(pct * 100)}%{e.started_at ? ` · started ${since(e.started_at)}` : ''}</p>
          </div>
          <ProgressBar value={pct} running height={10} />
        </div>
      ) : s.pending_senders > 0 ? (
        <p className="mt-3 flex items-start gap-2 text-sm"><CircleDot size={15} className="mt-0.5 shrink-0 text-brand" />{s.pending_senders} sender{s.pending_senders === 1 ? ' has' : 's have'} new messages waiting. They are read automatically (the next check starts within 30 seconds), or press Read new messages.</p>
      ) : (
        <p className="mt-3 flex items-center gap-2 text-sm text-muted"><CheckCircle2 size={15} className="text-ok" /> Everything stored has been read{e.at ? `. Last read finished ${since(e.at)}` : ''}.</p>
      )}
      {e.error && <p className="mt-3 flex items-start gap-2 rounded-xl border border-bad/30 bg-bad/10 p-3 text-xs text-bad"><AlertTriangle size={14} className="mt-0.5 shrink-0" />Last problem: {e.error}</p>}
      {!e.error && w.last_error && <p className="mt-3 flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/10 p-3 text-xs text-warn"><AlertTriangle size={14} className="mt-0.5 shrink-0" />Background problem: {w.last_error}</p>}
    </div>
  )
}

/** The latest few log lines, live, with a link to the full log. */
export function ActivityFeed({ limit = 8 }: { limit?: number }) {
  const q = useQuery({ queryKey: ['lead-log', 'feed', limit], queryFn: () => api.leadLog({ limit }), refetchInterval: 2500 })
  return (
    <div className="card p-5">
      <div className="mb-2 flex items-center justify-between gap-3">
        <p className="label flex items-center gap-2"><ScrollText size={13} /> Activity</p>
        <Link to="/app/logs" className="font-mono text-[11px] uppercase tracking-[0.14em] text-brand hover:underline">Open the full log</Link>
      </div>
      {q.isLoading ? <div className="grid h-16 place-items-center text-brand"><Spinner /></div>
        : q.data && q.data.length > 0 ? <ul className="divide-y divide-line/40">{q.data.map((l) => <LogRow key={l.id} l={l} />)}</ul>
        : <p className="py-2 text-sm text-muted">Nothing has happened yet. When messages are read, media is saved or an EC analysis moves, it shows here.</p>}
    </div>
  )
}

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Pause, Play } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../lib/api'
import { LiveStatus, LogRow } from '../components/leads/Activity'
import { Spinner } from '../components/ui'

const KINDS: [string, string][] = [['', 'All'], ['read', 'Reading'], ['media', 'Media'], ['pin', 'Pins'], ['ec', 'EC'], ['system', 'System']]
const LEVELS: [string, string][] = [['', 'Everything'], ['warn', 'Warnings'], ['error', 'Errors']]

/** The Activity log: everything the lead machinery has done, newest first, updating by itself. */
export default function Logs() {
  const [kind, setKind] = useState('')
  const [level, setLevel] = useState('')
  const [live, setLive] = useState(true)
  const sum = useQuery({ queryKey: ['leads-summary'], queryFn: api.leadsSummary, refetchInterval: 2500 })
  const log = useQuery({ queryKey: ['lead-log', 'page', kind, level], queryFn: () => api.leadLog({ kind, level, limit: 400 }), refetchInterval: live ? 2500 : false })
  const chip = (on: boolean) => clsx('rounded-full border px-3.5 py-1.5 font-mono text-[11px] uppercase tracking-[0.12em] transition', on ? 'border-brand bg-brand/10 text-brand' : 'border-line text-muted hover:text-ink')

  return (
    <div className="grid gap-6">
      <div>
        <Link to="/app" className="mb-4 inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.2em] text-muted hover:text-brand"><ArrowLeft size={13} /> All leads</Link>
        <p className="label mb-2">Leads</p>
        <h1 className="display text-5xl sm:text-6xl">Activity <em className="text-brand">log</em></h1>
        <p className="mt-2 max-w-2xl text-sm text-muted">Every step the server takes on your WhatsApp messages, in plain words: which senders were read and what came out, media saved, map links opened, and EC analyses. Problems appear here with the reason.</p>
      </div>
      {sum.data && <LiveStatus s={sum.data} />}
      <div className="flex flex-wrap items-center gap-2">
        {KINDS.map(([k, label]) => <button key={k} className={chip(kind === k)} onClick={() => setKind(k)}>{label}</button>)}
        <span className="mx-1 h-5 w-px bg-line" />
        {LEVELS.map(([k, label]) => <button key={k} className={chip(level === k)} onClick={() => setLevel(k)}>{label}</button>)}
        <button className="btn btn-ghost btn-sm ml-auto" onClick={() => setLive(!live)}>{live ? <><Pause size={12} /> Pause</> : <><Play size={12} /> Resume</>}</button>
      </div>
      <div className="card p-5">
        {log.isLoading ? <div className="grid h-24 place-items-center text-brand"><Spinner className="!h-5 !w-5" /></div>
          : log.data && log.data.length > 0 ? <ul className="divide-y divide-line/40">{log.data.map((l) => <LogRow key={l.id} l={l} />)}</ul>
          : <p className="py-6 text-center text-sm text-muted">Nothing here{kind || level ? ' for these filters' : ' yet'}.</p>}
      </div>
    </div>
  )
}

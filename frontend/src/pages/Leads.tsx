import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { AlertTriangle, Archive, Copy, Download, LayoutGrid, MapPin, MessageSquareText, Repeat, RotateCcw, Search, Sheet, Trash2, Users, Wand2, Zap } from 'lucide-react'
import clsx from 'clsx'
import { api, type LeadClass, type LeadFilters } from '../lib/api'
import { day, dtime, gain, inr, num } from '../lib/format'
import { CLASS, LEVELS } from '../lib/leads'
import { useDebounced } from '../lib/hooks'
import { ActivityFeed, LiveStatus } from '../components/leads/Activity'
import { ClassPill, EcPill, SheetGrid } from '../components/leads/bits'
import { DeleteFromLead, DeleteLeads, type DeleteWhat } from '../components/leads/dialogs'
import { ExcelFiles } from '../components/leads/ExcelFiles'
import { Empty, ProgressBar, Spinner, useToast } from '../components/ui'

type View = 'dashboard' | 'sheet'
const CLASS_KEYS: LeadClass[] = [...LEVELS, '']

function Tile({ label, value, active, onClick, dot, hint }: { label: string; value: number | string; active?: boolean; onClick?: () => void; dot?: string; hint?: string }) {
  return (
    <button onClick={onClick} disabled={!onClick} title={hint}
      className={clsx('card min-w-0 p-4 text-left transition', onClick && 'hover:-translate-y-0.5 hover:border-brand/40', active && '!border-brand ring-4 ring-brand/15')}>
      <p className="flex items-center gap-2 truncate font-mono text-[10px] uppercase tracking-[0.16em] text-muted">{dot && <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: dot }} />}{label}</p>
      <p className="display mt-1 text-4xl leading-none">{value}</p>
    </button>
  )
}

export default function Leads() {
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const [view, setView] = useState<View>('dashboard')
  const [cls, setCls] = useState<string>('')
  const [status, setStatus] = useState('')
  const [deal, setDeal] = useState('')
  const [search, setSearch] = useState('')
  const [archived, setArchived] = useState(false)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [asking, setAsking] = useState<string[] | null>(null)
  const [one, setOne] = useState<string | null>(null)  // the lead whose trash button was pressed
  const q = useDebounced(search.trim(), 250)
  const filters: LeadFilters = { cls, status, deal, q, archived }

  const sum = useQuery({ queryKey: ['leads-summary'], queryFn: api.leadsSummary, refetchInterval: 5000 })
  const list = useQuery({ queryKey: ['leads', filters], queryFn: () => api.leads(filters), refetchInterval: 6000, enabled: view === 'dashboard' })
  const sheet = useQuery({ queryKey: ['leads-sheet', { cls, status, deal, q }], queryFn: () => api.leadsSheet({ cls, status, deal, q }), refetchInterval: 8000, enabled: view === 'sheet' })
  const s = sum.data

  const refresh = () => { qc.invalidateQueries({ queryKey: ['leads'] }); qc.invalidateQueries({ queryKey: ['leads-summary'] }); qc.invalidateQueries({ queryKey: ['leads-sheet'] }) }
  const extract = useMutation({
    mutationFn: api.extractLeads,
    onSuccess: (r) => { r.pending === 0 ? toast('Nothing new to read: every stored message has already been read', 'ok') : toast(`Reading ${r.pending} sender${r.pending === 1 ? '' : 's'}. The progress shows below and leads appear as they are found`, 'ok'); refresh(); qc.invalidateQueries({ queryKey: ['lead-log'] }) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const mode = useMutation({
    mutationFn: (m: 'queue' | 'auto') => api.saveSettings({ 'leads.ec_mode': m }),
    onSuccess: (_d, m) => { toast(m === 'auto' ? 'Leads with a pin now start their EC analysis by themselves' : 'Leads with a pin now wait for you to press Run EC', 'ok'); refresh() },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const run = useMutation({
    mutationFn: (id: string) => api.runLeadEc(id),
    onSuccess: (r) => { toast(r.message, 'ok'); refresh() },
    onError: (e: Error) => toast(e.message, 'bad'),
  })

  const del = useMutation({
    mutationFn: ({ ids, withAnalysis }: { ids: string[]; withAnalysis: boolean }) => api.deleteLeads(ids, withAnalysis),
    onSuccess: (r) => { toast(`${r.deleted} lead${r.deleted === 1 ? '' : 's'} deleted${r.analyses ? `, with ${r.analyses} EC analys${r.analyses === 1 ? 'is' : 'es'}` : ''}`, 'ok'); setAsking(null); setPicked(new Set()); refresh(); qc.invalidateQueries({ queryKey: ['analyses'] }) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })

  const clear = useMutation({
    mutationFn: async ({ id, what }: { id: string; what: DeleteWhat }) => (what === 'lead' ? (await api.deleteLeads([id], true), 'Lead deleted') : (await api.clearLead(id, what)).message),
    onSuccess: (said, { id }) => { toast(said, 'ok'); setOne(null); pick(id, false); refresh(); ['analyses', 'lead'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })

  const rows = list.data ?? []
  const chosen = rows.filter((r) => picked.has(r.id)) // only what is on screen: a filter never deletes something you cannot see
  const pick = (id: string, on: boolean) => setPicked((p) => { const n = new Set(p); if (on) n.add(id); else n.delete(id); return n })
  const toDelete = rows.filter((r) => asking?.includes(r.id))
  const oneLead = rows.find((r) => r.id === one)
  const clsCount = (k: LeadClass) => s?.by_class[k === '' ? 'none' : k] ?? 0
  const filtered = !!(cls || status || deal || q)
  const reading = s?.extract.running || extract.isPending

  const stats = useMemo(() => {
    const r = rows
    return { shown: r.length, ready: r.filter((x) => x.ec_status === 'queued').length }
  }, [rows])

  return (
    <div className="grid gap-6">
      {asking && toDelete.length > 0 && <DeleteLeads names={toDelete.map((l) => l.title_size)} analyses={toDelete.filter((l) => l.analysis_id).length} busy={del.isPending} onCancel={() => setAsking(null)} onDelete={(w) => del.mutate({ ids: asking, withAnalysis: w })} />}
      {oneLead && <DeleteFromLead name={oneLead.title_size} analysed={!!oneLead.analysis_id} running={oneLead.ec_status === 'preparing' || oneLead.ec_status === 'running'} busy={clear.isPending} onCancel={() => setOne(null)} onDelete={(what) => clear.mutate({ id: oneLead.id, what })} />}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="label mb-2">WhatsApp leads</p>
          <h1 className="display text-5xl sm:text-6xl">Land <em className="text-brand">leads</em></h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button className="btn btn-ghost" onClick={() => extract.mutate()} disabled={reading || !s?.extract.gemini} title={s?.extract.gemini ? 'Read the senders who have new messages' : 'GEMINI_API_KEY is not set on the server'}>
            {reading ? <Spinner /> : <Wand2 size={14} />} Read new messages{(s?.pending_senders ?? 0) > 0 && <span className="grid h-5 min-w-5 place-items-center rounded-full bg-brand px-1 text-[10px] text-white">{s?.pending_senders}</span>}
          </button>
          {filtered && <a className="btn btn-ghost" href={api.leadsExportUrl({ cls, status, deal, q })} download title="Only the leads that match the filters"><Download size={14} /> Excel of this filter</a>}
        </div>
      </div>

      {s && !s.extract.gemini && (
        <div className="flex items-start gap-3 rounded-2xl border border-warn/40 bg-warn/10 p-4 text-sm"><AlertTriangle size={18} className="mt-0.5 shrink-0 text-warn" />
          <p><strong>Gemini is not set up on the server</strong>, so new WhatsApp messages cannot be turned into leads yet. Add <code>GEMINI_API_KEY</code> to the server's <code>.env</code> and restart.</p></div>
      )}
      {s?.extract.error && s.extract.gemini && (
        <div className="flex items-start gap-3 rounded-2xl border border-bad/40 bg-bad/10 p-4 text-sm"><AlertTriangle size={18} className="mt-0.5 shrink-0 text-bad" /><p>New messages could not be read: {s.extract.error}. It tries again by itself.</p></div>
      )}
      {s?.web_error && (
        <div className="flex items-start gap-3 rounded-2xl border border-bad/40 bg-bad/10 p-4 text-sm"><AlertTriangle size={18} className="mt-0.5 shrink-0 text-bad" /><p><strong>Website prices cannot be read:</strong> {s.web_error}. Until then new leads get no selling price, so no class.</p></div>
      )}
      {s && !s.media.configured && s.media.pending > 0 && (
        <div className="flex items-start gap-3 rounded-2xl border border-warn/40 bg-warn/10 p-4 text-sm"><AlertTriangle size={18} className="mt-0.5 shrink-0 text-warn" />
          <p><strong>{s.media.pending} {s.media.pending === 1 ? 'photo, voice note or PDF is' : 'photos, voice notes or PDFs are'} waiting to be saved</strong>, but media storage is not set up. They expire 7 days after they arrive. Add the R2 and Dualhook keys to the server's <code>.env</code>.</p></div>
      )}

      <ExcelFiles />

      {s && <div className="grid items-start gap-4 lg:grid-cols-2"><LiveStatus s={s} /><ActivityFeed /></div>}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7">
        <Tile label="All leads" value={s?.total ?? '–'} active={!cls} onClick={() => setCls('')} />
        {CLASS_KEYS.map((k) => (
          <Tile key={k || 'none'} label={k === '' ? 'Unclassified' : CLASS[k].label} value={s ? clsCount(k) : '–'} dot={CLASS[k].ring}
            active={cls === (k === '' ? 'none' : k)} onClick={() => setCls(cls === (k === '' ? 'none' : k) ? '' : k === '' ? 'none' : k)} />
        ))}
        <Tile label="Repeat offers" value={s?.repeat ?? '–'} hint="The same land sent again" />
      </div>

      <div className="card flex flex-wrap items-center gap-x-6 gap-y-3 p-4">
        <div className="flex min-w-0 items-center gap-3">
          <Zap size={16} className="shrink-0 text-brand" />
          <div className="min-w-0">
            <p className="text-sm font-semibold">EC analysis for a lead with a pin</p>
            <p className="text-xs text-muted">{s?.ec_mode === 'auto' ? `Starts by itself, up to ${s.max_parallel_ec} at a time. You type the CAPTCHAs.` : 'Waits until you press Run EC on the lead.'}</p>
          </div>
        </div>
        <div className="flex rounded-full border border-line p-1" role="group" aria-label="EC analysis mode">
          {(['queue', 'auto'] as const).map((m) => (
            <button key={m} disabled={!s || mode.isPending} onClick={() => s?.ec_mode !== m && mode.mutate(m)}
              className={clsx('rounded-full px-4 py-1.5 font-mono text-[11px] uppercase tracking-[0.14em] transition', s?.ec_mode === m ? 'bg-brand text-white shadow-glow' : 'text-muted hover:text-ink')}>{m === 'queue' ? 'I press Run' : 'Automatic'}</button>
          ))}
        </div>
        <Link to="/app/settings" className="ml-auto text-xs text-muted underline hover:text-brand">Lead rules in Settings</Link>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex rounded-full border border-line p-1" role="tablist">
          {([['dashboard', LayoutGrid, 'Dashboard'], ['sheet', Sheet, 'Excel sheet']] as const).map(([v, Icon, label]) => (
            <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)} className={clsx('inline-flex items-center gap-2 rounded-full px-4 py-1.5 font-mono text-[11px] uppercase tracking-[0.14em] transition', view === v ? 'bg-brand text-white shadow-glow' : 'text-muted hover:text-ink')}><Icon size={13} /> {label}</button>
          ))}
        </div>
        <div className="relative min-w-[200px] flex-1 sm:max-w-sm">
          <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
          <input className="input !pl-10" placeholder="Search name, number, place, price" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <select className="input !w-auto" value={deal} onChange={(e) => setDeal(e.target.value)} aria-label="Outright or joint venture">
          <option value="">OR and JV</option><option value="OR">Outright (OR)</option><option value="JV">Joint venture (JV)</option><option value="unknown">Not stated</option>
        </select>
        <select className="input !w-auto" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="EC analysis status">
          <option value="">Any EC status</option><option value="no_pin">Needs a pin</option><option value="queued">Ready to run</option><option value="preparing">Preparing</option>
          <option value="running">Running</option><option value="review">Analysed</option><option value="failed">Needs attention</option>
        </select>
        {view === 'dashboard' && (
          <button className={clsx('btn btn-sm', archived ? 'btn-primary' : 'btn-ghost')} onClick={() => setArchived(!archived)}><Archive size={13} /> {archived ? 'Showing archived' : `Archived${s?.archived ? ` (${s.archived})` : ''}`}</button>
        )}
        {filtered && <button className="btn btn-ghost btn-sm" onClick={() => { setCls(''); setStatus(''); setDeal(''); setSearch('') }}>Clear filters</button>}
      </div>

      {view === 'sheet' ? (
        sheet.isLoading ? <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
          : sheet.data ? <SheetGrid data={sheet.data} onOpen={(id) => nav(`/app/leads/${id}`)} /> : null
      ) : (
        <>
          {list.isLoading && <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>}
          {list.data && rows.length === 0 && (
            <Empty icon={<Users size={26} />} title={filtered ? 'No leads match' : 'No leads yet'}>
              {filtered ? 'Try clearing the filters.' : (s?.messages ?? 0) > 0
                ? <>There are {num(s?.messages)} WhatsApp messages stored. Press <strong>Read new messages</strong> to turn the land offers in them into leads.</>
                : 'Leads appear here once WhatsApp messages arrive and are read.'}
            </Empty>
          )}
          {rows.length > 0 && (
            <div className="card overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 px-4 py-2.5 text-xs text-muted">
                <span>{stats.shown} lead{stats.shown === 1 ? '' : 's'}{stats.ready > 0 && ` · ${stats.ready} ready for an EC analysis`}</span>
                {chosen.length > 0
                  ? <span className="flex items-center gap-2"><strong className="text-ink">{chosen.length} selected</strong><button className="btn btn-danger btn-sm" onClick={() => setAsking(chosen.map((l) => l.id))}><Trash2 size={12} /> Delete</button><button className="btn btn-ghost btn-sm" onClick={() => setPicked(new Set())}>Clear</button></span>
                  : <span>Click a lead to see its chat, pin, EC analysis and class</span>}
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[980px] border-collapse">
                  <thead>
                    <tr><th className="th w-8"><input type="checkbox" aria-label="Select all leads shown" className="h-4 w-4 accent-[rgb(var(--brand))]" checked={chosen.length === rows.length} onChange={(e) => setPicked(e.target.checked ? new Set(rows.map((r) => r.id)) : new Set())} /></th>{['Lead', 'Class', 'Offer', 'Land', 'Price', 'Profit', 'EC analysis', 'Heard', ''].map((h, k) => <th key={k} className="th">{h}</th>)}</tr>
                  </thead>
                  <tbody>
                    {rows.map((l, i) => {
                      const c = CLASS[l.lead_class]
                      return (
                        <motion.tr key={l.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: Math.min(i, 12) * 0.02 }}
                          onClick={() => nav(`/app/leads/${l.id}`)} className="cursor-pointer transition hover:brightness-95" style={{ background: c.tint, boxShadow: `inset 4px 0 0 ${c.ring}` }}>
                          <td className="td" onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Select ${l.title_size}`} className="h-4 w-4 accent-[rgb(var(--brand))]" checked={picked.has(l.id)} onChange={(e) => pick(l.id, e.target.checked)} /></td>
                          <td className="td max-w-[240px]"><p className="line-clamp-2 font-semibold" title={l.title}>{l.title}</p><p className="truncate text-[11px] text-muted">{l.mediator_name || 'Unknown'}</p><p className="font-mono text-[11px] text-muted">{l.mobile}{l.mode && ` · ${l.mode}`}</p></td>
                          <td className="td"><ClassPill cls={l.lead_class} label={l.class_label} />{l.class_by === 'manual' && <p className="mt-1 text-[10px] text-muted">set by hand</p>}</td>
                          <td className="td"><span className="chip !px-2 !py-0.5 font-mono text-[11px]">{l.deal_type || '?'}</span>{l.repeat && <span className="chip ml-1 !border-warn/40 !bg-warn/10 !px-2 !py-0.5 text-warn" title="Same land sent again"><Repeat size={11} /> {l.offer_count}x</span>}
                            {l.doubles.length > 0 && <span className="chip mt-1 !border-warn/40 !bg-warn/10 !px-2 !py-0.5 text-warn" title={`The same land also came from ${l.doubles.map((d) => d.from).join(', ')}`}><Copy size={11} /> Double: {l.doubles[0].from.slice(0, 18)}{l.doubles.length > 1 && ` +${l.doubles.length - 1}`}</span>}
                            <p className="mt-1 text-xs text-muted">{l.party_type}</p></td>
                          <td className="td max-w-[280px]"><p className="line-clamp-2">{l.land_details || '–'}</p><p className="mt-0.5 flex items-center gap-1 font-mono text-[11px] text-muted">{l.land_extent || 'extent not stated'}{l.lat != null && <MapPin size={11} className="text-brand" />}</p></td>
                          <td className="td max-w-[200px]"><p className="line-clamp-2 text-[13px]">{l.price_terms || '–'}</p>{l.ask_per_sqft != null && <p className="font-mono text-[11px] text-muted">{inr(l.ask_per_sqft)}/sqft</p>}</td>
                          <td className="td min-w-[150px]">
                            {l.profit ? <><p className={clsx('font-mono text-sm font-semibold', l.profit.pct < 0 && 'text-bad')}>{gain(l.profit.pct)}</p><p className="text-[11px] text-muted">cost {inr(l.profit.total_cost)}, sells {inr(l.profit.sell)}</p><p className="text-[10px] text-muted">website prices</p></>
                              : l.ratio_pct != null ? <><p className="font-mono text-sm">JV {l.ratio_pct.toFixed(0)}%</p><p className="text-[11px] text-muted">{l.market_ppsf ? `of ${inr(l.market_ppsf)}/sqft on websites, ` : ''}no profit rule for JV yet</p></>
                              : l.needed ? <><p className={clsx('text-sm font-semibold', l.price_error && 'text-bad')}>{l.price_error ? 'Website prices could not be checked' : 'Too few website prices'}</p><p className="text-[11px] text-muted">must sell at {inr(l.needed.levels[0].sell_at)} or more</p><p className="text-[10px] text-muted">cost {inr(l.needed.total_cost)} per sqft</p></> : <p className="max-w-[170px] text-[11px] text-muted">{l.needs || (l.ec_status === 'review' ? l.class_reason : '–')}</p>}
                          </td>
                          <td className="td min-w-[150px]">
                            <div className="flex items-center gap-2"><EcPill status={l.ec_status} />
                              {l.ec_status === 'queued' && <button className="btn btn-primary btn-sm !px-3" disabled={run.isPending} onClick={(e) => { e.stopPropagation(); run.mutate(l.id) }}>Run EC</button>}
                              {(l.ec_status === 'failed' || (l.ec_status === 'review' && l.unfinished_searches > 0)) && l.lat != null && <button className="btn btn-ghost btn-sm !px-3" disabled={run.isPending} title="Only the failed searches are repeated" onClick={(e) => { e.stopPropagation(); run.mutate(l.id) }}><RotateCcw size={11} /> Retry</button>}</div>
                            {l.ec_status === 'review' && l.unfinished_searches > 0 && <p className="mt-1 text-[11px] text-warn">{l.unfinished_searches} searches did not finish</p>}
                            {(l.ec_status === 'preparing' || l.ec_status === 'running') && <ProgressBar value={l.analysis_progress} running height={6} className="mt-2" />}
                            {(l.ec_status === 'failed' || l.ec_status === 'no_pin') && l.ec_note && <p title={l.ec_note} className={clsx('mt-1 max-w-[210px] text-[11px]', l.ec_status === 'failed' ? 'text-bad' : 'text-warn')}>{l.ec_note.length > 110 ? l.ec_note.slice(0, 110) + '…' : l.ec_note}</p>}
                          </td>
                          <td className="td whitespace-nowrap text-xs text-muted"><p className="flex items-center gap-1"><MessageSquareText size={12} /> {l.msg_count}</p>{l.last_msg_at && <p title={`Last message: ${dtime(l.last_msg_at)}`}>{day(l.last_msg_at)}</p>}</td>
                          <td className="td"><button className="rounded-full p-2 text-muted transition hover:bg-bad/10 hover:text-bad" aria-label={`Delete ${l.title_size}`} onClick={(e) => { e.stopPropagation(); setOne(l.id) }}><Trash2 size={14} /></button></td>
                        </motion.tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}

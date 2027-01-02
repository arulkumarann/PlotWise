import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MessageSquareText, AlertTriangle, ArrowLeft, Archive, Copy, Download, ExternalLink, FileSpreadsheet, FileText, Globe, Lock, MapPin, Mic, Play, Repeat, RotateCcw, Sheet, Trash2 } from 'lucide-react'
import clsx from 'clsx'
import { api, type Lead, type LeadMessage, type Needed, type Profit } from '../lib/api'
import { aboutKm, crore, date, dayOf, dtime, gain, inr, num } from '../lib/format'
import { CLASS, LEVELS, leftOut, mapsUrl } from '../lib/leads'
import { chatStart } from '../lib/chat'
import { useCaptchas } from '../lib/hooks'
import { CaptchaCard } from '../components/Captcha'
import { ClassPill, EcPill } from '../components/leads/bits'
import { MissingPeriods } from '../components/MissingPeriods'
import { ProblemList } from '../components/Problems'
import { WorkbookView } from '../components/WorkbookView'
import { DeleteFromLead, WebPriceList, type DeleteWhat } from '../components/leads/dialogs'
import { LandMonths, NearbyMonths } from '../components/leads/Monthly'
import { NearbyLayouts, OtherLayouts } from '../components/leads/NearbyLayouts'
import { LocationLink, Mark, NearbyMap } from '../components/NearbyMap'
import { marksOf } from '../lib/map'
import { ProgressBar, Spinner, useToast } from '../components/ui'

// ------------------------------------------------------------------ editable fields: saved when you leave the box
function Field({ label, value, onSave, locked, multiline, mono, help, placeholder, className }: {
  label: string; value: string | number | null | undefined; onSave: (v: string) => void; locked?: boolean; multiline?: boolean; mono?: boolean
  help?: string; placeholder?: string; className?: string
}) {
  const shown = value == null ? '' : String(value)
  const [v, setV] = useState(shown)
  useEffect(() => setV(shown), [shown])
  const commit = () => { if (v.trim() !== shown.trim()) onSave(v) }
  const props = { value: v, placeholder, onChange: (e: { target: { value: string } }) => setV(e.target.value), onBlur: commit, className: clsx('input', mono && 'font-mono') }
  return (
    <label className={clsx('grid gap-1.5', className)}>
      <span className="label flex items-center gap-1.5">{label}{locked && <span title="You edited this: new messages will not overwrite it"><Lock size={10} className="text-brand" /></span>}</span>
      {multiline ? <textarea rows={3} {...props} /> : <input {...props} onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} />}
      {help && <span className="text-[11px] text-muted">{help}</span>}
    </label>
  )
}

function Gauge({ ratio, good, mid }: { ratio: number; good: number; mid: number }) {
  const max = Math.max(mid * 1.6, ratio * 1.12, 60)
  const at = (p: number) => `${Math.min(100, (p / max) * 100)}%`
  return (
    <div>
      <div className="relative h-4 overflow-hidden rounded-full">
        <div className="absolute inset-y-0 left-0" style={{ width: at(good), background: CLASS.good.fill }} />
        <div className="absolute inset-y-0" style={{ left: at(good), width: `calc(${at(mid)} - ${at(good)})`, background: CLASS.mid.fill }} />
        <div className="absolute inset-y-0 right-0" style={{ left: at(mid), background: CLASS.bad.fill }} />
        <div className="absolute inset-y-[-3px] w-1 -translate-x-1/2 rounded bg-ink" style={{ left: at(ratio) }} />
      </div>
      <div className="relative mt-1.5 h-4 font-mono text-[10px] text-muted">
        <span className="absolute -translate-x-1/2" style={{ left: at(good) }}>{good}%</span>
        <span className="absolute -translate-x-1/2" style={{ left: at(mid) }}>{mid}%</span>
      </div>
    </div>
  )
}

/** Subham's sum: land + development = cost, against what plots nearby sell at, and the most the land is worth. */
function ProfitSum({ p }: { p: Profit }) {
  const lim = Object.fromEntries(p.levels.map((l) => [l.cls, l.profit])) as Record<string, number>
  const top = Math.max(lim.good * 1.5, p.pct * 1.12, 30)
  const at = (v: number) => `${Math.max(0, Math.min(100, (v / top) * 100))}%`
  const marks = [lim.good, lim.mid, lim.avg].reduce<number[]>((kept, v) => (kept.every((k) => Math.abs(k - v) / top > 0.1) ? [...kept, v] : kept), []) // numbers that would lie on each other are left out
  const zones = [['bad', 0, lim.avg], ['avg', lim.avg, lim.mid], ['mid', lim.mid, lim.good], ['good', lim.good, top]] as const
  const row = (label: string, value: string, note = '', strong = false) => (
    <tr className={clsx(strong && 'font-semibold')}><td className="py-1.5 pr-3">{label}{note && <span className="block text-[11px] font-normal text-muted">{note}</span>}</td><td className="whitespace-nowrap py-1.5 text-right font-mono">{value}</td></tr>
  )
  return (
    <div className="mt-5">
      <p className={clsx('display text-4xl leading-none', p.pct < 0 && 'text-bad')}>{gain(p.pct)}</p>
      <div className="relative mt-4 h-4 rounded-full" role="img" aria-label={`${gain(p.pct)}. Average from ${lim.avg}%, Economical from ${lim.mid}%, Best from ${lim.good}%`}>
        <div className="absolute inset-0 overflow-hidden rounded-full">{zones.map(([c, a, b]) => <div key={c} className="absolute inset-y-0" style={{ left: at(a), width: `calc(${at(b)} - ${at(a)})`, background: CLASS[c].fill }} />)}</div>
        <div className="absolute inset-y-[-3px] w-1 -translate-x-1/2 rounded bg-ink" style={{ left: at(p.pct) }} />
      </div>
      <div className="relative mt-1.5 h-4 font-mono text-[10px] text-muted">{marks.map((v) => <span key={v} className="absolute -translate-x-1/2" style={{ left: at(v) }}>{v}%</span>)}</div>

      <p className="label mt-5">Per sqft of plot</p>
      <table className="mt-1 w-full text-sm"><tbody className="divide-y divide-line/50">
        {row('Land', inr(p.land_cost), `${crore(p.ask_per_acre)} per acre ÷ ${num(p.saleable_per_acre)} sqft of plots`)}
        {row('Development', `+ ${inr(p.dev_cost)}`, 'everything included')}
        {row('Total cost', inr(p.total_cost), '', true)}
        {row('Plots nearby sell at', inr(p.sell), 'middle of the website prices')}
      </tbody></table>

      <p className="label mt-5">Highest price to pay for this land</p>
      <table className="mt-1 w-full text-sm"><tbody className="divide-y divide-line/50">
        {p.levels.map((l) => (
          <tr key={l.cls}><td className="py-1.5 pr-3"><span className="mr-2 inline-block h-2.5 w-2.5 rounded-full" style={{ background: CLASS[l.cls].ring }} />{l.label} <span className="text-muted">({l.profit}% profit)</span></td>
            <td className="whitespace-nowrap py-1.5 text-right font-mono">{l.max_per_acre ? `${crore(l.max_per_acre)} per acre` : 'not possible here'}</td></tr>
        ))}
        <tr><td className="py-1.5 pr-3 text-muted">They ask</td><td className="whitespace-nowrap py-1.5 text-right font-mono text-muted">{crore(p.ask_per_acre)} per acre</td></tr>
      </tbody></table>

    </div>
  )
}

/** The nearby plot price is not known: the cost, and what plots here must sell at for each level. */
function NeededSum({ n }: { n: Needed }) {
  return (
    <div className="mt-5">
      <p className="label">Plots here must sell at</p>
      <table className="mt-1 w-full text-sm"><tbody className="divide-y divide-line/50">
        {n.levels.map((l) => (
          <tr key={l.cls}><td className="py-1.5 pr-3"><span className="mr-2 inline-block h-2.5 w-2.5 rounded-full" style={{ background: CLASS[l.cls].ring }} />{l.label} <span className="text-muted">({l.profit}% profit)</span></td>
            <td className="whitespace-nowrap py-1.5 text-right font-mono">{inr(l.sell_at)} per sqft</td></tr>
        ))}
        <tr><td className="py-1.5 pr-3 text-muted">Total cost<span className="block text-[11px]">land {inr(n.land_cost)} + development {inr(n.dev_cost)}</span></td><td className="whitespace-nowrap py-1.5 text-right font-mono text-muted">{inr(n.total_cost)} per sqft</td></tr>
      </tbody></table>
    </div>
  )
}

function Media({ m }: { m: LeadMessage }) {
  const url = m.media_url ? api.mediaUrl(m.media_url) : ''
  if (m.media_status === 'ok' && url) {
    if (m.type === 'image') return <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={m.text || 'photo'} loading="lazy" className="h-60 min-w-[8rem] max-w-full rounded-xl border border-line bg-ink/5 object-contain" /></a>
    if (m.type === 'audio') return <audio controls preload="none" src={url} className="h-10 w-full max-w-xs" />
    return <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-sm font-semibold text-brand underline"><FileText size={15} /> Open {m.text || 'the file'}</a>
  }
  const why = m.media_status === 'pending' ? 'Waiting to be saved' : m.media_status === 'expired' ? 'Expired before it could be saved' : m.media_status === 'failed' ? (m.media_error || 'Could not be saved')
    : m.media_status === 'placeholder' ? 'The file never arrived from WhatsApp' : ''
  return <p className="flex items-center gap-1.5 text-xs italic text-muted">{m.type === 'audio' ? <Mic size={13} /> : <FileText size={13} />}{m.type === 'media_placeholder' ? 'Photo, voice note or file' : m.type}{why && ` · ${why}`}</p>
}

function Bubble({ m }: { m: LeadMessage }) {
  const out = m.direction === 'out'
  const hasMedia = ['image', 'audio', 'document', 'video', 'media_placeholder', 'sticker'].includes(m.type)
  return (
    <div className={clsx('flex', out ? 'justify-end' : 'justify-start')}>
      <div className={clsx('max-w-[86%] rounded-2xl px-3.5 py-2 text-sm', out ? 'rounded-br-md bg-brand/10' : 'rounded-bl-md border border-line bg-card', m.evidence && 'ring-2 ring-brand/40')}>
        {hasMedia && <div className="mb-1"><Media m={m} /></div>}
        {m.type === 'location' && m.lat != null && m.lon != null && (
          <a href={mapsUrl(m.lat, m.lon)} target="_blank" rel="noreferrer" className="mb-1 inline-flex items-center gap-1.5 font-semibold text-brand underline"><MapPin size={14} /> Map pin {m.lat.toFixed(5)}, {m.lon.toFixed(5)} <ExternalLink size={11} /></a>
        )}
        {m.text && <p className="whitespace-pre-wrap break-words">{m.text}</p>}
        <p className="mt-1 text-right font-mono text-[10px] text-muted">{out ? 'Subham · ' : ''}{dtime(m.ts)}{m.evidence && ' · used for this lead'}</p>
      </div>
    </div>
  )
}

export default function LeadDetail() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const { data: caps = [] } = useCaptchas()
  const [showXl, setShowXl] = useState(false)
  const [asking, setAsking] = useState(false)
  const [spot, setSpot] = useState<string | null>(null)  // the layout under the mouse, on the map or in the table
  const chat = useRef<HTMLDivElement>(null)
  const settings = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const d = useQuery({
    queryKey: ['lead', id], queryFn: () => api.lead(id),
    refetchInterval: (q) => (q.state.data && ['preparing', 'running'].includes(q.state.data.lead.ec_status) ? 2500 : 8000),
  })
  // the chat opens at the messages this lead was read from. Only the chat box scrolls, and only when the lead is opened, not at every refresh
  const openAt = d.data ? chatStart(d.data.messages) : ''
  const toUsed = (behavior: ScrollBehavior) => {
    const box = chat.current
    const msg = openAt && box?.querySelector<HTMLElement>(`[data-msg="${openAt}"]`)
    if (box && msg) box.scrollTo({ top: Math.max(0, msg.offsetTop - 44), behavior })
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => toUsed('instant'), [id, !!d.data])
  // every registered layout around the pin: read apart from the lead, which refreshes every few seconds
  const around = useQuery({ queryKey: ['lead-nearby', id, d.data?.lead.lat, d.data?.lead.lon, d.data?.analysis?.layouts.length], queryFn: () => api.leadNearby(id), enabled: d.data?.lead.lat != null && d.data?.lead.lon != null, staleTime: 60_000 })
  const xl = useQuery({ queryKey: ['lead-xl', d.data?.analysis?.id], queryFn: () => api.analysisPreview(d.data!.analysis!.id), enabled: showXl && !!d.data?.analysis && d.data.analysis.status !== 'draft' })

  const refresh = () => { qc.invalidateQueries({ queryKey: ['lead', id] }); qc.invalidateQueries({ queryKey: ['leads'] }); qc.invalidateQueries({ queryKey: ['leads-summary'] }) }
  const save = useMutation({
    mutationFn: (b: Partial<Lead>) => api.patchLead(id, b),
    onSuccess: (r) => { r.warnings.length ? toast(r.warnings.join('. '), 'warn') : toast('Saved', 'ok'); refresh() },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const run = useMutation({ mutationFn: (fresh: boolean) => api.runLeadEc(id, fresh), onSuccess: (r) => { toast(r.message, 'ok'); refresh() }, onError: (e: Error) => toast(e.message, 'bad') })
  const del = useMutation({
    mutationFn: async (what: DeleteWhat) => (what === 'lead' ? (await api.deleteLeads([id], true), 'Lead deleted') : (await api.clearLead(id, what)).message),
    onSuccess: (said, what) => {
      toast(said, 'ok'); setAsking(false)
      ;['leads', 'leads-summary', 'leads-sheet', 'analyses'].forEach((k) => qc.invalidateQueries({ queryKey: [k] }))
      if (what === 'lead') nav('/app')
      else { setShowXl(false); qc.invalidateQueries({ queryKey: ['lead', id] }); qc.invalidateQueries({ queryKey: ['lead-nearby', id] }) }
    },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const websites = useMutation({ mutationFn: () => api.refreshWebsites(d.data!.analysis!.id), onSuccess: () => { toast('Reading the websites again. The class updates by itself in about a minute', 'ok'); refresh() }, onError: (e: Error) => toast(e.message, 'bad') })
  const setClass = useMutation({ mutationFn: (c: string) => api.setLeadClass(id, c), onSuccess: () => { toast('Class updated', 'ok'); refresh() }, onError: (e: Error) => toast(e.message, 'bad') })

  if (d.isLoading) return <div className="grid h-60 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  if (d.error || !d.data) return <div className="card p-10 text-center"><p className="display text-4xl">Lead not found</p><Link to="/app" className="btn btn-primary mt-6">Back to leads</Link></div>

  const { lead: L, analysis: A, bench, facts, messages, contact } = d.data
  const sv = (k: keyof Lead) => (v: string) => {
    const numeric = ['ask_per_sqft', 'extent_sqft', 'landowner_share_pct', 'advance_inr', 'lat', 'lon'].includes(k as string)
    save.mutate({ [k]: numeric ? (v.trim() === '' ? null : Number(v)) : v } as Partial<Lead>)
  }
  const lk = (k: string) => L.edited.includes(k)
  const val = settings.data?.values ?? {}
  const good = Number(val['leads.good_max_pct'] ?? 30)  // JV only: the older share rule
  const mid = Number(val['leads.mid_max_pct'] ?? 45)
  const mine = caps.filter((c) => A && c.analysis_id === A.id)
  const busy = L.ec_status === 'preparing' || L.ec_status === 'running'
  const canRun = !busy && L.lat != null && L.lon != null
  const c = CLASS[L.lead_class]
  const nearest = A?.layouts.filter((l) => l.role !== 'subject') ?? []
  const marks = marksOf(nearest)
  const fresh = A && !busy ? around.data?.new ?? 0 : 0  // layouts that running the analysis again would add
  const dots = (around.data?.rows ?? []).filter((r) => r.state !== 'in' && r.lat != null && r.lon != null).map((r) => ({ id: r.reg_no, name: `${r.name} · ${r.distance_km} km`, lat: r.lat!, lon: r.lon! }))

  const webError = bench?.web?.error ?? ''
  const unsure = L.needed && !L.lead_class ? L.needs.split('. ')[0].replace(/^Not sure: (.)/, (_m, x: string) => x.toUpperCase()) + '.' : ''  // the numbers are in the table below it
  const refreshWebsites = A && ['review', 'done'].includes(A.status) && (
    <button className="btn btn-ghost btn-sm" onClick={() => websites.mutate()} disabled={websites.isPending || A.running} title="No CAPTCHA needed">{A.running ? <Spinner /> : <Globe size={13} />} {A.running ? 'Reading websites' : 'Refresh website prices'}</button>
  )

  return (
    <div className="grid gap-6">
      {asking && <DeleteFromLead name={L.title_size} analysed={!!A} running={busy || !!A?.running} busy={del.isPending} onCancel={() => setAsking(false)} onDelete={(w) => del.mutate(w)} />}
      <div>
        <Link to="/app" className="mb-4 inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.2em] text-muted hover:text-brand"><ArrowLeft size={13} /> All leads</Link>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="mb-3 flex flex-wrap items-center gap-2"><ClassPill cls={L.lead_class} label={L.class_label} /><EcPill status={L.ec_status} />
              {L.repeat && <span className="chip !border-warn/40 !bg-warn/10 text-warn"><Repeat size={12} /> Sent {L.offer_count} times</span>}
              {L.archived && <span className="chip">Archived</span>}</div>
            <h1 className={clsx('display leading-[1.02]', L.title.length > 34 ? 'text-3xl sm:text-4xl' : 'text-4xl sm:text-5xl')}>{L.title}</h1>
            <p className="mt-2 text-muted">{L.mediator_name && <><strong className="text-ink">{L.mediator_name}</strong> · </>}{L.mobile}{contact.book_name && contact.book_name !== L.mediator_name ? ` · saved as ${contact.book_name}` : ''}{contact.profile_name ? ` · WhatsApp name ${contact.profile_name}` : ''} · {L.mode || 'mode unknown'}</p>
            {L.doubles.length > 0 && (
              <p className="mt-3 inline-flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-warn/40 bg-warn/10 px-3 py-2 text-xs"><Copy size={13} className="shrink-0 text-warn" /><strong>Looks like the same land, sent by someone else:</strong>
                {L.doubles.map((x) => <Link key={x.id} to={`/app/leads/${x.id}`} className="font-semibold text-brand underline">{x.from}{x.analysed ? ' (EC analysis is done there)' : ''}</Link>)}</p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn btn-primary" disabled={!canRun || run.isPending} title={canRun ? '' : busy ? 'Already running' : 'Add the pin location first'} onClick={() => run.mutate(false)}>
              {run.isPending ? <Spinner /> : L.ec_status === 'review' || L.ec_status === 'failed' ? <RotateCcw size={14} /> : <Play size={14} />}
              {L.ec_status === 'queued' ? 'Run EC analysis' : fresh > 0 ? `Add ${fresh} new layout${fresh === 1 ? '' : 's'}${L.unfinished_searches > 0 ? `, retry ${L.unfinished_searches}` : ''}` : L.unfinished_searches > 0 && !busy ? `Retry ${L.unfinished_searches} failed search${L.unfinished_searches === 1 ? '' : 'es'}` : L.ec_status === 'review' ? 'Update analysis' : L.ec_status === 'failed' ? 'Retry analysis' : 'Run EC analysis'}
            </button>
            {A && !busy && L.ec_status !== 'queued' && <button className="btn btn-ghost" disabled={run.isPending} title="Search every layout on the portal again" onClick={() => confirm('Start over? Every EC is searched again, so every CAPTCHA has to be typed again. To repeat only what failed, use the blue button.') && run.mutate(true)}>Start over</button>}
            <button className="btn btn-ghost" onClick={() => save.mutate({ archived: !L.archived }, { onSuccess: () => { if (!L.archived) nav('/app') } })}><Archive size={13} /> {L.archived ? 'Restore' : 'Archive'}</button>
            <button className="btn btn-ghost !px-3 hover:!border-bad/50 hover:text-bad" aria-label="Delete" title="Delete the EC run, the website prices or the lead" onClick={() => setAsking(true)}><Trash2 size={14} /></button>
          </div>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1.05fr_1fr]">
        {/* ----------------------------------------------------------- class + EC analysis (right on desktop, first on mobile) */}
        <div className="grid content-start gap-6 lg:order-2">
          <section className="card overflow-hidden" style={{ boxShadow: `inset 0 4px 0 ${c.ring}` }}>
            <div className="p-6">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="label">Class</p>
                <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Set the class">
                  {LEVELS.map((k) => (
                    <button key={k} onClick={() => setClass.mutate(k)} disabled={setClass.isPending} className={clsx('rounded-full border px-3 py-1 font-mono text-[10px] uppercase tracking-[0.12em] transition', L.lead_class === k && L.class_by === 'manual' ? 'border-ink' : 'border-line hover:border-brand/50')} style={{ background: CLASS[k].tint }}>{CLASS[k].label}</button>
                  ))}
                  <button onClick={() => setClass.mutate('auto')} disabled={setClass.isPending || !A} title={A ? 'Work it out again from the EC analysis' : 'Needs an EC analysis first'} className="rounded-full border border-line px-3 py-1 font-mono text-[10px] uppercase tracking-[0.12em] text-muted transition hover:border-brand/50 hover:text-ink disabled:opacity-40">Auto</button>
                </div>
              </div>
              <div className="mt-4 flex items-center gap-3"><span className="display text-5xl leading-none">{L.class_label || c.label}</span>{L.class_by === 'manual' && <span className="chip">set by hand</span>}</div>
              <p className="mt-3 text-sm">{unsure || L.class_reason || (A ? 'Will be worked out when the EC analysis finishes.' : L.lat == null ? 'Add the pin location. The EC analysis starts from it, and the class comes from the analysis.' : 'Run the EC analysis to classify this lead.')}</p>
              {L.profit && <ProfitSum p={L.profit} />}
              {!L.profit && L.ratio_pct != null && (
                <div className="mt-5"><p className="mb-2 text-xs text-muted">Landowner's share works out to <strong className="text-ink">{L.ratio_pct.toFixed(0)}%</strong> of {L.market_ppsf ? `the ${inr(L.market_ppsf)} per sqft websites ask for plots nearby` : 'the plot price'}</p><Gauge ratio={L.ratio_pct} good={good} mid={mid} /></div>
              )}
              {L.needed && !L.lead_class && <NeededSum n={L.needed} />}
              {L.needs && !L.lead_class && !L.needed && <p className="mt-4 flex items-start gap-2 rounded-xl border border-warn/40 bg-warn/10 p-3 text-xs"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-warn" />{L.needs}</p>}
              {facts.length > 0 && <details className="mt-4 text-xs text-muted"><summary className="cursor-pointer font-semibold hover:text-ink">How this was worked out</summary><ul className="mt-2 grid gap-1.5">{facts.map((f) => <li key={f} className="flex gap-2"><span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-muted" />{f}</li>)}</ul></details>}
            </div>
          </section>

          {A && <LandMonths pace={L.pace} monthly={A.monthly} />}

          {bench?.web && (bench.web.n > 0 || webError) && (
            <section className="card p-6">
              <div className="flex flex-wrap items-center justify-between gap-3"><p className="label">Nearby plot price</p>{refreshWebsites}</div>
              {webError && (
                <p className="mt-3 flex items-start gap-2 rounded-xl border border-bad/40 bg-bad/10 p-3 text-xs"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-bad" /><span><strong>{bench.market_ppsf ? 'Some website prices' : 'Website prices'} could not be checked:</strong> {webError}. {bench.market_ppsf ? 'The price below may miss some adverts.' : 'So this lead has no selling price yet.'} Once that is fixed, press “Refresh website prices”.</span></p>
              )}
              {bench.web.n > 0 && (
                <>
                  <p className={clsx('display mt-3 text-4xl', !bench.market_ppsf && 'text-muted')}>{inr(bench.web.median)}<span className="ml-1.5 text-base text-muted">per sqft</span></p>
                  <p className="mb-3 mt-1 text-xs text-muted">{!bench.market_ppsf && 'Too few to use: '}{bench.web.n === 1 ? 'the only website price found.' : `${bench.market_ppsf ? 'Middle' : 'middle'} of ${bench.web.n} website prices, ${inr(bench.web.low)} to ${inr(bench.web.high)}.`}
                    {(bench.web.wider?.length ?? 0) > 0 && ` The nearest villages had too few adverts, so these were read too: ${bench.web.wider!.map((w) => (w.km != null ? `${w.village} (${w.km} km)` : w.village)).join(', ')}.`}</p>
                  <WebPriceList web={bench.web} />
                </>
              )}
            </section>
          )}

          <section className="card p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="label">EC analysis</p>
              {A && <Link to={`/app/a/${A.id}`} className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.14em] text-brand hover:underline">Open full analysis <ExternalLink size={12} /></Link>}
            </div>
            {L.pin_moved && !busy && <p className="mt-3 flex items-start gap-2 rounded-xl border border-warn/40 bg-warn/10 p-3 text-xs"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-warn" /><span><strong>The pin is now somewhere else.</strong> This analysis is for the older place. Press the blue button at the top to analyse the new one.</span></p>}
            {!A && <p className="mt-3 text-sm text-muted">{L.lat == null ? (L.ec_note ? <span className="text-warn">{L.ec_note}</span> : 'No pin yet. Paste a Google Maps link or the coordinates below.') : L.ec_status === 'failed' ? <span className="text-bad">{L.ec_note}</span> : `Not started. It will look at layouts registered near the pin and read their Encumbrance Certificates.${L.ec_hold && val['leads.ec_mode'] === 'auto' ? ' You deleted the last one, so it waits until you press Run EC analysis.' : ''}`}</p>}
            {A && (
              <>
                <p className="mt-2 text-sm">{A.name} · {A.radius_km} km around the pin · {nearest.length} nearby layouts</p>
                {busy && <ProgressBar value={A.progress} running height={8} className="mt-3" />}
                {L.ec_status === 'failed' && <p className="mt-3 text-sm text-bad">{L.ec_note || A.error}</p>}
                {!busy && L.unfinished_searches > 0 && <p className="mt-3 flex items-start gap-2 rounded-xl border border-warn/40 bg-warn/10 p-3 text-xs"><AlertTriangle size={14} className="mt-0.5 shrink-0 text-warn" /><span><strong>{L.unfinished_searches} EC search{L.unfinished_searches === 1 ? '' : 'es'} did not finish</strong>, so some layouts below have no sales yet. Retry repeats only those; finished ones are kept.</span></p>}
                <ProblemList className="mt-4" to={`/app/a/${A.id}?tab=plan`} rows={A.layouts.map((l) => ({ id: l.id, mark: marks[l.id], name: l.name, problems: l.problems ?? [] }))} />
                {!busy && <MissingPeriods className="mt-4" rows={A.layouts.map((l) => ({ id: l.id, mark: marks[l.id], name: l.name, gaps: l.gaps ?? [] }))} />}
                {mine.length > 0 && (
                  <div className="mt-4 rounded-2xl border border-warn/30 bg-warn/[0.07] p-4"><p className="mb-3 text-sm font-semibold text-warn">{mine.length} CAPTCHA{mine.length > 1 ? 's' : ''} waiting for you</p><div className="max-w-[290px]"><CaptchaCard item={mine[0]} /></div></div>
                )}
                {nearest.length > 0 && <NearbyMap className="mt-5" lead={{ lat: L.lat, lon: L.lon, name: L.title }} points={nearest.map((l) => ({ ...l, mark: marks[l.id] }))} dots={dots} active={spot} onPick={setSpot} />}
                {nearest.length > 0 && (
                  <div className="mt-5 overflow-x-auto">
                    <table className="w-full min-w-[680px] border-collapse">
                      <thead><tr>{['Nearby layout', 'Location', 'Registered', 'Plots', 'Sold', 'Sold a month', 'Website ₹/sqft', 'Last sale'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
                      <tbody>
                        {nearest.map((l) => (
                          <tr key={l.id} onMouseEnter={() => setSpot(l.id)} onMouseLeave={() => setSpot(null)} className={clsx('transition', spot === l.id && 'bg-brand/10')}>
                            <td className="td"><div className="flex items-start gap-2.5"><Mark on={spot === l.id}>{marks[l.id]}</Mark><div className="min-w-0"><p className="font-semibold">{l.name}</p><p className="text-[11px] text-muted">{l.developer}</p>{l.other && <p className="text-[11px] text-warn">Not in TNRERA · from {l.other === 'cmda' ? 'CMDA' : 'websites'}</p>}</div></div></td>
                            <td className="td whitespace-nowrap">{l.distance_km != null && <p className="font-mono">{l.other ? aboutKm(l.distance_km, l.about_km) : `${l.distance_km} km`}</p>}<LocationLink lat={l.lat} lon={l.lon} name={l.name} children="Map" /></td><td className="td whitespace-nowrap font-mono text-xs">{l.year ?? date(l.registered)}</td><td className="td font-mono">{num(l.units)}</td>
                            <td className="td font-mono" title={leftOut(l.left_out) || undefined}>{l.sold == null ? <span className="font-sans text-xs text-warn">{l.price_only ? 'Price only' : l.no_portal_data ? 'No EC data on the portal' : 'No EC yet'}</span> : num(l.sold)}{l.unsure && <span className="block font-sans text-[10px] text-warn">not sure</span>}</td><td className="td font-mono">{num(l.per_month, 1)}</td>
                            <td className="td whitespace-nowrap font-mono">{l.current_bsp || '–'}</td><td className="td whitespace-nowrap font-mono text-xs">{l.last_sale ?? '–'}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <NearbyMonths monthly={A.monthly} />
                <div className="mt-5 flex flex-wrap gap-2">
                  {!(bench?.web && (bench.web.n > 0 || webError)) && refreshWebsites}
                  {['review', 'done'].includes(A.status) && <a className="btn btn-primary btn-sm" href={api.exportUrl(A.id)} download><Download size={13} /> This lead's Excel</a>}
                  {['review', 'done'].includes(A.status) && <button className="btn btn-ghost btn-sm" onClick={() => setShowXl(!showXl)}><Sheet size={13} /> {showXl ? 'Hide' : 'View'} Excel</button>}
                </div>
              </>
            )}
          </section>

          {around.data && <NearbyLayouts data={around.data} analysed={!!A && !busy} />}
          {around.data && <OtherLayouts data={around.data} />}
        </div>

        {/* ----------------------------------------------------------- the lead sheet row (editable) + chat */}
        <div className="grid content-start gap-6 lg:order-1">
          <section className="card p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2"><p className="label flex items-center gap-2"><FileSpreadsheet size={13} /> This row of the lead sheet</p><span className="text-[11px] text-muted">Saved when you leave a box. A lock means new messages will not change it.</span></div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Mediator name" value={L.mediator_name} locked={lk('mediator_name')} onSave={sv('mediator_name')} />
              <Field label="Mobile number" value={L.mobile} onSave={sv('mobile')} mono />
              <label className="grid gap-1.5"><span className="label">Mediator / owner</span>
                <select className="input" value={L.party_type} onChange={(e) => sv('party_type')(e.target.value)}><option>Mediator</option><option>Owner</option></select></label>
              <label className="grid gap-1.5"><span className="label">Mode / source</span>
                <select className="input" value={L.mode} onChange={(e) => sv('mode')(e.target.value)}><option value="">Not set</option><option>Outbound</option><option>Inbound</option></select></label>
              <label className="grid gap-1.5"><span className="label flex items-center gap-1.5">OR / JV{lk('deal_type') && <Lock size={10} className="text-brand" />}</span>
                <select className="input" value={L.deal_type} onChange={(e) => sv('deal_type')(e.target.value)}><option value="">Not stated</option><option value="OR">OR: outright</option><option value="JV">JV: joint venture</option></select></label>
              <Field label="Land extent" value={L.land_extent} locked={lk('land_extent')} onSave={sv('land_extent')} placeholder="1.25 Acres" help={L.extent_sqft ? `= ${num(L.extent_sqft)} sqft` : undefined} />
              <Field className="sm:col-span-2" label="Place (village or area)" value={L.place} locked={lk('place')} onSave={sv('place')} placeholder="Padappai" help={L.place ? undefined : 'Not filled yet: the title is taken from the land details.'} />
              <Field className="sm:col-span-2" label="Land details (place, landmark, road)" value={L.land_details} locked={lk('land_details')} onSave={sv('land_details')} multiline />
              <Field label="Road width" value={L.road_width} locked={lk('road_width')} onSave={sv('road_width')} />
              <Field label="Frontage" value={L.frontage} locked={lk('frontage')} onSave={sv('frontage')} />
              <Field className="sm:col-span-2" label="Price (outright) or JV ratio and advance" value={L.price_terms} locked={lk('price_terms')} onSave={sv('price_terms')} multiline
                help={L.deal_type === 'JV' ? undefined : L.ask_per_sqft ? `Read as ${inr(L.ask_per_sqft)} per sqft of land` : 'Type it as the sender wrote it, e.g. “9 cr per acre”. The price per sqft below is worked out from it.'} />
              {L.deal_type === 'JV'
                ? <Field label="Landowner's share (%)" value={L.landowner_share_pct} locked={lk('landowner_share_pct')} onSave={sv('landowner_share_pct')} mono help="Needed to classify a JV: which side of the ratio is the landowner's?" />
                : <Field label="Asking price per sqft (₹)" value={L.ask_per_sqft} locked={lk('ask_per_sqft')} onSave={sv('ask_per_sqft')} mono />}
              <Field label="Advance (₹)" value={L.advance_inr} locked={lk('advance_inr')} onSave={sv('advance_inr')} mono />
            </div>

            {L.pin_options.length > 0 && (
              <div className="mt-5 rounded-2xl border border-warn/40 bg-warn/10 p-4">
                <p className="text-sm font-semibold">{L.pin_options.length} locations were sent together. Which one is this land?</p>
                <ul className="mt-3 grid gap-2">
                  {L.pin_options.map((o, i) => (
                    <li key={i} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-card px-3 py-2">
                      <a className="inline-flex min-w-0 items-center gap-1.5 text-sm font-semibold text-brand underline" href={o.lat != null && o.lon != null ? mapsUrl(o.lat, o.lon) : o.url} target="_blank" rel="noreferrer"><MapPin size={13} />Location {i + 1}{o.lat != null && o.lon != null && <span className="font-mono text-xs font-normal">{o.lat.toFixed(5)}, {o.lon.toFixed(5)}</span>}<ExternalLink size={11} /></a>
                      <button className="btn btn-primary btn-sm" disabled={save.isPending} onClick={() => save.mutate(o.lat != null ? { lat: o.lat, lon: o.lon, pin_url: o.url } : { pin_url: o.url })}>Use this one</button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="mt-5 grid gap-4 rounded-2xl border border-line/70 p-4 sm:grid-cols-2">
              <Field className="sm:col-span-2" label="Pin location (Google Maps link)" value={L.pin_url} locked={lk('pin_url')} onSave={sv('pin_url')} placeholder="https://maps.app.goo.gl/..." help="Paste the link: the coordinates are read from it." />
              <Field label="Latitude" value={L.lat} onSave={sv('lat')} mono locked={lk('lat')} />
              <Field label="Longitude" value={L.lon} onSave={sv('lon')} mono locked={lk('lon')} />
              <p className="flex items-center gap-2 text-xs text-muted sm:col-span-2"><MapPin size={13} className="text-brand" />{L.lat != null && L.lon != null ? <>Pin from {({ whatsapp_pin: 'a WhatsApp map pin', link: 'the map link', text: 'coordinates in the chat', manual: 'you' } as Record<string, string>)[L.pin_source] ?? 'the chat'}. <a className="font-semibold text-brand underline" href={mapsUrl(L.lat, L.lon)} target="_blank" rel="noreferrer">Open in Google Maps</a></> : 'No pin yet: the EC analysis cannot start without one.'}</p>
            </div>

            <div className="mt-5 grid gap-4 sm:grid-cols-2">
              <Field className="sm:col-span-2" label="VC remarks (typed by you)" value={L.vc_remarks} onSave={sv('vc_remarks')} multiline />
              <Field className="sm:col-span-2" label="Meeting schedule (typed by you)" value={L.meeting_schedule} onSave={sv('meeting_schedule')} placeholder="Meeting fixed on 14-04-2026 at Medavakkam" />
              <Field className="sm:col-span-2" label="Notes" value={L.notes} onSave={sv('notes')} multiline />
            </div>
          </section>

          <section className="card p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-x-3 gap-y-2"><p className="label">Chat · {messages.length} messages</p>
              {messages.some((m) => m.evidence) && <button type="button" className="btn btn-ghost btn-sm" title="Outlined messages were used to fill this lead" onClick={() => toUsed('smooth')}><MessageSquareText size={12} /> Go to used messages</button>}</div>
            <div ref={chat} className="relative grid max-h-[620px] gap-2.5 overflow-y-auto px-1">
              {messages.map((m, i) => {
                const day = dayOf(m.ts)
                const sep = i === 0 || dayOf(messages[i - 1].ts) !== day
                return (
                  <Fragment key={m.id}>
                    {sep && <p className="my-1 text-center font-mono text-[10px] uppercase tracking-[0.18em] text-muted">{new Date(day + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })}</p>}
                    <div data-msg={m.id}><Bubble m={m} /></div>
                  </Fragment>
                )
              })}
              {messages.length === 0 && <p className="text-sm text-muted">No messages stored for this number.</p>}
            </div>
          </section>
        </div>
      </div>

      {showXl && A && (
        <section className="card p-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><p className="label">This lead's Excel · {A.name}</p><a className="btn btn-primary btn-sm" href={api.exportUrl(A.id)} download><Download size={13} /> Download</a></div>
          {xl.isLoading ? <div className="grid h-24 place-items-center text-brand"><Spinner className="!h-5 !w-5" /></div> : xl.data ? <WorkbookView data={xl.data} /> : <p className="text-sm text-muted">Nothing to show yet.</p>}
        </section>
      )}
    </div>
  )
}

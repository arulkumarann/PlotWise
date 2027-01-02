import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ChevronDown, ExternalLink, FileText, FileUp, Plus, Save, Trash2, X } from 'lucide-react'
import clsx from 'clsx'
import { api, type Detail, type ECTask, type Layout, type PlanEntry } from '../../lib/api'
import { date as fdate, num, surveyNo } from '../../lib/format'
import { marksOf } from '../../lib/map'
import { ChipInput } from '../editors'
import { LocationLink, Mark, NearbyMap } from '../NearbyMap'
import { Spinner, useToast } from '../ui'
import { useLayoutPatch } from './useLayoutPatch'

const EMPTY: PlanEntry = { zone: '', district: '', sro: '', villages: [{ village: '', surveys: [] }], confidence: 0, note: '', alternatives: [] }

function Pick({ label, value, options, onChange, disabled }: { label: string; value: string; options: string[]; onChange: (v: string) => void; disabled?: boolean }) {
  const list = value && !options.includes(value) ? [value, ...options] : options
  return (
    <label className="grid gap-1">
      <span className="label !text-[10px]">{label}</span>
      {options.length === 0 && !disabled ? (
        <input className="input !py-2" value={value} placeholder="type…" onChange={(e) => onChange(e.target.value)} />
      ) : (
        <select className="input !py-2" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
          <option value="">Select…</option>
          {list.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      )}
    </label>
  )
}

function PlanEditor({ entry, onChange }: { entry: PlanEntry; onChange: (e: PlanEntry) => void }) {
  const zones = useQuery({ queryKey: ['geo', 'z'], queryFn: api.zones, staleTime: Infinity })
  const dists = useQuery({ queryKey: ['geo', 'd', entry.zone], queryFn: () => api.districts(entry.zone), enabled: !!entry.zone, staleTime: Infinity })
  const sros = useQuery({ queryKey: ['geo', 's', entry.zone, entry.district], queryFn: () => api.sros(entry.zone, entry.district), enabled: !!entry.zone && !!entry.district, staleTime: Infinity })
  const vills = useQuery({ queryKey: ['geo', 'v', entry.zone, entry.district, entry.sro], queryFn: () => api.villages(entry.zone, entry.district, entry.sro), enabled: !!entry.sro, staleTime: Infinity })
  const names = (q: { data?: { name: string }[] }) => q.data?.map((x) => x.name) ?? []
  const setVillage = (i: number, patch: Partial<PlanEntry['villages'][number]>) =>
    onChange({ ...entry, villages: entry.villages.map((v, k) => (k === i ? { ...v, ...patch } : v)) })

  return (
    <div className="grid gap-4 rounded-2xl border border-line/70 bg-card/40 p-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Pick label="Zone" value={entry.zone} options={names(zones)} onChange={(zone) => onChange({ ...entry, zone, district: '', sro: '', villages: entry.villages.map((v) => ({ ...v, village: '' })) })} />
        <Pick label="District" value={entry.district} options={names(dists)} onChange={(district) => onChange({ ...entry, district, sro: '', villages: entry.villages.map((v) => ({ ...v, village: '' })) })} />
        <Pick label="Sub-registrar office" value={entry.sro} options={names(sros)} onChange={(sro) => onChange({ ...entry, sro, villages: entry.villages.map((v) => ({ ...v, village: '' })) })} />
      </div>
      {entry.villages.map((v, i) => (
        <div key={i} className="grid items-start gap-3 sm:grid-cols-[240px_1fr_auto]">
          <Pick label={`Village ${i + 1}`} value={v.village} options={names(vills)} onChange={(village) => setVillage(i, { village })} />
          <label className="grid gap-1"><span className="label !text-[10px]">Survey numbers</span><ChipInput values={v.surveys} onChange={(surveys) => setVillage(i, { surveys })} placeholder="e.g. 199, 200. City: T.S. No. 91/3" /></label>
          <button className="btn btn-ghost btn-sm mt-5" disabled={entry.villages.length === 1} onClick={() => onChange({ ...entry, villages: entry.villages.filter((_, k) => k !== i) })} aria-label="Remove village"><X size={13} /></button>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        {entry.villages.length < 3 && <button className="btn btn-ghost btn-sm" onClick={() => onChange({ ...entry, villages: [...entry.villages, { village: '', surveys: [] }] })}><Plus size={13} /> Add village</button>}
        {entry.confidence > 0 && <span className="chip font-mono text-[11px]">match {Math.round(entry.confidence * 100)}%</span>}
        {entry.note && <span className="chip !border-warn/40 !bg-warn/10 text-warn"><AlertTriangle size={12} /> {entry.note}</span>}
      </div>
      {entry.alternatives.length > 0 && (
        <div className="flex flex-wrap items-center gap-2"><span className="label !text-[10px]">Other matches</span>
          {entry.alternatives.map((a, i) => (
            <button key={i} className="chip transition hover:border-brand hover:text-brand" onClick={() => onChange({ ...entry, zone: a.zone, district: a.district, sro: a.sro, villages: entry.villages.map((v, k) => (k === 0 ? { ...v, village: a.village } : v)) })}>
              {a.village} · {a.sro}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function Fact({ label, value, src }: { label: string; value: string; src?: { source: string; url?: string } }) {
  const tone = src?.source === 'web' ? 'text-[#ec4899]' : src?.source === 'rera' ? 'text-ok' : 'text-muted'
  const inner = <><span className="label !text-[10px]">{label}</span><span className="block text-sm font-semibold">{value}</span>{src && <span className={clsx('block font-mono text-[10px] uppercase tracking-wider', tone)}>{src.source}{src.url ? ' ↗' : ''}</span>}</>
  return src?.url ? <a href={src.url} target="_blank" rel="noreferrer" className="rounded-xl border border-line/70 bg-card/50 px-3 py-2 transition hover:border-brand/50">{inner}</a> : <div className="rounded-xl border border-line/70 bg-card/50 px-3 py-2">{inner}</div>
}

/** What we know about the layout, with where each value came from, and the EC period that will be searched. */
function Facts({ layout: l }: { layout: Layout }) {
  const pv = l.provenance
  return (
    <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
      <Fact label="Total plots" value={l.launched_units != null ? num(l.launched_units) : '—'} src={pv.launched_units} />
      <Fact label="Launch date" value={l.launch_date ? fdate(l.launch_date) : '—'} src={pv.launch_date} />
      <Fact label="Launched area" value={l.launched_sqft ? `${num(l.launched_sqft)} sqft` : '—'} src={pv.launched_sqft} />
      <div className="rounded-xl border border-brand/30 bg-brand/[0.06] px-3 py-2">
        <span className="label !text-[10px] !text-brand">EC period</span>
        <span className="block text-sm font-semibold">{l.ec_window ? `${l.ec_window.start} → ${l.ec_window.end}` : '—'}</span>
        <span className="block text-[10px] leading-tight text-muted">{l.ec_window?.why}</span>
      </div>
    </div>
  )
}

/** What one saved EC covers, in words: villages and surveys, the period, and how many entries it held. */
function ecLabel(t: ECTask): string {
  if (t.message.startsWith('Uploaded EC')) return `${t.message.replace(/^Uploaded EC \(?|\)$/g, '') || 'Uploaded file'} · uploaded · ${t.entry_count} entries`
  const where = [...new Set(t.items.map((i) => i.village).filter(Boolean))].join(', ') || t.sro
  const surveys = t.items.map(surveyNo).filter(Boolean).slice(0, 4).join(', ')
  return `${where}${surveys ? ` · S.No ${surveys}` : ''}${t.start_date ? ` · ${t.start_date} → ${t.end_date}` : ''} · ${t.entry_count} entries`
}

/** Opens the saved EC certificate(s) of a layout in a new tab. One file opens directly; several give a short list. */
function ViewEC({ tasks }: { tasks: ECTask[] }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  if (tasks.length === 0) {
    return <button className="btn btn-ghost btn-sm" disabled title="No EC yet. Run the searches or upload one."><FileText size={13} /> View EC</button>
  }
  if (tasks.length === 1) {
    return <a className="btn btn-ghost btn-sm" href={api.ecFileUrl(tasks[0].id)} target="_blank" rel="noreferrer" title={ecLabel(tasks[0])}><FileText size={13} /> View EC <ExternalLink size={11} /></a>
  }
  return (
    <div ref={box} className="relative">
      <button className="btn btn-ghost btn-sm" aria-expanded={open} onClick={() => setOpen((o) => !o)}><FileText size={13} /> View EC · {tasks.length} <ChevronDown size={12} /></button>
      {open && (
        <ul className="absolute right-0 z-20 mt-2 w-80 max-w-[85vw] divide-y divide-line/60 overflow-hidden rounded-2xl border border-line bg-card shadow-xl">
          {tasks.map((t) => (
            <li key={t.id}>
              <a className="flex items-start gap-2 px-4 py-3 text-xs transition hover:bg-brand/5" href={api.ecFileUrl(t.id)} target="_blank" rel="noreferrer" onClick={() => setOpen(false)}>
                <FileText size={14} className="mt-0.5 shrink-0 text-brand" /><span className="min-w-0 flex-1">{ecLabel(t)}</span><ExternalLink size={12} className="mt-0.5 shrink-0 text-muted" />
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function LayoutCard({ layout, analysisId, locked, ecs, mark }: { layout: Layout; analysisId: string; locked: boolean; ecs: ECTask[]; mark?: string }) {
  const qc = useQueryClient()
  const toast = useToast()
  const patch = useLayoutPatch(analysisId)
  const [plan, setPlan] = useState<PlanEntry[]>(layout.plan.length ? layout.plan : [EMPTY])
  const [dirty, setDirty] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const sig = JSON.stringify(layout.plan)
  useEffect(() => { if (!dirty) setPlan(layout.plan.length ? layout.plan : [EMPTY]) }, [sig]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: () => api.putPlan(layout.id, plan),
    onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ['analysis', analysisId] }); toast('Plan saved', 'ok') },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const del = useMutation({
    mutationFn: () => api.deleteLayout(layout.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['analysis', analysisId] }),
  })
  const upload = useMutation({
    mutationFn: (f: File) => api.uploadEC(layout.id, f),
    onSuccess: (r) => { toast(`Imported ${r.entries} EC entries (${r.village || r.sro})`, 'ok'); qc.invalidateQueries({ queryKey: ['analysis', analysisId] }) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const field = (k: 'village' | 'taluk' | 'district', label: string) => (
    <label className="grid gap-1"><span className="label !text-[10px]">{label}</span>
      <input className="input !py-2" defaultValue={layout[k]} key={layout[k]} disabled={locked} onBlur={(e) => e.target.value !== layout[k] && patch.mutate({ id: layout.id, patch: { [k]: e.target.value } as Partial<Layout> })} />
    </label>
  )
  return (
    <motion.article layout initial={{ opacity: 0, y: 18 }} animate={{ opacity: layout.enabled ? 1 : 0.55, y: 0 }} className="card p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            {mark && <Mark>{mark}</Mark>}
            <h3 className="display text-3xl leading-none">{layout.project_name}</h3>
            {layout.role === 'subject' && <span className="chip !border-brand/40 !bg-brand/10 text-brand">subject</span>}
            <span className="chip font-mono text-[10px] uppercase">{layout.source}</span>
          </div>
          <p className="mt-1 truncate text-xs text-muted">{layout.developer || 'Developer unknown'}{layout.rera_no ? ` · ${layout.rera_no}` : ''}</p>
          {layout.lat != null && layout.lon != null && <p className="mt-1.5"><LocationLink lat={layout.lat} lon={layout.lon} name={layout.project_name}>{layout.distance_km != null ? `${layout.distance_km} km away, open location` : 'Open location'}</LocationLink></p>}
        </div>
        <div className="flex items-center gap-2">
          <input ref={file} type="file" accept="application/pdf" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = '' }} />
          <button className="btn btn-ghost btn-sm" disabled={upload.isPending} onClick={() => file.current?.click()} title="Use an EC PDF you already downloaded">{upload.isPending ? <Spinner /> : <FileUp size={13} />} Upload EC</button>
          <ViewEC tasks={ecs} />
          <label className="flex cursor-pointer items-center gap-2 text-xs text-muted"><input type="checkbox" className="h-4 w-4 accent-[rgb(var(--brand))]" checked={layout.enabled} onChange={(e) => patch.mutate({ id: layout.id, patch: { enabled: e.target.checked } })} /> Include</label>
          <button className="rounded-full p-2 text-muted hover:bg-bad/10 hover:text-bad" aria-label="Delete layout" onClick={() => confirm(`Remove ${layout.project_name}?`) && del.mutate()}><Trash2 size={15} /></button>
        </div>
      </div>

      <Facts layout={layout} />
      <div className="mt-5 grid gap-3 sm:grid-cols-3">{field('village', 'Village (as named)')}{field('taluk', 'Taluk')}{field('district', 'District')}</div>
      <label className="mt-3 grid gap-1"><span className="label !text-[10px]">Survey numbers (all, with sub-divisions)</span>
        <ChipInput values={layout.survey_numbers} onChange={(v) => patch.mutate({ id: layout.id, patch: { survey_numbers: v } })} placeholder="e.g. 199/1A2, 199/1B2. City: T.S. 91/3" />
      </label>

      <p className="label mb-2 mt-6">EC search plan</p>
      {(layout.problems ?? []).map((p) => <p key={p.text} className={clsx('mb-3 flex items-start gap-2 rounded-xl border p-3 text-xs', p.level === 'stop' ? 'border-bad/40 bg-bad/10' : 'border-warn/40 bg-warn/10')}><AlertTriangle size={14} className={clsx('mt-0.5 shrink-0', p.level === 'stop' ? 'text-bad' : 'text-warn')} /><span>{p.level === 'stop' && <strong>Not searched. </strong>}{p.text}.</span></p>)}
      <div className="grid gap-3">
        {plan.map((p, i) => <PlanEditor key={i} entry={p} onChange={(e) => { setPlan((pl) => pl.map((x, k) => (k === i ? e : x))); setDirty(true) }} />)}
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button className="btn btn-ghost btn-sm" onClick={() => { setPlan((p) => [...p, { ...EMPTY, villages: [{ village: '', surveys: [] }] }]); setDirty(true) }}><Plus size={13} /> Another office</button>
        <AnimatePresence>{dirty && (
          <motion.button initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} className="btn btn-primary btn-sm" disabled={save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? <Spinner /> : <Save size={13} />} Save plan
          </motion.button>
        )}</AnimatePresence>
      </div>
      {layout.notes && <p className={clsx('mt-4 whitespace-pre-line rounded-xl bg-ink/[0.04] p-3 text-xs text-muted')}>{layout.notes}</p>}
    </motion.article>
  )
}

export function PlanTab({ detail }: { detail: Detail }) {
  const locked = detail.running
  const a = detail.analysis
  const marks = marksOf(detail.layouts)
  return (
    <div className="grid gap-5">
      {locked && <p className="rounded-2xl bg-warn/10 px-4 py-3 text-sm text-warn">The analysis is running. Edits apply to the next run.</p>}
      <NearbyMap lead={{ lat: a.subject_lat, lon: a.subject_lon, name: a.subject_name || a.name }} leadWord="The land"
        points={detail.layouts.filter((l) => marks[l.id]).map((l) => ({ id: l.id, mark: marks[l.id], name: l.project_name, lat: l.lat, lon: l.lon, distance_km: l.distance_km }))} />
      {detail.layouts.map((l) => <LayoutCard key={l.id} mark={marks[l.id]} layout={l} analysisId={detail.analysis.id} locked={false} ecs={detail.tasks.filter((t) => t.layout_id === l.id && t.has_pdf)} />)}
    </div>
  )
}

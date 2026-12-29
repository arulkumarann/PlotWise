import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, Check, MapPin, Plus, Search, Sparkles, Trash2 } from 'lucide-react'
import clsx from 'clsx'
import { api, type LayoutInput, type ReraItem } from '../lib/api'
import { parseLatLon } from '../lib/geo'
import { useDebounced, useMeta } from '../lib/hooks'
import { LocationLink, Mark, NearbyMap } from '../components/NearbyMap'
import { letter } from '../lib/map'
import { Spinner, useToast } from '../components/ui'

const STEPS = ['Subject land', 'Layouts', 'Review']

// Pre-filled example: a plot near Karanai (Thiruporur) and four TNRERA-registered layouts within 3 km of it.
const EXAMPLE = {
  name: 'Karanai example',
  subject: 'Plot near Karanai, Thirumazhisai',
  coords: '12.6251, 80.1400',
  radius: 10,
  layouts: ['Magizhchi Nagar', 'Skyline Meadows Enclave', 'Infinity Town', 'Coastal Crest'].map((n): LayoutInput => ({ project_name: n })),
}

const fromRera = (r: ReraItem): LayoutInput => ({
  project_name: r.project_name || r.reg_no, source: 'rera', developer: r.developer, village: r.village, taluk: r.taluk,
  district: r.district, rera_no: r.reg_no, lat: r.lat, lon: r.lon, survey_numbers: r.survey_numbers,
})

function AutoSwitch({ on, onChange }: { on: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-start gap-4 rounded-2xl border border-line bg-card/50 p-4 sm:col-span-2">
      <button type="button" role="switch" aria-checked={on} aria-label="Find nearby layouts automatically" onClick={() => onChange(!on)}
        className={clsx('relative mt-0.5 h-6 w-11 shrink-0 rounded-full transition', on ? 'bg-brand' : 'bg-line')}>
        <span className={clsx('absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all', on ? 'left-[22px]' : 'left-0.5')} />
      </button>
      <span className="min-w-0">
        <span className="text-sm font-semibold">Find nearby layouts automatically</span>
        <span className="block text-xs text-muted">
          {on ? <>Uses your coordinates and the rules in <Link to="/app/settings" className="underline">Settings → Nearby layouts</Link>. You can still add or remove layouts.</>
              : 'Off: you type each layout’s name and coordinates yourself. Only those are analysed.'}
        </span>
      </span>
    </div>
  )
}

export default function NewAnalysis() {
  const nav = useNavigate()
  const toast = useToast()
  const { data: meta } = useMeta()
  const [step, setStep] = useState(0)
  const [name, setName] = useState('')
  const [subject, setSubject] = useState('')
  const [coords, setCoords] = useState('')
  const { data: cfg } = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const setting = <T,>(k: string, fallback: T) => (cfg?.values[k] as T | undefined) ?? fallback
  const [radiusSel, setRadiusSel] = useState<number | null>(null)
  const radius = radiusSel ?? setting('layouts.default_radius_km', 10)
  const setRadius = (v: number) => setRadiusSel(v)
  const [autoSel, setAutoSel] = useState<boolean | null>(null)
  const auto = autoSel ?? setting('nearby.auto', true)
  const [mCoords, setMCoords] = useState('')
  const [mVillage, setMVillage] = useState('')
  const [withSubject, setWithSubject] = useState(false)
  const [layouts, setLayouts] = useState<LayoutInput[]>([])
  const [typed, setTyped] = useState('')
  const [nearby, setNearby] = useState<ReraItem[] | null>(null)
  const [gem, setGem] = useState<{ name: string; developer?: string | null; village?: string | null }[] | null>(null)

  const isExample = name === EXAMPLE.name && subject === EXAMPLE.subject && coords === EXAMPLE.coords && layouts.length === EXAMPLE.layouts.length
  const loadExample = () => { setName(EXAMPLE.name); setSubject(EXAMPLE.subject); setCoords(EXAMPLE.coords); setRadiusSel(EXAMPLE.radius); setLayouts(EXAMPLE.layouts); setAutoSel(false); setWithSubject(false); setNearby(null); setGem(null); setStep(0) }
  const clearAll = () => { setName(''); setSubject(''); setCoords(''); setRadiusSel(null); setAutoSel(null); setMCoords(''); setMVillage(''); setLayouts([]); setWithSubject(false); setNearby(null); setGem(null); setStep(0) }
  const ll = parseLatLon(coords)
  const q = useDebounced(typed.trim(), 250)
  const search = useQuery({ queryKey: ['rera-search', q], queryFn: () => api.reraSearch(q), enabled: q.length >= 2 && (meta?.counts.rera ?? 0) > 0 })

  const same = (a: LayoutInput, b: LayoutInput) => (!!a.rera_no && a.rera_no === b.rera_no) || a.project_name.toLowerCase() === b.project_name.toLowerCase()
  const merge = (cur: LayoutInput[], more: LayoutInput[]) => more.reduce((acc, m) => (m.project_name.trim() && !acc.some((c) => same(c, m)) ? [...acc, m] : acc), cur)
  const add = (l: LayoutInput) => { if (l.project_name.trim()) setLayouts((p) => merge(p, [l])) }
  const picked = (r: ReraItem) => layouts.some((l) => l.rera_no === r.reg_no)
  const toggle = (r: ReraItem, on: boolean) => setLayouts((p) => (on ? merge(p, [fromRera(r)]) : p.filter((l) => l.rera_no !== r.reg_no)))
  const ruleNote = `registered at least ${setting('nearby.min_age_months', 20)} months ago, ${setting('nearby.min_plots', 8)}+ plots, up to ${setting('nearby.max_layouts', 10)}${setting('nearby.one_per_location', true) ? ', one per location' : ''}, nearest first`
  const noRera = (meta?.counts.rera ?? 0) === 0

  // Looks up registered layouts around the subject. With `tick`, the ones Settings suggests are added to the selection.
  const findNearby = useMutation({
    mutationFn: async (tick: boolean) => ({ tick, items: await api.reraNearby(ll![0], ll![1], radius) }),
    onSuccess: ({ tick, items }) => { setNearby(items); if (tick) setLayouts((p) => merge(p, items.filter((x) => x.suggested).map(fromRera))) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const askGemini = useMutation({
    mutationFn: () => api.suggestGemini({ area: subject, lat: ll?.[0] ?? null, lon: ll?.[1] ?? null, radius_km: radius }),
    onSuccess: setGem,
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const create = useMutation({
    mutationFn: async () => {
      let chosen = layouts
      if (auto && ll && nearby === null) {
        if (noRera) throw new Error('The TNRERA list is not downloaded yet. Open the Data page and sync it, or turn off automatic layouts.')
        const items = await api.reraNearby(ll[0], ll[1], radius)
        setNearby(items)
        chosen = merge(layouts, items.filter((x) => x.suggested).map(fromRera))
        setLayouts(chosen)
      }
      if (chosen.length === 0) {
        setStep(1)
        throw new Error(auto
          ? `No layouts to analyse: none within ${radius} km passed the rules in Settings → Nearby layouts. Widen the radius, relax the rules, or turn automatic off and add layouts yourself.`
          : 'Add at least one layout first.')
      }
      const all: LayoutInput[] = [...chosen]
      if (withSubject && subject.trim()) all.unshift({ project_name: subject.trim(), role: 'subject', source: 'manual', lat: ll?.[0] ?? null, lon: ll?.[1] ?? null })
      const d = await api.createAnalysis({
        name: name.trim() || subject.trim() || 'Untitled analysis', subject_name: subject.trim(),
        subject_lat: ll?.[0] ?? null, subject_lon: ll?.[1] ?? null, radius_km: radius, layouts: all,
      })
      await api.prepare(d.analysis.id)
      return d.analysis.id
    },
    onSuccess: (id) => nav(`/app/a/${id}`),
    onError: (e: Error) => toast(e.message, 'bad'),
  })

  // Reaching the Layouts step with coordinates: look the neighbours up straight away.
  useEffect(() => {
    if (step === 1 && auto && ll && nearby === null && !noRera && !findNearby.isPending) findNearby.mutate(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, auto, nearby, noRera])

  // Manual add: a name, plus the coordinates when given.
  const manual = parseLatLon(mCoords)
  const addTyped = () => {
    const n = typed.trim()
    if (!n) return
    add({ project_name: n, source: 'manual', lat: manual?.[0] ?? null, lon: manual?.[1] ?? null, village: mVillage.trim() || undefined })
    setTyped(''); setMCoords(''); setMVillage('')
  }
  const canStart = auto ? !!ll || layouts.length > 0 : layouts.length > 0

  const canNext = step === 0 ? true : step === 1 ? layouts.length > 0 : true

  return (
    <div className="mx-auto max-w-5xl">
      <p className="label mb-2">New analysis</p>
      <h1 className="display text-5xl sm:text-6xl">Where should we <em className="text-brand">look</em>?</h1>

      <div className="mt-6 flex flex-wrap items-center gap-3 rounded-2xl border border-brand/30 bg-brand/[0.07] px-4 py-3 text-sm">
        <Sparkles size={16} className="shrink-0 text-brand" />
        <span className="min-w-0 flex-1">{isExample ? <><strong>Example loaded.</strong> The names are filled in. Just press <strong>Start</strong>, or edit anything first.</> : 'Enter your lead’s land below, or load the example to see how it works.'}</span>
        <button className="btn btn-ghost btn-sm" onClick={loadExample} disabled={isExample}>Load example</button>
        <button className="btn btn-ghost btn-sm" onClick={clearAll}>Clear all</button>
      </div>

      <ol className="mt-8 flex items-center gap-3">
        {STEPS.map((s, i) => (
          <li key={s} className="flex flex-1 items-center gap-3">
            <span className={clsx('grid h-8 w-8 shrink-0 place-items-center rounded-full border-2 font-mono text-xs transition', i < step ? 'border-brand bg-brand text-white' : i === step ? 'border-brand text-brand' : 'border-line text-muted')}>
              {i < step ? <Check size={15} strokeWidth={3} /> : i + 1}
            </span>
            <span className={clsx('hidden text-sm font-medium sm:block', i === step ? 'text-ink' : 'text-muted')}>{s}</span>
            {i < STEPS.length - 1 && <span className="h-[2px] flex-1 overflow-hidden rounded bg-line"><motion.span className="block h-full bg-brand" animate={{ width: i < step ? '100%' : '0%' }} /></span>}
          </li>
        ))}
      </ol>

      <AnimatePresence mode="wait">
        <motion.div key={step} initial={{ opacity: 0, x: 30 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -30 }} transition={{ duration: 0.25 }} className="mt-8">
          {step === 0 && (
            <div className="card grid gap-5 p-6 sm:grid-cols-2 sm:p-8">
              <label className="grid gap-1.5 sm:col-span-2"><span className="label">Analysis name</span><input className="input" placeholder="e.g. Thirumazhisai Q4 review" value={name} onChange={(e) => setName(e.target.value)} /></label>
              <label className="grid gap-1.5 sm:col-span-2"><span className="label">Subject land (name or area)</span><input className="input" placeholder="e.g. Thirumazhisai plot near Karanai" value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
              <label className="grid gap-1.5"><span className="label">Coordinates (lat, lon)</span>
                <div className="relative"><MapPin size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" /><input className="input !pl-10" placeholder="13.0416, 80.0393" value={coords} onChange={(e) => { setCoords(e.target.value); setNearby(null) }} /></div>
                <span className={clsx('text-xs', coords && !ll ? 'text-bad' : 'text-muted')}>{coords && !ll ? 'Could not read that. Paste decimals (13.0416, 80.0393) or Google Maps degrees' : ll ? `Parsed ${ll[0]}, ${ll[1]}` : 'Paste them from Google Maps'}</span>
              </label>
              <label className="grid gap-1.5"><span className="label">Radius · {radius} km</span>
                <input type="range" min={1} max={30} value={radius} onChange={(e) => { setRadius(+e.target.value); setNearby(null) }} className="mt-3 accent-[rgb(var(--brand))]" />
              </label>
              <AutoSwitch on={auto} onChange={setAutoSel} />
              <label className="flex cursor-pointer items-start gap-3 rounded-2xl border border-line bg-card/50 p-4 sm:col-span-2">
                <input type="checkbox" className="mt-1 h-4 w-4 accent-[rgb(var(--brand))]" checked={withSubject} onChange={(e) => setWithSubject(e.target.checked)} />
                <span><span className="text-sm font-semibold">Also pull ECs for the subject land</span><span className="block text-xs text-muted">Adds it as a row you can give survey numbers to. It stays out of the Excel unless you turn that on in Settings.</span></span>
              </label>
            </div>
          )}

          {step === 1 && (
            <div className="grid gap-6">
              <AutoSwitch on={auto} onChange={setAutoSel} />
              <div className="grid gap-6 lg:grid-cols-[1.25fr_1fr]">
                <div className="grid gap-6">
                  <div className="card p-6">
                    <p className="label mb-3">{auto ? 'Add one more layout' : 'Add a layout'}</p>
                    <div className="relative">
                      <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
                      <input className="input !pl-10" placeholder="Layout name" value={typed} onChange={(e) => setTyped(e.target.value)}
                        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addTyped() } }} />
                    </div>
                    {!auto && (
                      <div className="mt-3 grid gap-3 sm:grid-cols-2">
                        <label className="grid gap-1.5"><span className="label">Coordinates (lat, lon)</span>
                          <div className="relative"><MapPin size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
                            <input className="input !pl-10" placeholder="12.7534, 80.1837" value={mCoords} onChange={(e) => setMCoords(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addTyped() } }} /></div>
                          <span className={clsx('text-xs', mCoords && !manual ? 'text-bad' : 'text-muted')}>{mCoords && !manual ? 'Could not read that' : manual ? `Parsed ${manual[0]}, ${manual[1]}` : 'Optional, but gives the distance and picks the right match'}</span>
                        </label>
                        <label className="grid gap-1.5"><span className="label">Village (optional)</span>
                          <input className="input" placeholder="e.g. Thaiyur B" value={mVillage} onChange={(e) => setMVillage(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addTyped() } }} /></label>
                      </div>
                    )}
                    <button className="btn btn-primary btn-sm mt-3" disabled={!typed.trim()} onClick={addTyped}><Plus size={13} /> Add layout</button>
                    {noRera && <p className="mt-2 text-xs text-muted">TNRERA suggestions appear after the first sync (Data page), or automatically on your first run.</p>}
                    <AnimatePresence>
                      {search.data && search.data.length > 0 && typed && (
                        <motion.ul initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} className="mt-3 divide-y divide-line/60 overflow-hidden rounded-2xl border border-line">
                          {search.data.map((r) => (
                            <li key={r.reg_no}>
                              <button className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-brand/5" onClick={() => { add(fromRera(r)); setTyped('') }}>
                                <span className="min-w-0"><span className="block truncate text-sm font-semibold">{r.project_name}</span><span className="block truncate text-xs text-muted">{r.developer} · {r.village || r.district} · {r.plots ?? '?'} plots</span></span>
                                <Plus size={16} className="shrink-0 text-brand" />
                              </button>
                            </li>
                          ))}
                        </motion.ul>
                      )}
                    </AnimatePresence>
                  </div>

                  <div className="card p-6">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <p className="label">Nearby layouts</p>
                      <div className="flex gap-2">
                        <button className="btn btn-ghost btn-sm" disabled={!ll || noRera || findNearby.isPending} onClick={() => findNearby.mutate(auto)} title={!ll ? 'Enter coordinates first' : ''}>
                          {findNearby.isPending ? <Spinner /> : <MapPin size={13} />} {nearby ? 'Refresh' : 'Find'} within {radius} km
                        </button>
                        <button className="btn btn-ghost btn-sm" disabled={(!subject && !ll) || !meta?.env.gemini || askGemini.isPending} onClick={() => askGemini.mutate()} title={!meta?.env.gemini ? 'No GEMINI_API_KEY' : ''}>
                          {askGemini.isPending ? <Spinner /> : <Sparkles size={13} />} Ask Gemini
                        </button>
                      </div>
                    </div>
                    {!ll && <p className="mt-3 text-sm text-muted">Enter the subject’s coordinates on the first step to see layouts around it.</p>}
                    {findNearby.isPending && <p className="mt-3 flex items-center gap-2 text-sm text-muted"><Spinner /> Looking for layouts within {radius} km…</p>}
                    {nearby && (
                      <div className="mt-4">
                        {nearby.length === 0 ? <p className="text-sm text-muted">No TNRERA layouts with coordinates inside this radius.</p> : (
                          <>
                            <p className="mb-2 text-xs text-muted">
                              {auto ? <>Ticked for you by Settings: {ruleNote}. Tick or untick freely.</> : 'Tick any you want to include.'}
                              {' '}<strong className="text-ink">{nearby.filter(picked).length} ticked</strong> of {nearby.length}.
                            </p>
                            <ul className="max-h-72 divide-y divide-line/60 overflow-y-auto rounded-2xl border border-line">
                              {nearby.map((r) => (
                                <li key={r.reg_no}>
                                  <label className="flex cursor-pointer items-center gap-3 px-4 py-2.5 hover:bg-brand/5">
                                    <input type="checkbox" className="h-4 w-4 accent-[rgb(var(--brand))]" checked={picked(r)} onChange={(e) => toggle(r, e.target.checked)} />
                                    <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{r.project_name || r.reg_no}</span><span className="block truncate text-xs text-muted">{r.village || '—'} · {r.plots ?? '?'} plots · registered {r.reg_date ? r.reg_date.slice(0, 7) : '?'}</span></span>
                                    <span className="font-mono text-xs text-muted">{r.distance_km} km</span>
                                    <LocationLink lat={r.lat} lon={r.lon} name={r.project_name || r.reg_no} children="Map" />
                                  </label>
                                </li>
                              ))}
                            </ul>
                          </>
                        )}
                      </div>
                    )}
                    {gem && (
                      <ul className="mt-4 flex flex-wrap gap-2">
                        {gem.map((g) => (
                          <li key={g.name}><button className="chip transition hover:border-brand hover:text-brand" onClick={() => add({ project_name: g.name, source: 'gemini', developer: g.developer ?? '', village: g.village ?? '' })}><Plus size={12} />{g.name}</button></li>
                        ))}
                        {gem.length === 0 && <p className="text-sm text-muted">Gemini found nothing it could source.</p>}
                      </ul>
                    )}
                  </div>
                </div>

                <div className="card h-fit p-6">
                  <p className="label mb-3">Selected · {layouts.length}</p>
                  {layouts.length === 0 && <p className="text-sm text-muted">{auto ? 'Nothing yet. Nearby layouts are added as soon as they are found.' : 'Nothing yet. Add layouts on the left.'}</p>}
                  {ll && layouts.some((l) => l.lat != null) && <NearbyMap className="mb-4" lead={{ lat: ll[0], lon: ll[1], name: subject || 'your land' }} leadWord="Your land"
                    points={layouts.map((l, i) => ({ id: l.rera_no || l.project_name, mark: letter(i), name: l.project_name, lat: l.lat ?? null, lon: l.lon ?? null }))} />}
                  <ul className="grid gap-2">
                    <AnimatePresence initial={false}>
                      {layouts.map((l, i) => (
                        <motion.li key={l.rera_no || l.project_name} layout initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, x: 20 }} className="flex items-center justify-between gap-2 rounded-xl border border-line bg-card/60 px-3.5 py-2.5">
                          <Mark>{letter(i)}</Mark>
                          <span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold">{l.project_name}</span>
                            <span className="block truncate text-xs text-muted">{l.source === 'rera' ? `TNRERA · ${l.village || ''}` : l.source === 'gemini' ? 'Gemini suggestion' : `Typed by you${l.lat != null && l.lon != null ? ` · ${l.lat.toFixed(4)}, ${l.lon.toFixed(4)}` : ''}`}</span></span>
                          {l.lat != null && <LocationLink lat={l.lat} lon={l.lon} name={l.project_name} children="Map" />}
                          <button aria-label={`Remove ${l.project_name}`} className="text-muted hover:text-bad" onClick={() => setLayouts((p) => p.filter((x) => x !== l))}><Trash2 size={15} /></button>
                        </motion.li>
                      ))}
                    </AnimatePresence>
                  </ul>
                </div>
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="card grid gap-6 p-6 sm:p-8">
              <div className="grid gap-4 sm:grid-cols-3">
                {[['Subject', subject || '—'], ['Coordinates', ll ? `${ll[0]}, ${ll[1]}` : '—'], ['Radius', `${radius} km`]].map(([k, v]) => (
                  <div key={k}><p className="label">{k}</p><p className="mt-1 truncate font-semibold">{v}</p></div>
                ))}
              </div>
              <div>
                <p className="label mb-2">{layouts.length + (withSubject ? 1 : 0)} layouts{auto && ll && nearby === null ? ' · nearby ones are added when you press Start' : ''}</p>
                <div className="flex flex-wrap gap-2">{withSubject && <span className="chip border-brand/40 bg-brand/10 text-brand">{subject || 'Subject'} · subject</span>}{layouts.map((l) => <span key={l.project_name} className="chip">{l.project_name}</span>)}</div>
              </div>
              <div className="rounded-2xl bg-brand/8 p-4 text-sm text-muted">
                Next, PlotWise matches each layout with TNRERA and Gemini, finds survey numbers and builds a search plan for you to review. <strong className="text-ink">Nothing is searched on TNREGINET until you press Run.</strong>
              </div>
            </div>
          )}
        </motion.div>
      </AnimatePresence>

      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <button className="btn btn-ghost" disabled={step === 0} onClick={() => setStep((s) => s - 1)}><ArrowLeft size={14} /> Back</button>
        <div className="flex flex-wrap items-center gap-3">
          {step < 2 && <button className="btn btn-ghost" disabled={!canNext} onClick={() => setStep((s) => s + 1)}>Next <ArrowRight size={14} /></button>}
          <button className="btn btn-primary !px-7" disabled={create.isPending || !canStart} title={!canStart ? (auto ? 'Enter coordinates, or add a layout' : 'Add at least one layout') : ''} onClick={() => create.mutate()}>
            {create.isPending ? <Spinner /> : <>Start <ArrowRight size={14} /></>}
          </button>
        </div>
      </div>
    </div>
  )
}

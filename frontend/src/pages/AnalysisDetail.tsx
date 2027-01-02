import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, BarChart3, Download, FileSpreadsheet, FileText, Globe, ListChecks, Map, Play, RefreshCw, Square, Table2, Trash2, Wand2 } from 'lucide-react'
import clsx from 'clsx'
import { api, type WebPrices } from '../lib/api'
import { inr, STATUS, surveyNo } from '../lib/format'
import { useAnalysis, useAnalysisStream, useCaptchas } from '../lib/hooks'
import { marksOf } from '../lib/map'
import { CaptchaCard } from '../components/Captcha'
import { LogPanel } from '../components/LogPanel'
import { MissingPeriods } from '../components/MissingPeriods'
import { ProblemList, problemSummary } from '../components/Problems'
import { StageStepper } from '../components/StageStepper'
import { ProgressBar, Spinner, StatusBadge, useToast } from '../components/ui'
import { PlanTab } from '../components/analysis/PlanTab'
import { FinalList } from '../components/analysis/FinalList'
import { EntriesTab } from '../components/analysis/EntriesTab'
import { ChartsTab } from '../components/analysis/ChartsTab'
import { WorkbookView } from '../components/WorkbookView'
import { WebPriceList } from '../components/leads/dialogs'

const TABS = [
  { id: 'progress', label: 'Progress', icon: ListChecks },
  { id: 'plan', label: 'Plan', icon: Map },
  { id: 'list', label: 'Final list', icon: Table2 },
  { id: 'entries', label: 'EC rows', icon: FileText },
  { id: 'charts', label: 'Charts', icon: BarChart3 },
  { id: 'excel', label: 'Excel', icon: FileSpreadsheet },
] as const
type Tab = (typeof TABS)[number]['id']

/** Excel 2 read in the browser (the same file the Excel button downloads). */
function ExcelTab({ id, hasData }: { id: string; hasData: boolean }) {
  const { data, isLoading, error } = useQuery({ queryKey: ['preview', id], queryFn: () => api.analysisPreview(id), enabled: hasData })
  if (!hasData) return <p className="text-sm text-muted">The Excel is built once the EC searches have produced data.</p>
  if (isLoading) return <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  if (error || !data) return <p className="text-sm text-bad">{(error as Error)?.message ?? 'Could not load the Excel preview'}</p>
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted">Exactly what the download contains. Sheets: the quarterly analysis, every EC row, and where each fact came from.</p>
        <a className="btn btn-primary btn-sm" href={api.exportUrl(id)} download><Download size={13} /> Download Excel</a></div>
      <WorkbookView data={data} />
    </div>
  )
}

export default function AnalysisDetail() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const { data: detail, error, isLoading } = useAnalysis(id)
  const { events, live, connected } = useAnalysisStream(id)
  const { data: caps = [] } = useCaptchas()
  const [params] = useSearchParams()
  const asked = TABS.find((t) => t.id === params.get('tab'))?.id ?? null  // a link can open one tab
  const [tab, setTab] = useState<Tab | null>(asked)

  const status = live?.status ?? detail?.analysis.status ?? 'draft'
  const defaultTab: Tab = status === 'plan_ready' ? 'plan' : status === 'review' || status === 'done' ? 'list' : 'progress'
  const [auto, setAuto] = useState(!asked)
  useEffect(() => { if (auto) setTab(defaultTab) }, [defaultTab, auto])
  const current = tab ?? defaultTab

  const refresh = () => qc.invalidateQueries({ queryKey: ['analysis', id] })
  const act = (fn: () => Promise<unknown>, ok: string) => ({
    mutationFn: fn,
    onSuccess: () => { toast(ok, 'ok'); refresh(); qc.invalidateQueries({ queryKey: ['analyses'] }) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const prepare = useMutation(act(() => api.prepare(id), 'Preparing layouts…'))
  const run = useMutation(act(() => api.run(id), 'Run started. CAPTCHAs will appear as searches reach them'))
  const startOver = useMutation(act(() => api.run(id, true), 'Searching everything again'))
  const websites = useMutation(act(() => api.refreshWebsites(id), 'Reading the websites again. It takes about a minute, no CAPTCHA needed'))
  const cancel = useMutation(act(() => api.cancel(id), 'Cancelling…'))
  const recompute = useMutation(act(() => api.recompute(id), 'Recomputed with your current settings'))
  const del = useMutation({ mutationFn: () => api.deleteAnalysis(id), onSuccess: () => { qc.invalidateQueries({ queryKey: ['analyses'] }); nav('/app/analyses') } })

  const mine = useMemo(() => caps.filter((c) => c.analysis_id === id), [caps, id])
  const lastMsg = events.length ? events[events.length - 1] : null

  if (isLoading) return <div className="grid h-60 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  if (error || !detail) return <div className="card p-10 text-center"><p className="display text-4xl">Not found</p><p className="mt-2 text-muted">{(error as Error)?.message}</p><Link to="/app/analyses" className="btn btn-primary mt-6">Back to analyses</Link></div>

  const a = { ...detail.analysis, ...(live ? { status: live.status, stage: live.stage, progress: live.progress, stage_progress: live.stage_progress, error: live.error } : {}) }
  const busy = a.status === 'preparing' || a.status === 'running'
  const hasData = detail.entries_count > 0
  const finished = a.status === 'review' || a.status === 'done'
  const progress = finished ? 1 : a.progress
  const pct = Math.round(progress * 100)
  const failed = detail.tasks.filter((t) => t.status === 'failed' || t.status === 'skipped').length
  const marks = marksOf(detail.layouts)
  const wrong = detail.layouts.map((l) => ({ id: l.id, mark: marks[l.id], name: l.project_name, problems: l.problems ?? [] }))
  const warn = problemSummary(wrong)
  const start = () => { if (!warn || confirm(`Before you type CAPTCHAs: ${warn}. Run anyway?`)) run.mutate() }
  const web = a.area_price && (a.area_price.n ?? 0) > 0 ? (a.area_price as WebPrices) : null

  return (
    <div className="grid gap-7">
      <div>
        <Link to="/app/analyses" className="mb-4 inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.2em] text-muted hover:text-brand"><ArrowLeft size={13} /> All analyses</Link>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="mb-3 flex items-center gap-3"><StatusBadge status={a.status} /><span className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-muted"><span className={clsx('h-1.5 w-1.5 rounded-full', connected ? 'bg-ok' : 'bg-muted/50')} />{connected ? 'live' : 'offline'}</span></div>
            <h1 className="display text-5xl leading-[0.95] sm:text-6xl">{a.name}</h1>
            <p className="mt-2 text-muted">{a.subject_name || 'No subject land'}{a.subject_lat != null && ` · ${a.subject_lat.toFixed(4)}, ${a.subject_lon?.toFixed(4)}`} · {a.radius_km} km · {detail.layouts.filter((l) => l.enabled).length} layouts</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {busy ? (
              <button className="btn btn-danger" onClick={() => cancel.mutate()} disabled={cancel.isPending}><Square size={13} /> Cancel</button>
            ) : (
              <>
                {a.status === 'plan_ready' && <button className="btn btn-primary" onClick={start} disabled={run.isPending}>{run.isPending ? <Spinner /> : <Play size={14} />} Run EC searches</button>}
                {(a.status === 'failed' || a.status === 'cancelled') && detail.tasks.length > 0 && <button className="btn btn-primary" onClick={start} disabled={run.isPending} title="Finished searches are kept">{run.isPending ? <Spinner /> : <Play size={14} />} Run again</button>}
                {(a.status === 'draft' || a.status === 'failed' || a.status === 'cancelled') && <button className={clsx('btn', detail.tasks.length > 0 ? 'btn-ghost' : 'btn-primary')} onClick={() => prepare.mutate()} disabled={prepare.isPending}>{prepare.isPending ? <Spinner /> : <Wand2 size={14} />} Prepare layouts</button>}
                {finished && failed > 0 && <button className="btn btn-primary" onClick={() => run.mutate()} disabled={run.isPending} title="Finished searches are kept"><RefreshCw size={13} /> Retry {failed} failed</button>}
                {finished && <button className="btn btn-ghost" onClick={() => confirm('Start over? Every EC is searched again, so every CAPTCHA has to be typed again.') && startOver.mutate()} disabled={startOver.isPending}><RefreshCw size={13} /> Start over</button>}
                {a.status !== 'draft' && a.status !== 'plan_ready' && !(a.status === 'failed' || a.status === 'cancelled') && <button className="btn btn-ghost" onClick={() => prepare.mutate()}><Wand2 size={13} /> Re-prepare</button>}
                {a.status === 'plan_ready' && <button className="btn btn-ghost" onClick={() => prepare.mutate()}><Wand2 size={13} /> Re-prepare</button>}
                {finished && <button className="btn btn-ghost" onClick={() => websites.mutate()} disabled={websites.isPending || detail.running} title="Prices, sizes and details from property websites. No CAPTCHA">{detail.running ? <Spinner /> : <Globe size={13} />} {detail.running ? 'Reading websites' : 'Refresh website prices'}</button>}
                {hasData && <button className="btn btn-ghost" onClick={() => recompute.mutate()} disabled={recompute.isPending} title="Apply current settings to the parsed ECs"><RefreshCw size={13} className={recompute.isPending ? 'animate-spin' : ''} /> Recompute</button>}
                {hasData && <a className="btn btn-primary" href={api.exportUrl(id)} download><Download size={14} /> Excel</a>}
                <button className="btn btn-ghost !px-3" aria-label="Delete analysis" onClick={() => confirm(`Delete “${a.name}” permanently?`) && del.mutate()}><Trash2 size={14} /></button>
              </>
            )}
          </div>
        </div>
      </div>

      <motion.section layout className="card overflow-hidden p-6 sm:p-7">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            <p className="label">Overall progress</p>
            <p className="mt-1 truncate text-sm text-muted">{a.error ? <span className="text-bad">{a.error}</span> : lastMsg ? lastMsg.message : STATUS[a.status]?.label}</p>
          </div>
          <p className="display text-6xl leading-none text-brand">{pct}<span className="text-3xl">%</span></p>
        </div>
        <ProgressBar value={progress} running={busy} height={14} />
        <div className="mt-7"><StageStepper stages={detail.stages} analysis={a} liveFrac={a.stage_progress} /></div>
        <AnimatePresence>
          {mine.length > 0 && (
            <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} className="overflow-hidden">
              <div className="mt-7 grid gap-5 rounded-2xl border border-warn/30 bg-warn/[0.07] p-5 md:grid-cols-[1fr_auto] md:items-center">
                <div><p className="font-semibold text-warn">{mine.length} CAPTCHA{mine.length > 1 ? 's' : ''} waiting for you</p><p className="mt-1 text-sm text-muted">The searches are paused at the portal's CAPTCHA step. Type each code; everything else is automatic.</p></div>
                <div className="w-full md:w-[290px]"><CaptchaCard item={mine[0]} /></div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.section>

      <ProblemList rows={wrong} onFix={() => { setAuto(false); setTab('plan') }} />
      {!busy && <MissingPeriods rows={detail.layouts.map((l) => ({ id: l.id, mark: marks[l.id], name: l.project_name, gaps: l.gaps ?? [] }))} />}

      {web && (
        <details className="card p-6">
          <summary className="cursor-pointer text-sm"><span className="label mr-3">Website prices</span>Plots around {(web.places ?? []).join(', ')} are advertised at about <strong>{inr(web.median)}</strong> per sqft ({web.n} adverts, {inr(web.low)} to {inr(web.high)})</summary>
          <div className="mt-4"><WebPriceList web={web} /></div>
        </details>
      )}

      <div>
        <div role="tablist" className="mb-6 flex gap-1 overflow-x-auto border-b border-line/70">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={current === t.id} onClick={() => { setAuto(false); setTab(t.id) }} className={clsx('relative flex shrink-0 items-center gap-2 px-4 py-3 font-mono text-[11px] uppercase tracking-[0.18em] transition', current === t.id ? 'text-brand' : 'text-muted hover:text-ink')}>
              <t.icon size={14} /> {t.label}
              {current === t.id && <motion.span layoutId="tabline" className="absolute inset-x-2 -bottom-px h-[3px] rounded-full bg-brand" />}
            </button>
          ))}
        </div>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={current} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>
            {current === 'progress' && (
              <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
                <div><p className="label mb-3">Activity</p><LogPanel events={events} className="!max-h-[420px]" /></div>
                <div>
                  <p className="label mb-3">EC searches</p>
                  {detail.tasks.length === 0 ? <p className="text-sm text-muted">Searches are created when you press Run.</p> : (
                    <ul className="grid gap-2">
                      {detail.tasks.map((t) => {
                        const l = detail.layouts.find((x) => x.id === t.layout_id)
                        const tone = { split: 'text-brand', done: 'text-ok', empty: 'text-muted', failed: 'text-bad', skipped: 'text-warn', captcha: 'text-warn', running: 'text-brand', pending: 'text-muted' }[t.status] ?? 'text-muted'
                        return (
                          <li key={t.id} className="card px-4 py-3">
                            <div className="flex items-center justify-between gap-3"><p className="truncate text-sm font-semibold">{l?.project_name}</p><span className={clsx('font-mono text-[10px] uppercase tracking-wider', tone)}>{t.status === 'captcha' ? 'needs CAPTCHA' : t.status === 'split' ? 'in parts' : t.status === 'empty' ? (t.message.startsWith('No portal data') ? 'no EC data' : 'no documents') : t.status}</span></div>
                            {t.part && <p className="text-xs font-semibold text-brand">{t.part}</p>}
                            <p className="truncate text-xs text-muted">{t.sro} · {t.items.map((i) => `${i.village} ${surveyNo(i)}`).slice(0, 3).join(', ')}{t.items.length > 3 ? '…' : ''}</p>
                            {t.start_date && <p className="mt-1 font-mono text-[11px] text-muted">EC period {t.start_date} → {t.end_date}</p>}
                            {t.message && t.status !== 'done' && <p className="mt-1 text-xs text-muted">{t.message}</p>}
                            {t.status === 'done' && <p className="mt-1 text-xs text-ok">{t.entry_count} EC entries</p>}
                          </li>
                        )
                      })}
                    </ul>
                  )}
                </div>
              </div>
            )}
            {current === 'plan' && <PlanTab detail={detail} />}
            {current === 'list' && <FinalList detail={detail} />}
            {current === 'entries' && <EntriesTab detail={detail} />}
            {current === 'charts' && <ChartsTab detail={detail} />}
            {current === 'excel' && <ExcelTab id={id} hasData={hasData} />}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  )
}

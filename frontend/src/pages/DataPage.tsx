import { useMutation, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { Check, Compass, Globe, Landmark, MapPinned, RefreshCw, Sparkles, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { api } from '../lib/api'
import { num } from '../lib/format'
import { useMeta } from '../lib/hooks'
import { Spinner, useToast } from '../components/ui'

function Status({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
  return (
    <span className={`chip ${ok ? '!border-ok/40 !bg-ok/10 text-ok' : '!border-warn/40 !bg-warn/10 text-warn'}`}>
      {ok ? <Check size={12} /> : <X size={12} />} {ok ? yes : no}
    </span>
  )
}

function Source({ icon, title, children, action }: { icon: ReactNode; title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="card flex flex-col gap-4 p-6">
      <div className="flex items-center gap-3"><span className="grid h-11 w-11 place-items-center rounded-2xl bg-brand/10 text-brand">{icon}</span><h2 className="text-lg font-semibold">{title}</h2></div>
      <div className="flex-1 text-sm text-muted">{children}</div>
      {action}
    </motion.div>
  )
}

export default function DataPage() {
  const { data: meta } = useMeta()
  const qc = useQueryClient()
  const toast = useToast()
  const sync = useMutation({
    mutationFn: (k: 'rera' | 'geo') => api.startSync(k),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['meta'] }); toast('Sync started', 'ok') },
    onError: (e: Error) => toast(e.message, 'warn'),
  })
  if (!meta) return <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  const { counts, sync: s, env } = meta

  const syncBtn = (k: 'rera' | 'geo', label: string) => (
    <div className="grid gap-2">
      <button className="btn btn-primary btn-sm w-fit" disabled={s[k].running || sync.isPending} onClick={() => sync.mutate(k)}>
        {s[k].running ? <Spinner /> : <RefreshCw size={13} />} {s[k].running ? 'Syncing…' : label}
      </button>
      {s[k].running && <p className="font-mono text-[11px] text-brand">{s[k].message}</p>}
      {s[k].error && <p className="text-xs text-bad">{s[k].error}</p>}
      {!s[k].running && s[k].updated && <p className="text-xs text-muted">Last sync {new Date(s[k].updated!).toLocaleString('en-IN')}</p>}
    </div>
  )

  return (
    <div>
      <p className="label mb-2">Sources</p>
      <h1 className="display text-5xl sm:text-6xl">Data <em className="text-brand">sources</em></h1>
      <p className="mt-3 max-w-2xl text-muted">PlotWise caches two public lists locally so lookups are instant. They refresh on demand and are also fetched automatically the first time you prepare an analysis.</p>
      <div className="mt-8 grid gap-5 md:grid-cols-2">
        <Source icon={<Landmark size={22} />} title="TNRERA registered layouts" action={syncBtn('rera', 'Sync TNRERA')}>
          <p className="display text-5xl text-ink">{num(counts.rera)}</p>
          <p className="mt-1">layouts cached: promoter, plot count, survey numbers, village and site coordinates. Used for name matching and radius search.</p>
        </Source>
        <Source icon={<MapPinned size={22} />} title="Registration geography" action={syncBtn('geo', 'Sync TNREGINET villages')}>
          <p className="display text-5xl text-ink">{num(counts.geo)}</p>
          <p className="mt-1">villages across every zone, district and SRO, used to turn a village name into the right EC search.</p>
        </Source>
        <Source icon={<Globe size={22} />} title="Web search (real-estate sites)">
          <div className="flex flex-wrap gap-2">
            <Status ok={env.web_providers.length > 0} yes={`${env.web_active || env.web_providers[0]} ready`} no="No search key in .env" />
          </div>
          <p className="mt-3">Searches verified.realestate (the RERA registry mirror), MagicBricks, 99acres and others for each layout, reads the best pages, and asks Gemini to extract <strong>total plots, launch date, survey numbers, area and prices</strong>. Every value keeps its page link. Add <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">JINA_API_KEY</code> to <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">.env</code> (Tavily, Serper or Brave also work).</p>
        </Source>
        <Source icon={<Sparkles size={22} />} title="Gemini">
          <div className="flex flex-wrap gap-2"><Status ok={env.gemini} yes="API key found" no="No GEMINI_API_KEY" /><Status ok={env.gemini_grounding === 'ok'} yes="Google Search grounding available" no="Google Search quota used up (not needed: web search above reads the pages)" /></div>
          <p className="mt-3">Looks up layout details with Google Search sources, suggests nearby layouts and transliterates Tamil names. Numbers in the final list come from the EC, never from Gemini.</p>
        </Source>
        <Source icon={<Compass size={22} />} title="TNGIS survey lookup">
          <div className="flex flex-wrap gap-2"><Status ok={env.tngis_credentials} yes="Credentials in .env" no="No credentials" /><Status ok={env.tngis_calibrated} yes="Flow recorded" no="Needs one-time recording" /></div>
          <p className="mt-3">TNGIS has no public parcel API. Run <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">python -m app.tools.tngis_probe</code> once, sign in yourself and click a survey parcel; the recorded calls (never passwords) let the adapter be finished. Until then survey numbers come from TNRERA, Gemini or you.</p>
        </Source>
      </div>
    </div>
  )
}

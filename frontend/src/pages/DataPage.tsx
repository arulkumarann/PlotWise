import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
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

const KEY_STATE = {
  in_use: ['In use now', 'text-ok'], ready: ['Waiting its turn', 'text-muted'], used_up: ['Used up', 'text-bad'], refused: ['Not accepted', 'text-bad'],
} as const

/** The Jina keys in the order they are used, with the tokens left on each. Only names are shown, never a key. */
function JinaKeys() {
  const qc = useQueryClient()
  const toast = useToast()
  const { data: keys } = useQuery({ queryKey: ['jina-keys'], queryFn: api.jinaKeys, refetchInterval: 30_000 })
  const check = useMutation({
    mutationFn: api.checkJinaKeys,
    onSuccess: (rows) => { qc.setQueryData(['jina-keys'], rows); qc.invalidateQueries({ queryKey: ['leads-summary'] }); toast('Tokens checked', 'ok') },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  if (!keys || keys.length === 0) return null
  const at = Math.max(...keys.map((k) => k.checked_at ?? 0))
  return (
    <div className="mt-4 rounded-2xl border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="label">Jina keys, used in this order</p>
        <button className="btn btn-ghost btn-sm" onClick={() => check.mutate()} disabled={check.isPending}>{check.isPending ? <Spinner /> : <RefreshCw size={12} />} Check tokens</button>
      </div>
      <ul className="mt-2 divide-y divide-line">
        {keys.map((k) => (
          <li key={k.name} className="flex flex-wrap items-baseline justify-between gap-x-4 py-2">
            <span className="font-mono text-xs text-ink">{k.name}</span>
            <span className="text-xs"><strong className="font-mono text-ink">{k.left == null ? 'not known yet' : `${num(Math.max(0, k.left))} tokens left`}</strong> · <span className={KEY_STATE[k.state][1]}>{KEY_STATE[k.state][0]}</span></span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs">The next key is used only when the one before it is used up.{at > 0 ? ` Checked ${new Date(at * 1000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}.` : ''}</p>
    </div>
  )
}

const SEARCHES: Record<string, string> = { jina: 'Jina', own: 'our own search', tavily: 'Tavily', serper: 'Serper', brave: 'Brave' }

/** Our own search (SearXNG finds, Crawl4AI opens the pages): is it on the server, and does it answer? */
function OwnSearchBox() {
  const qc = useQueryClient()
  const toast = useToast()
  const { data: s } = useQuery({ queryKey: ['own-search'], queryFn: api.ownSearch, refetchInterval: 30_000 })
  const check = useMutation({
    mutationFn: api.checkOwnSearch,
    onSuccess: (r) => {
      qc.setQueryData(['own-search'], r.status)
      toast(r.error ? `It did not work: ${r.error}` : `It works: ${r.results} results in ${r.seconds} s`, r.error ? 'bad' : 'ok')
    },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  if (!s) return null
  const state = !s.installed ? 'Not installed on the server' : s.error ? s.error : s.running ? 'Running now' : 'Ready, starts when it is needed'
  return (
    <div className="mt-4 rounded-2xl border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="label">Our own search: SearXNG + Crawl4AI</p>
        {s.installed && <button className="btn btn-ghost btn-sm" onClick={() => check.mutate()} disabled={check.isPending}>{check.isPending ? <Spinner /> : <RefreshCw size={12} />} Test it</button>}
      </div>
      <p className="mt-2 text-xs"><span className={!s.installed ? 'text-muted' : s.error ? 'text-bad' : 'text-ok'}>{state}</span>. Free, no key. It is slower than Jina, and some sites do not let it open their pages.</p>
    </div>
  )
}

export default function DataPage() {
  const { data: meta } = useMeta()
  const qc = useQueryClient()
  const toast = useToast()
  const sync = useMutation({
    mutationFn: (k: 'rera' | 'geo' | 'cmda') => api.startSync(k),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['meta'] }); toast('Sync started', 'ok') },
    onError: (e: Error) => toast(e.message, 'warn'),
  })
  if (!meta) return <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  const { counts, sync: s, env } = meta
  const [main = '', backup = ''] = env.web_active.split('+')

  const syncBtn = (k: 'rera' | 'geo' | 'cmda', label: string) => (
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
        <Source icon={<Landmark size={22} />} title="CMDA approved layouts" action={syncBtn('cmda', 'Read CMDA')}>
          <p className="display text-5xl text-ink">{num(counts.cmda)}</p>
          <p className="mt-1">layouts approved by CMDA (Chennai and around) since 2020, read from its plans. <strong>{num(counts.other)}</strong> of them are not in TNRERA. The websites named <strong>{num(counts.web)}</strong> more layouts that are not in TNRERA.</p>
          {counts.cmda_left > 0 && <p className="mt-2 text-xs">{num(counts.cmda_left)} plans are still to be read. This goes on by itself.</p>}
        </Source>
        <Source icon={<MapPinned size={22} />} title="Registration geography" action={syncBtn('geo', 'Sync TNREGINET villages')}>
          <p className="display text-5xl text-ink">{num(counts.geo)}</p>
          <p className="mt-1">villages across every zone, district and SRO, used to turn a village name into the right EC search.</p>
        </Source>
        <Source icon={<Globe size={22} />} title="Web search (real-estate sites)">
          <div className="flex flex-wrap gap-2">
            <Status ok={env.web_providers.length > 0} yes={`Main: ${SEARCHES[main] ?? main}`} no="No search key in .env" />
            {backup && <Status ok yes={`Backup: ${SEARCHES[backup] ?? backup}`} no="" />}
          </div>
          <p className="mt-3">Searches verified.realestate (the RERA registry mirror), MagicBricks, 99acres and others for each layout, reads the best pages, and asks Gemini to extract <strong>total plots, launch date, survey numbers, area and prices</strong>. Every value keeps its page link. Add <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">JINA_API_KEY_1</code>, <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">JINA_API_KEY_2</code> and so on to <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">.env</code> (Tavily, Serper or Brave also work).</p>
          <JinaKeys />
          <OwnSearchBox />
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

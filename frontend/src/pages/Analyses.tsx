import { Link } from 'react-router-dom'
import { motion } from 'framer-motion'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, KeyRound, Layers, Plus, Trash2 } from 'lucide-react'
import { api } from '../lib/api'
import { ago } from '../lib/format'
import { useAnalyses } from '../lib/hooks'
import { Empty, ProgressBar, Spinner, StatusBadge, useToast } from '../components/ui'

export default function Analyses() {
  const { data, isLoading, error } = useAnalyses()
  const qc = useQueryClient()
  const toast = useToast()
  const del = useMutation({
    mutationFn: api.deleteAnalysis,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['analyses'] }); toast('Analysis deleted', 'ok') },
    onError: (e: Error) => toast(e.message, 'bad'),
  })

  return (
    <div>
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="label mb-2">Workspace</p>
          <h1 className="display text-5xl sm:text-6xl">Your <em className="text-brand">analyses</em></h1>
        </div>
        <Link to="/app/new" className="btn btn-primary"><Plus size={15} /> New analysis</Link>
      </div>

      {isLoading && <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>}
      {error && <Empty icon={<Layers />} title="Cannot reach the server">{(error as Error).message}. Start the backend and refresh.</Empty>}
      {data && data.length === 0 && (
        <Empty icon={<Layers size={26} />} title="No analyses yet">
          Create one with a subject land and the layouts around it. <Link to="/app/new" className="font-semibold text-brand underline">Start the first analysis</Link>.
        </Empty>
      )}
      <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        {data?.map((a, i) => (
          <motion.div key={a.id} layout initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05, duration: 0.45, ease: [0.22, 1, 0.36, 1] }}>
            <Link to={`/app/a/${a.id}`} className="card group block p-6 transition duration-300 hover:-translate-y-1 hover:border-brand/40">
              <div className="flex items-start justify-between gap-3">
                <StatusBadge status={a.status} />
                <ArrowUpRight size={18} className="text-muted transition group-hover:text-brand" />
              </div>
              <h2 className="display mt-4 line-clamp-2 text-3xl leading-tight">{a.name}</h2>
              <p className="mt-1 truncate text-sm text-muted">{a.subject_name || 'No subject land'}</p>
              <div className="mt-5">
                <ProgressBar value={a.progress} running={a.status === 'running' || a.status === 'preparing'} />
                <div className="mt-2 flex justify-between font-mono text-[11px] text-muted">
                  <span>{a.layout_count} layouts · {a.entries_count} EC rows</span>
                  <span>{Math.round(a.progress * 100)}%</span>
                </div>
              </div>
              <div className="mt-5 flex items-center justify-between text-xs text-muted">
                <span>{ago(a.created_at)}</span>
                {(a.pending_captchas ?? 0) > 0 && <span className="chip !border-warn/40 !bg-warn/10 text-warn"><KeyRound size={12} /> {a.pending_captchas} CAPTCHA</span>}
                <button
                  className="rounded-full p-2 text-muted transition hover:bg-bad/10 hover:text-bad"
                  aria-label={`Delete ${a.name}`}
                  onClick={(e) => { e.preventDefault(); if (confirm(`Delete “${a.name}” and all its data?`)) del.mutate(a.id) }}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            </Link>
          </motion.div>
        ))}
      </div>
    </div>
  )
}

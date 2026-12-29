import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { RotateCcw, Save } from 'lucide-react'
import { api, type SettingSpec } from '../lib/api'
import { inr } from '../lib/format'
import { Spinner, useToast } from '../components/ui'

export function SettingField({ spec, value, onChange }: { spec: SettingSpec; value: unknown; onChange: (v: unknown) => void }) {
  if (spec.type === 'bool')
    return (
      <button type="button" role="switch" aria-checked={!!value} onClick={() => onChange(!value)} className={`relative h-7 w-12 rounded-full transition ${value ? 'bg-brand' : 'bg-line'}`}>
        <motion.span layout className="absolute top-1 h-5 w-5 rounded-full bg-white shadow" style={{ left: value ? 24 : 4 }} transition={{ type: 'spring', stiffness: 500, damping: 32 }} />
      </button>
    )
  if (spec.type === 'select')
    return <select className="input" value={String(value)} onChange={(e) => onChange(e.target.value)}>{spec.options!.map((o) => <option key={o} value={o}>{o}</option>)}</select>
  if (spec.type === 'number')
    return <input className="input" type="number" min={spec.min} max={spec.max} value={Number(value)} onChange={(e) => onChange(e.target.value === '' ? spec.default : Number(e.target.value))} />
  return <input className="input" value={String(value ?? '')} onChange={(e) => onChange(e.target.value)} />
}

/** Subham's own example, worked out with the numbers on this page, so a change can be checked before it is saved. */
function ProfitExample({ v }: { v: Record<string, unknown> }) {
  const n = (k: string) => Number(v[`leads.${k}`])
  const land = 2e7 / n('saleable_per_acre')
  const cost = land + n('dev_cost')
  if (!Number.isFinite(cost)) return null
  return (
    <p className="mb-6 rounded-2xl border border-brand/25 bg-brand/[0.05] p-4 text-sm">
      <strong>Example:</strong> land at ₹2 Cr per acre costs {inr(Math.round(land))} per sqft of plot. With {inr(n('dev_cost'))} development the total is <strong>{inr(Math.round(cost))}</strong>.
      Sold at {inr(Math.round(cost * (1 + n('profit_best') / 100)))} or more it is Best, from {inr(Math.round(cost * (1 + n('profit_economical') / 100)))} Economical, from {inr(Math.round(cost * (1 + n('profit_average') / 100)))} Average, below that Not feasible.
    </p>
  )
}

export default function SettingsPage() {
  const qc = useQueryClient()
  const toast = useToast()
  const { data } = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const [draft, setDraft] = useState<Record<string, unknown>>({})
  useEffect(() => { if (data) setDraft(data.values) }, [data])

  const dirty = useMemo(() => !!data && Object.keys(draft).some((k) => draft[k] !== data.values[k]), [draft, data])
  const groups = useMemo(() => {
    const g = new Map<string, SettingSpec[]>()
    data?.schema.forEach((s) => g.set(s.group, [...(g.get(s.group) ?? []), s]))
    return [...g.entries()].sort((a, b) => Number(b[0] === 'Profit rule') - Number(a[0] === 'Profit rule')) // the numbers changed most come first
  }, [data])

  const done = (r: Awaited<ReturnType<typeof api.saveSettings>>) => { qc.setQueryData(['settings'], r); ['leads', 'lead', 'leads-summary', 'leads-sheet'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })) }
  const save = useMutation({
    mutationFn: () => api.saveSettings(draft),
    onSuccess: (r) => { done(r); toast(r.rechecked ? `Settings saved. ${r.rechecked} analysed lead${r.rechecked === 1 ? '' : 's'} classed again` : 'Settings saved', 'ok') },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const reset = useMutation({
    mutationFn: api.resetSettings,
    onSuccess: (r) => { done(r); toast('Back to defaults', 'ok') },
  })

  if (!data) return <div className="grid h-40 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  return (
    <div className="mx-auto max-w-4xl pb-24">
      <p className="label mb-2">Configuration</p>
      <h1 className="display text-5xl sm:text-6xl"><em className="text-brand">Settings</em></h1>
      <p className="mt-3 max-w-2xl text-muted">These apply to every analysis. Secrets (Gemini key, TNGIS login) live in <code className="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-xs">.env</code>, never here.</p>

      <div className="mt-8 grid gap-6">
        {groups.map(([group, specs], gi) => (
          <motion.section key={group} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: gi * 0.05 }} className="card p-6 sm:p-7">
            <h2 className="label mb-5 !text-brand">{group}</h2>
            {group === 'Profit rule' && <ProfitExample v={draft} />}
            <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
              {specs.map((s) => (
                <div key={s.key} className={s.type === 'bool' ? 'flex items-start justify-between gap-4 sm:col-span-1' : 'grid gap-1.5'}>
                  <div className="min-w-0">
                    <span className="text-sm font-semibold">{s.label}</span>
                    {s.help && <span className="mt-0.5 block text-xs leading-snug text-muted">{s.help}</span>}
                  </div>
                  <div className={s.type === 'bool' ? 'shrink-0 pt-0.5' : ''}>
                    <SettingField spec={s} value={draft[s.key]} onChange={(v) => setDraft((d) => ({ ...d, [s.key]: v }))} />
                  </div>
                </div>
              ))}
            </div>
          </motion.section>
        ))}
      </div>

      <motion.div initial={false} animate={{ y: dirty ? 0 : 90, opacity: dirty ? 1 : 0 }} className="fixed inset-x-0 bottom-20 z-40 mx-auto flex w-fit items-center gap-3 rounded-full border border-line bg-card px-4 py-2.5 shadow-soft md:bottom-6">
        <span className="text-sm">Unsaved changes</span>
        <button className="btn btn-ghost btn-sm" onClick={() => setDraft(data.values)}>Discard</button>
        <button className="btn btn-primary btn-sm" disabled={save.isPending} onClick={() => save.mutate()}>{save.isPending ? <Spinner /> : <Save size={13} />} Save</button>
      </motion.div>
      <button className="btn btn-ghost btn-sm mt-8" onClick={() => confirm('Reset every setting to its default?') && reset.mutate()}><RotateCcw size={13} /> Reset to defaults</button>
    </div>
  )
}

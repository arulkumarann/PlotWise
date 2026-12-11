import { motion } from 'framer-motion'
import { AlertTriangle, Check, Circle } from 'lucide-react'
import clsx from 'clsx'
import type { Analysis, StageDef } from '../lib/api'
import { stageStates, type StageState } from '../lib/format'
import { ProgressBar, Spinner } from './ui'

const BLURB: Record<string, string> = {
  layouts: 'Match TNRERA, Gemini',
  surveys: 'TNGIS / TNRERA / Gemini',
  plan: 'SRO · village · surveys',
  ec_fetch: 'TNREGINET + CAPTCHA',
  parse: 'Read the EC PDFs',
  enrich: 'Names → English',
  analyze: 'Quarterly absorption',
  export: 'Build the workbook',
}

function Node({ state }: { state: StageState }) {
  const base = 'relative z-10 grid h-9 w-9 shrink-0 place-items-center rounded-full border-2 transition-colors duration-300'
  if (state === 'done')
    return (
      <motion.span initial={{ scale: 0.6 }} animate={{ scale: 1 }} className={clsx(base, 'border-brand bg-brand text-white')}>
        <Check size={17} strokeWidth={3} />
      </motion.span>
    )
  if (state === 'active')
    return (
      <span className={clsx(base, 'animate-pulseRing border-brand bg-card text-brand')}>
        <Spinner />
      </span>
    )
  if (state === 'failed')
    return (
      <span className={clsx(base, 'border-bad bg-bad/10 text-bad')}>
        <AlertTriangle size={16} />
      </span>
    )
  return (
    <span className={clsx(base, 'border-line bg-card text-muted')}>
      <Circle size={9} />
    </span>
  )
}

export function StageStepper({ stages, analysis, liveFrac }: { stages: StageDef[]; analysis: Analysis; liveFrac?: number }) {
  const keys = stages.map((s) => s.key)
  const states = stageStates(analysis, keys)
  const frac = liveFrac ?? analysis.stage_progress
  return (
    <ol className="grid gap-4 sm:grid-cols-4 lg:grid-cols-8">
      {stages.map((s, i) => {
        const st = states[s.key]
        const next = states[keys[i + 1]]
        return (
          <li key={s.key} className="relative flex gap-3 sm:block">
            <div className="flex items-center sm:mb-3">
              <Node state={st} />
              {i < stages.length - 1 && (
                <span className="relative ml-1 hidden h-[3px] flex-1 overflow-hidden rounded-full bg-line sm:block">
                  <motion.span
                    className="absolute inset-y-0 left-0 bg-brand"
                    initial={false}
                    animate={{ width: st === 'done' ? (next === 'done' || next === 'active' || next === 'failed' ? '100%' : '100%') : st === 'active' ? `${Math.round(frac * 100)}%` : '0%' }}
                    transition={{ type: 'spring', stiffness: 80, damping: 18 }}
                  />
                </span>
              )}
            </div>
            <div className="min-w-0">
              <p className={clsx('font-mono text-[10px] uppercase tracking-[0.16em]', st === 'pending' ? 'text-muted' : 'text-brand')}>{String(i + 1).padStart(2, '0')}</p>
              <p className={clsx('text-sm font-semibold', st === 'pending' && 'text-muted')}>{s.label}</p>
              <p className="text-[11px] leading-tight text-muted">{BLURB[s.key]}</p>
              {st === 'active' && (
                <div className="mt-2 flex items-center gap-2">
                  <ProgressBar value={frac} running height={5} className="max-w-[90px]" />
                  <span className="font-mono text-[10px] text-brand">{Math.round(frac * 100)}%</span>
                </div>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

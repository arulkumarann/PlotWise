import { useEffect, useRef } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import clsx from 'clsx'
import type { LogEvent } from '../lib/api'

const TONE: Record<string, string> = {
  info: 'text-muted',
  ok: 'text-ok',
  warn: 'text-warn',
  error: 'text-bad',
}
const DOT: Record<string, string> = { info: 'bg-muted/50', ok: 'bg-ok', warn: 'bg-warn', error: 'bg-bad' }

export function LogPanel({ events, className }: { events: LogEvent[]; className?: string }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = box.current
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 140) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [events.length])
  return (
    <div ref={box} className={clsx('max-h-72 overflow-y-auto rounded-2xl border border-line/70 bg-ink/[0.04] p-3 font-mono text-[12px] leading-relaxed', className)}>
      {events.length === 0 && <p className="text-muted">Waiting for activity…</p>}
      <AnimatePresence initial={false}>
        {events.map((e) => (
          <motion.div key={e.id} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} className={clsx('flex gap-2 py-[2px]', TONE[e.level])}>
            <span className={clsx('mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full', DOT[e.level])} />
            <span className="shrink-0 text-muted/70">{new Date(e.ts + 'Z').toLocaleTimeString('en-IN', { hour12: false })}</span>
            <span className="min-w-0 break-words">{e.message}</span>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  )
}

import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { AnimatePresence, motion, useInView } from 'framer-motion'
import { useRef } from 'react'
import { AlertTriangle, CheckCircle2, Download, Loader2, Moon, Share, Sun, X } from 'lucide-react'
import clsx from 'clsx'
import { STATUS } from '../lib/format'
import { useTheme } from '../lib/theme'
import { useInstall } from '../lib/pwa'

export function Logo({ size = 34, text = true }: { size?: number; text?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden>
        <defs>
          <linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#2f5bff" />
            <stop offset="1" stopColor="#7c9bff" />
          </linearGradient>
        </defs>
        <rect width="64" height="64" rx="16" fill="url(#lg)" />
        <rect x="14" y="14" width="16" height="16" rx="4" fill="#fff" />
        <rect x="34" y="14" width="16" height="16" rx="4" fill="#fff" opacity=".55" />
        <rect x="14" y="34" width="16" height="16" rx="4" fill="#fff" opacity=".55" />
        <rect x="34" y="34" width="16" height="16" rx="4" fill="#ffd166" />
      </svg>
      {text && (
        <span className="display text-[26px] leading-none">
          Plot<em className="text-brand">Wise</em>
        </span>
      )}
    </span>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status] ?? { label: status, tone: 'muted' as const }
  const tone = {
    muted: 'bg-muted/10 text-muted border-muted/25',
    brand: 'bg-brand/10 text-brand border-brand/30',
    ok: 'bg-ok/10 text-ok border-ok/30',
    warn: 'bg-warn/10 text-warn border-warn/30',
    bad: 'bg-bad/10 text-bad border-bad/30',
  }[s.tone]
  const live = status === 'preparing' || status === 'running'
  return (
    <span className={clsx('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.16em]', tone)}>
      {live && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
      {s.label}
    </span>
  )
}

export function ProgressBar({ value, running = false, className, height = 10 }: { value: number; running?: boolean; className?: string; height?: number }) {
  const v = Math.max(0, Math.min(1, value))
  return (
    <div
      className={clsx('relative w-full overflow-hidden rounded-full bg-brand/10', className)}
      style={{ height }}
      role="progressbar"
      aria-valuenow={Math.round(v * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <motion.div
        className="relative h-full rounded-full bg-gradient-to-r from-brand to-[#8aa4ff]"
        initial={false}
        animate={{ width: `${v * 100}%` }}
        transition={{ type: 'spring', stiffness: 90, damping: 20 }}
      >
        {running && <span className="shimmer-bar absolute inset-0 animate-shimmer rounded-full" />}
      </motion.div>
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx('animate-spin', className)} size={16} />
}

export function Reveal({ children, delay = 0, className }: { children: ReactNode; delay?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const inView = useInView(ref, { once: true, margin: '-60px' })
  return (
    <motion.div
      ref={ref}
      className={className}
      initial={{ opacity: 0, y: 24 }}
      animate={inView ? { opacity: 1, y: 0 } : {}}
      transition={{ duration: 0.6, delay, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.div>
  )
}

export function ThemeToggle() {
  const { theme, toggle } = useTheme()
  return (
    <button onClick={toggle} aria-label="Toggle dark mode" className="grid h-10 w-10 place-items-center rounded-full border border-line bg-card/70 text-ink transition hover:border-brand/50">
      <AnimatePresence mode="wait" initial={false}>
        <motion.span key={theme} initial={{ rotate: -80, opacity: 0, scale: 0.6 }} animate={{ rotate: 0, opacity: 1, scale: 1 }} exit={{ rotate: 80, opacity: 0, scale: 0.6 }} transition={{ duration: 0.2 }}>
          {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
        </motion.span>
      </AnimatePresence>
    </button>
  )
}

/** Install button: native prompt where supported, short how-to on iOS, hidden once installed. */
export function InstallButton({ className }: { className?: string }) {
  const { canInstall, ios, install } = useInstall()
  const [tip, setTip] = useState(false)
  const toast = useToast()
  if (!canInstall && !ios) return null
  return (
    <>
      <button
        className={clsx('btn btn-ghost btn-sm', className)}
        onClick={async () => {
          if (ios) return setTip(true)
          if (await install()) toast('PlotWise installed', 'ok')
        }}
      >
        <Download size={14} /> Install app
      </button>
      <AnimatePresence>
        {tip && (
          <motion.div className="fixed inset-0 z-[80] grid place-items-end bg-ink/40 p-4 backdrop-blur-sm sm:place-items-center" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setTip(false)}>
            <motion.div className="card w-full max-w-sm p-6" initial={{ y: 40, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 40, opacity: 0 }} onClick={(e) => e.stopPropagation()}>
              <p className="display text-2xl">Install on iPhone / iPad</p>
              <p className="mt-3 flex items-center gap-2 text-sm text-muted">Tap <Share size={16} className="text-brand" /> Share, then “Add to Home Screen”.</p>
              <button className="btn btn-primary mt-5 w-full" onClick={() => setTip(false)}>Got it</button>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}

// ---------------------------------------------------------------- toasts
type Tone = 'ok' | 'warn' | 'bad' | 'info'
interface T { id: number; msg: string; tone: Tone }
const ToastCtx = createContext<(msg: string, tone?: Tone) => void>(() => {})
export const useToast = () => useContext(ToastCtx)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<T[]>([])
  const push = useCallback((msg: string, tone: Tone = 'info') => {
    const id = Date.now() + Math.random()
    setItems((p) => [...p, { id, msg, tone }])
    window.setTimeout(() => setItems((p) => p.filter((t) => t.id !== id)), tone === 'bad' ? 6500 : 3500)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-4 z-[90] flex flex-col items-center gap-2 px-4">
        <AnimatePresence>
          {items.map((t) => (
            <motion.div
              key={t.id}
              layout
              initial={{ opacity: 0, y: 24, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 12, scale: 0.96 }}
              className="pointer-events-auto flex max-w-md items-start gap-2.5 rounded-2xl border border-line bg-card px-4 py-3 text-sm shadow-soft"
            >
              {t.tone === 'ok' ? <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-ok" /> : t.tone === 'info' ? <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-brand" /> : <AlertTriangle size={18} className={clsx('mt-0.5 shrink-0', t.tone === 'bad' ? 'text-bad' : 'text-warn')} />}
              <span>{t.msg}</span>
              <button className="ml-1 text-muted hover:text-ink" onClick={() => setItems((p) => p.filter((x) => x.id !== t.id))} aria-label="Dismiss"><X size={14} /></button>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  )
}

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="card grid place-items-center gap-3 px-6 py-14 text-center">
      <div className="grid h-14 w-14 place-items-center rounded-2xl bg-brand/10 text-brand">{icon}</div>
      <p className="display text-3xl">{title}</p>
      {children && <div className="max-w-md text-sm text-muted">{children}</div>}
    </div>
  )
}

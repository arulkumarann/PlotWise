import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, RefreshCw, SkipForward } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { api, type CaptchaItem } from '../lib/api'
import { useCaptchas } from '../lib/hooks'
import { Spinner, useToast } from './ui'

/** One CAPTCHA: image, a box to type it, refresh and skip. Enter submits. */
export function CaptchaCard({ item, large = false }: { item: CaptchaItem; large?: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [text, setText] = useState('')
  const [imgKey, setImgKey] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const done = () => qc.invalidateQueries({ queryKey: ['captchas'] })

  const solve = useMutation({
    mutationFn: () => api.solve(item.id, text.trim()),
    onSuccess: done,
    onError: (e: Error) => { toast(e.message, 'warn'); done() },
  })
  const refresh = useMutation({
    mutationFn: () => api.refreshCaptcha(item.id),
    onSuccess: () => { setText(''); done() },
    onError: (e: Error) => toast(e.message, 'warn'),
  })
  const skip = useMutation({ mutationFn: () => api.skipCaptcha(item.id), onSuccess: done, onError: (e: Error) => toast(e.message, 'warn') })

  useEffect(() => {
    setText('')
    setImgKey((k) => k + 1)
    input.current?.focus()
  }, [item.id])

  const busy = solve.isPending || refresh.isPending || skip.isPending
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        if (text.trim() && !busy) solve.mutate()
      }}
    >
      <div>
        <p className="label">{item.analysis_name}</p>
        <p className="mt-1 text-sm font-semibold leading-snug">{item.label}</p>
        {item.attempt > 1 && <p className="mt-1 text-xs text-warn">Attempt {item.attempt}: the last answer was rejected</p>}
      </div>
      <div className="grid place-items-center rounded-2xl border border-line bg-white p-3">
        <img key={imgKey} src={api.captchaImage(item.id) + `?k=${imgKey}`} alt="CAPTCHA" className="rounded-lg" style={{ width: large ? 360 : 240, imageRendering: 'auto' }} />
      </div>
      <input
        ref={input}
        className="input text-center font-mono text-xl tracking-[0.3em]"
        placeholder="Type the code"
        autoComplete="off"
        autoCapitalize="off"
        spellCheck={false}
        maxLength={12}
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label="CAPTCHA text"
      />
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn btn-primary flex-1" disabled={!text.trim() || busy} type="submit">
          {solve.isPending ? <Spinner /> : <>Submit <ArrowRight size={14} /></>}
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => refresh.mutate()} title="Get a new image">
          <RefreshCw size={14} className={refresh.isPending ? 'animate-spin' : ''} />
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => skip.mutate()} title="Skip this search">
          <SkipForward size={14} />
        </button>
      </div>
    </form>
  )
}

/** Floating dock: shows the next waiting CAPTCHA from any page. */
export function CaptchaDock() {
  const { data = [] } = useCaptchas()
  const loc = useLocation()
  const [open, setOpen] = useState(false)
  const count = data.length
  useEffect(() => { if (count === 0) setOpen(false) }, [count])
  if (loc.pathname.startsWith('/app/captchas')) return null
  return (
    <AnimatePresence>
      {count > 0 && (
        <motion.div className="fixed bottom-5 right-5 z-[70] flex flex-col items-end gap-3" initial={{ opacity: 0, y: 30, scale: 0.9 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 30, scale: 0.9 }}>
          <AnimatePresence>
            {open && (
              <motion.div className="card w-[min(92vw,330px)] p-5" initial={{ opacity: 0, y: 16, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 16, scale: 0.97 }}>
                <CaptchaCard item={data[0]} />
                <Link to="/app/captchas" className="mt-4 block text-center font-mono text-[11px] uppercase tracking-[0.18em] text-brand hover:underline">
                  Open full queue ({count})
                </Link>
              </motion.div>
            )}
          </AnimatePresence>
          <button onClick={() => setOpen((o) => !o)} className="btn btn-primary animate-pulseRing !rounded-2xl !px-5 !py-3.5">
            <span className="grid h-6 min-w-6 place-items-center rounded-full bg-white/25 px-1.5 text-[12px]">{count}</span>
            CAPTCHA waiting
          </button>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

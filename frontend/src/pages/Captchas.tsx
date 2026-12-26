import { useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Bell, CheckCheck, Keyboard } from 'lucide-react'
import { Link } from 'react-router-dom'
import { CaptchaCard } from '../components/Captcha'
import { Empty, useToast } from '../components/ui'
import { useCaptchas } from '../lib/hooks'
import { ago } from '../lib/format'

export default function Captchas() {
  const { data = [] } = useCaptchas()
  const toast = useToast()
  const [perm, setPerm] = useState('Notification' in window ? Notification.permission : 'denied')
  const [first, ...rest] = data

  return (
    <div className="mx-auto max-w-4xl">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="label mb-2">Manual step</p>
          <h1 className="display text-5xl sm:text-6xl">CAPTCHA <em className="text-brand">queue</em></h1>
        </div>
        {perm === 'default' && (
          <button className="btn btn-ghost btn-sm" onClick={async () => { const p = await Notification.requestPermission(); setPerm(p); if (p === 'granted') toast('You will be notified when a CAPTCHA needs you', 'ok') }}>
            <Bell size={14} /> Notify me
          </button>
        )}
      </div>

      {data.length === 0 ? (
        <Empty icon={<CheckCheck size={26} />} title="Nothing waiting">
          CAPTCHAs from every running search appear here, one after another. Start a run from an <Link to="/app/analyses" className="font-semibold text-brand underline">analysis</Link>.
        </Empty>
      ) : (
        <div className="grid gap-6 md:grid-cols-[1.2fr_1fr]">
          <AnimatePresence mode="wait">
            <motion.div key={first.id} className="card p-6 sm:p-8" initial={{ opacity: 0, x: 40, scale: 0.98 }} animate={{ opacity: 1, x: 0, scale: 1 }} exit={{ opacity: 0, x: -40, scale: 0.98 }} transition={{ duration: 0.25 }}>
              <CaptchaCard item={first} large />
              <p className="mt-4 flex items-center gap-2 text-xs text-muted"><Keyboard size={13} /> Type the code and press Enter. The next one appears straight away.</p>
            </motion.div>
          </AnimatePresence>
          <div>
            <p className="label mb-3">Up next · {rest.length}</p>
            {rest.length === 0 && <p className="text-sm text-muted">This is the last one for now. More may appear as other searches reach their CAPTCHA step.</p>}
            <ul className="grid gap-2">
              <AnimatePresence initial={false}>
                {rest.map((c, i) => (
                  <motion.li key={c.id} layout initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 30 }} className="card px-4 py-3">
                    <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-brand">#{i + 2} · {ago(c.created_at)}</p>
                    <p className="mt-0.5 truncate text-sm font-semibold">{c.label}</p>
                    <p className="truncate text-xs text-muted">{c.analysis_name}</p>
                  </motion.li>
                ))}
              </AnimatePresence>
            </ul>
          </div>
        </div>
      )}
    </div>
  )
}

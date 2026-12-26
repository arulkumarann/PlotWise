import { AnimatePresence, motion } from 'framer-motion'
import { Database, KeyRound, LayoutList, LogOut, Plus, Settings as Cog, Users, WifiOff } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import clsx from 'clsx'
import { announceSignedOut, clearToken, getToken } from '../lib/auth'
import { useCaptchaAlerts, useCaptchas, useOnline } from '../lib/hooks'
import { CaptchaDock } from './Captcha'
import { InstallButton, Logo, ThemeToggle } from './ui'

const NAV = [
  { to: '/app', label: 'Leads', icon: Users, end: true },
  { to: '/app/analyses', label: 'Analyses', icon: LayoutList },
  { to: '/app/new', label: 'New', icon: Plus },
  { to: '/app/captchas', label: 'CAPTCHAs', icon: KeyRound, badge: true },
  { to: '/app/data', label: 'Data', icon: Database },
  { to: '/app/settings', label: 'Settings', icon: Cog },
]

export function AppShell() {
  const loc = useLocation()
  const online = useOnline()
  const { data: caps = [] } = useCaptchas()
  useCaptchaAlerts(caps.length)

  return (
    <div className="min-h-screen pb-24 md:pb-10">
      <header className="sticky top-0 z-50 border-b border-line/60 bg-base/70 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-4 px-4 sm:px-6">
          <Link to="/" aria-label="PlotWise home"><Logo /></Link>
          <nav className="mx-auto hidden items-center gap-1 md:flex">
            {NAV.map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => clsx('relative rounded-full px-4 py-2 font-mono text-[11px] uppercase tracking-[0.2em] transition', isActive ? 'text-brand' : 'text-muted hover:text-ink')}>
                {({ isActive }) => (
                  <>
                    {isActive && <motion.span layoutId="navpill" className="absolute inset-0 rounded-full bg-brand/10" transition={{ type: 'spring', stiffness: 400, damping: 32 }} />}
                    <span className="relative flex items-center gap-2">
                      {n.label}
                      {n.badge && caps.length > 0 && <span className="grid h-5 min-w-5 place-items-center rounded-full bg-brand px-1 text-[10px] text-white">{caps.length}</span>}
                    </span>
                  </>
                )}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2 md:ml-0">
            <InstallButton className="hidden sm:inline-flex" />
            <ThemeToggle />
            {getToken() && (
              <button className="btn btn-ghost btn-sm" title="Sign out" aria-label="Sign out" onClick={() => { clearToken(); announceSignedOut() }}><LogOut size={14} /></button>
            )}
            <Link to="/app/new" className="btn btn-primary btn-sm hidden sm:inline-flex"><Plus size={14} /> New analysis</Link>
          </div>
        </div>
        <AnimatePresence>
          {!online && (
            <motion.div initial={{ height: 0 }} animate={{ height: 'auto' }} exit={{ height: 0 }} className="overflow-hidden bg-warn/15 text-center text-xs text-warn">
              <p className="flex items-center justify-center gap-2 py-1.5"><WifiOff size={14} /> You are offline. The app shell works, but live data needs a connection.</p>
            </motion.div>
          )}
        </AnimatePresence>
      </header>

      <main className="mx-auto max-w-7xl px-4 pt-8 sm:px-6">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={loc.pathname.split('/').slice(0, 4).join('/')} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}>
            <Outlet />
          </motion.div>
        </AnimatePresence>
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-50 border-t border-line/70 bg-base/85 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl md:hidden">
        <div className="grid grid-cols-6">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => clsx('relative flex flex-col items-center gap-1 py-2.5 text-[10px] font-medium', isActive ? 'text-brand' : 'text-muted')}>
              <span className="relative"><n.icon size={20} />{n.badge && caps.length > 0 && <span className="absolute -right-2.5 -top-2 grid h-4 min-w-4 place-items-center rounded-full bg-brand px-1 text-[9px] text-white">{caps.length}</span>}</span>
              {n.label}
            </NavLink>
          ))}
        </div>
      </nav>
      <CaptchaDock />
    </div>
  )
}

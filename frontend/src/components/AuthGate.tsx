import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff, Lock, User } from 'lucide-react'
import { api } from '../lib/api'
import { clearToken, setToken, UNAUTH_EVENT } from '../lib/auth'
import { Logo, Spinner } from './ui'

type State = 'checking' | 'in' | 'out' | 'down'

/** Shows the app only after sign-in. When the server has no password set, it lets everyone straight in. */
export function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>('checking')
  const qc = useQueryClient()

  const check = () => {
    setState('checking')
    api.authStatus().then((s) => setState(!s.required || s.authenticated ? 'in' : 'out')).catch(() => setState('down'))
  }
  useEffect(check, [])
  useEffect(() => {
    const out = () => { qc.clear(); setState('out') }
    window.addEventListener(UNAUTH_EVENT, out)
    return () => window.removeEventListener(UNAUTH_EVENT, out)
  }, [qc])

  if (state === 'in') return <>{children}</>
  if (state === 'checking') return <div className="grid h-60 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
  if (state === 'down') {
    return (
      <div className="grid min-h-screen place-items-center px-4 text-center">
        <div>
          <p className="text-lg font-semibold">Cannot reach the PlotWise server</p>
          <p className="mt-1 text-sm text-muted">It may be restarting. Try again in a moment.</p>
          <button className="btn btn-primary mt-5" onClick={check}>Try again</button>
        </div>
      </div>
    )
  }
  return <Login onDone={() => setState('in')} />
}

function Login({ onDone }: { onDone: () => void }) {
  const [user, setUser] = useState('')
  const [pass, setPass] = useState('')
  const [show, setShow] = useState(false)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setErr('')
    try {
      const r = await api.login(user.trim(), pass)
      if (r.token) setToken(r.token)
      onDone()
    } catch (x) {
      clearToken()
      setErr(x instanceof Error ? x.message : 'Could not sign in')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-screen place-items-center px-4 py-10">
      <form onSubmit={submit} className="card grid w-full max-w-sm gap-5 p-8" aria-labelledby="signin-title">
        <div className="grid justify-items-center gap-3 text-center">
          <Logo />
          <div>
            <h1 id="signin-title" className="text-xl font-semibold">Welcome back</h1>
            <p className="mt-1 text-sm text-muted">Sign in to open your land market analyses.</p>
          </div>
        </div>

        <label className="grid gap-1.5">
          <span className="label">User ID</span>
          <span className="relative block">
            <User size={15} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
            <input className="input w-full !pl-10" name="username" autoComplete="username" autoCapitalize="off" autoCorrect="off" spellCheck={false}
              value={user} onChange={(e) => setUser(e.target.value)} autoFocus />
          </span>
        </label>

        <label className="grid gap-1.5">
          <span className="label">Password</span>
          <span className="relative block">
            <Lock size={15} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
            <input className="input w-full !pl-10 !pr-11" name="password" type={show ? 'text' : 'password'} autoComplete="current-password"
              value={pass} onChange={(e) => setPass(e.target.value)} />
            <button type="button" onClick={() => setShow((v) => !v)} aria-label={show ? 'Hide password' : 'Show password'}
              className="absolute right-2 top-1/2 grid h-8 w-8 -translate-y-1/2 place-items-center rounded-full text-muted transition hover:text-ink">
              {show ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </span>
        </label>

        {err && <p className="rounded-xl border border-bad/40 bg-bad/10 px-3 py-2 text-center text-sm text-bad" role="alert">{err}</p>}

        <button className="btn btn-primary justify-center" disabled={busy || !user.trim() || !pass}>
          {busy ? <Spinner /> : <Lock size={15} />} {busy ? 'Signing in' : 'Sign in'}
        </button>
        <p className="text-center text-xs text-muted">Private workspace. Ask Arul if you need access.</p>
      </form>
    </div>
  )
}

import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Lock } from 'lucide-react'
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
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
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
    <div className="grid min-h-screen place-items-center px-4">
      <form onSubmit={submit} className="card grid w-full max-w-sm gap-4 p-7">
        <div className="flex justify-center"><Logo /></div>
        <p className="text-center text-sm text-muted">Sign in to continue</p>
        <input className="input" placeholder="Username" autoComplete="username" autoCapitalize="off" value={user} onChange={(e) => setUser(e.target.value)} autoFocus />
        <input className="input" type="password" placeholder="Password" autoComplete="current-password" value={pass} onChange={(e) => setPass(e.target.value)} />
        {err && <p className="text-center text-sm text-bad" role="alert">{err}</p>}
        <button className="btn btn-primary justify-center" disabled={busy || !user.trim() || !pass}>
          {busy ? <Spinner /> : <Lock size={15} />} Sign in
        </button>
      </form>
    </div>
  )
}

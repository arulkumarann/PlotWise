import type { Analysis } from './api'

export const inr = (n: number | null | undefined) =>
  n == null ? '–' : '₹' + new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(n)

export const num = (n: number | null | undefined, d = 0) =>
  n == null ? '–' : new Intl.NumberFormat('en-IN', { maximumFractionDigits: d }).format(n)

export const pct = (n: number | null | undefined) => (n == null ? '–' : `${n.toFixed(1)}%`)

export function date(s: string | null | undefined): string {
  if (!s) return '–'
  const d = new Date(s)
  return isNaN(+d) ? s : d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
}

export function ago(s: string): string {
  const diff = (Date.now() - new Date(s + (s.endsWith('Z') ? '' : 'Z')).getTime()) / 1000
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`
  return `${Math.floor(diff / 86400)} d ago`
}

export const STATUS: Record<string, { label: string; tone: 'muted' | 'brand' | 'ok' | 'warn' | 'bad' }> = {
  draft: { label: 'Draft', tone: 'muted' },
  preparing: { label: 'Preparing', tone: 'brand' },
  plan_ready: { label: 'Plan ready', tone: 'warn' },
  running: { label: 'Running', tone: 'brand' },
  review: { label: 'Ready to review', tone: 'ok' },
  done: { label: 'Done', tone: 'ok' },
  failed: { label: 'Failed', tone: 'bad' },
  cancelled: { label: 'Cancelled', tone: 'muted' },
}

export type StageState = 'done' | 'active' | 'pending' | 'failed' | 'waiting'

/** Work out each stage's state from the analysis' status + current stage. */
export function stageStates(a: Analysis, keys: string[]): Record<string, StageState> {
  const out: Record<string, StageState> = {}
  const cur = keys.indexOf(a.stage)
  keys.forEach((k, i) => {
    let s: StageState = 'pending'
    if (a.status === 'review' || a.status === 'done') s = 'done'
    else if (a.status === 'plan_ready') s = i <= keys.indexOf('plan') ? 'done' : 'pending'
    else if (a.status === 'preparing' || a.status === 'running') s = cur === -1 ? 'pending' : i < cur ? 'done' : i === cur ? 'active' : 'pending'
    else if (a.status === 'failed' || a.status === 'cancelled') s = cur === -1 ? 'pending' : i < cur ? 'done' : i === cur ? 'failed' : 'pending'
    out[k] = s
  })
  return out
}

export const qLabel = (k: string) => {
  const [y, q] = k.split('-Q')
  return `Q${q}-${y}`
}

/** A stored timestamp (UTC, no zone marker) as a local date and time. */
export function dtime(s: string | null | undefined): string {
  if (!s) return '–'
  const d = new Date(s + (/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z'))
  return isNaN(+d) ? s : d.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}

/** The local calendar date of a stored UTC timestamp: "26 Nov 2026". */
export function day(s: string | null | undefined): string {
  if (!s) return '–'
  const d = new Date(s + (/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z'))
  return isNaN(+d) ? s : d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
}

/** "2026-11" as "Nov 26". */
export function month(s: string): string {
  const [y, m] = s.split('-').map(Number)
  return y && m ? `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]} ${String(y).slice(2)}` : s
}

/** The local calendar day (yyyy-mm-dd) of a stored UTC timestamp, so chat day headings match the times shown. */
export function dayOf(s: string): string {
  const d = new Date(s + (/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z'))
  if (isNaN(+d)) return s.slice(0, 10)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** A stored UTC timestamp as local clock time with seconds, for the activity log. */
export function clock(s: string | null | undefined): string {
  if (!s) return '–'
  const d = new Date(s + (/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z'))
  return isNaN(+d) ? s : d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

/** "12 s ago" / "3 min ago" for a stored UTC timestamp, ticking with the page's own refresh. */
export function since(s: string | null | undefined): string {
  if (!s) return 'never'
  const sec = Math.max(0, (Date.now() - new Date(s + (/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z')).getTime()) / 1000)
  return sec < 60 ? `${Math.floor(sec)} s ago` : sec < 3600 ? `${Math.floor(sec / 60)} min ago` : `${Math.floor(sec / 3600)} h ago`
}

/** Rupees the way land is priced: 3,14,00,000 -> "3.14 Cr", 84,50,000 -> "84.5 L". */
export function crore(n: number | null | undefined): string {
  if (n == null) return '–'
  if (Math.abs(n) >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`
  return Math.abs(n) >= 1e5 ? `₹${(n / 1e5).toFixed(1)} L` : inr(Math.round(n))
}

/** "38.7% profit" or "32.8% loss". */
export const gain = (pct: number) => (pct >= 0 ? `${pct.toFixed(1)}% profit` : `${(-pct).toFixed(1)}% loss`)

/** A survey number the way people write it: 91 with sub-division 3 is 91/3. */
export const surveyNo = (i: { survey: string; sub?: string }) => (i.sub ? `${i.survey}/${i.sub}` : i.survey)

/** The distance of a layout whose place is only about right: 'about 3.2 km', or 'within 2 km' when it is closer than we can tell. */
export const aboutKm = (km: number | null | undefined, about: number | null | undefined) =>
  km == null ? '' : km < (about ?? 2) ? `within ${about ?? 2} km` : `about ${Math.round(km * 10) / 10} km`

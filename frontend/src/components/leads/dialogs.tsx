import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Trash2 } from 'lucide-react'
import clsx from 'clsx'
import type { WebPrices } from '../../lib/api'
import { inr, num } from '../../lib/format'
import { Spinner } from '../ui'

/** Ask before deleting leads for good. The EC analysis is only removed when the box is ticked: it cost CAPTCHAs to make. */
export function DeleteLeads({ names, analyses, busy, onCancel, onDelete }: { names: string[]; analyses: number; busy: boolean; onCancel: () => void; onDelete: (withAnalysis: boolean) => void }) {
  const [also, setAlso] = useState(false)
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onCancel])
  const n = names.length
  return createPortal(
    <div className="fixed inset-0 z-[80] grid place-items-center bg-ink/40 p-4 backdrop-blur-sm" onClick={onCancel}>
      <div role="dialog" aria-modal="true" aria-label="Delete leads" className="w-full max-w-md rounded-3xl border border-line bg-card p-6 shadow-soft" onClick={(e) => e.stopPropagation()}>
        <p className="display text-3xl">Delete {n === 1 ? names[0] : `${n} leads`}?</p>
        <p className="mt-3 text-sm text-muted">This cannot be undone. The WhatsApp chat is kept, and the lead only comes back if the sender offers that land again in a new message.</p>
        {analyses > 0 && (
          <label className="mt-4 flex cursor-pointer items-start gap-3 rounded-2xl border border-line p-3.5 text-sm">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-[rgb(var(--brand))]" checked={also} onChange={(e) => setAlso(e.target.checked)} />
            <span><strong>Also delete {analyses === 1 ? 'its EC analysis' : `the ${analyses} EC analyses`}</strong><span className="block text-xs text-muted">With the downloaded ECs. Leave this off to keep them under Analyses.</span></span>
          </label>
        )}
        <div className="mt-6 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="btn btn-danger" onClick={() => onDelete(also)} disabled={busy} autoFocus>{busy ? <Spinner /> : <Trash2 size={14} />} Delete</button>
        </div>
      </div>
    </div>, document.body)
}

export type DeleteWhat = 'ec' | 'web' | 'all' | 'lead'

/** Delete one thing of a lead: only its EC run, only its website prices, both (reset), or the lead itself. */
export function DeleteFromLead({ name, analysed, running, busy, start, onCancel, onDelete }: {
  name: string; analysed: boolean; running: boolean; busy: boolean; start?: DeleteWhat; onCancel: () => void; onDelete: (what: DeleteWhat) => void
}) {
  const [what, setWhat] = useState<DeleteWhat | null>(start ?? (analysed ? null : 'lead'))
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onCancel])
  const wait = running ? 'It is running now. Stop it on the analysis page first.' : ''
  const choices: { key: DeleteWhat; title: string; text: string; off?: string }[] = [
    { key: 'ec', title: 'Only the EC run', text: 'The searches, the downloaded ECs and the plots sold. Website prices stay. Running it again needs new CAPTCHAs.', off: !analysed ? 'No EC run yet.' : wait },
    { key: 'web', title: 'Only the website prices', text: 'The prices and details read from websites. The EC run stays.', off: !analysed ? 'No website prices yet.' : wait },
    { key: 'all', title: 'Reset the lead', text: 'The EC run, the website prices and the class. The lead details, your notes and the chat stay.', off: !analysed ? 'Nothing to reset yet.' : '' },
    { key: 'lead', title: 'The whole lead', text: 'The lead with everything above. The chat stays. It only comes back if the sender offers this land again.' },
  ]
  return createPortal(
    <div className="fixed inset-0 z-[80] grid place-items-center overflow-y-auto bg-ink/40 p-4 backdrop-blur-sm" onClick={onCancel}>
      <div role="dialog" aria-modal="true" aria-label="Delete from this lead" className="w-full max-w-lg rounded-3xl border border-line bg-card p-6 shadow-soft" onClick={(e) => e.stopPropagation()}>
        <p className="display text-3xl">What do you want to delete?</p>
        <p className="mt-1 text-sm text-muted">{name}</p>
        <div className="mt-4 grid gap-2" role="radiogroup" aria-label="What to delete">
          {choices.map((c) => (
            <label key={c.key} className={clsx('flex items-start gap-3 rounded-2xl border p-3.5 text-sm transition', c.off ? 'cursor-not-allowed border-line opacity-50' : 'cursor-pointer', !c.off && (what === c.key ? 'border-bad/60 bg-bad/5' : 'border-line hover:border-brand/40'))}>
              <input type="radio" name="delete-what" className="mt-0.5 h-4 w-4 shrink-0 accent-[rgb(var(--bad))]" disabled={!!c.off} checked={what === c.key} onChange={() => setWhat(c.key)} />
              <span><strong>{c.title}</strong><span className="block text-xs text-muted">{c.off || c.text}</span></span>
            </label>
          ))}
        </div>
        <p className="mt-4 text-xs text-muted">This cannot be undone.</p>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="btn btn-danger" onClick={() => what && onDelete(what)} disabled={busy || !what}>{busy ? <Spinner /> : <Trash2 size={14} />} {what === 'all' ? 'Reset' : 'Delete'}</button>
        </div>
      </div>
    </div>, document.body)
}

/** The adverts behind the website price, each with its link, so the number can be checked. */
export function WebPriceList({ web }: { web: WebPrices }) {
  const [all, setAll] = useState(false)
  const rows = all ? web.listings : web.listings.slice(0, 6)
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[420px] border-collapse">
        <thead><tr>{['₹/sqft', 'Size', 'Price', 'Where', 'Site'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((l, i) => (
            <tr key={i}>
              <td className="td font-mono font-semibold">{inr(l.ppsf)}</td><td className="td whitespace-nowrap font-mono text-xs">{l.sqft ? `${num(l.sqft)} sqft` : '–'}</td>
              <td className="td whitespace-nowrap font-mono text-xs">{l.total ? inr(l.total) : '–'}</td><td className="td text-xs">{l.place}</td>
              <td className="td text-xs">{l.url ? <a href={l.url} target="_blank" rel="noreferrer" className="text-brand underline">{l.site}</a> : l.site}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {web.listings.length > 6 && <button className="mt-2 text-xs font-semibold text-brand underline" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${web.listings.length}`}</button>}
    </div>
  )
}

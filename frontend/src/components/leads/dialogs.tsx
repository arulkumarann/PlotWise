import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Trash2 } from 'lucide-react'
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

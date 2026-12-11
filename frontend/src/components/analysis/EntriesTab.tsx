import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText } from 'lucide-react'
import clsx from 'clsx'
import { api, type Detail } from '../../lib/api'
import { date, inr, num } from '../../lib/format'
import { Empty, Spinner, useToast } from '../ui'

export function EntriesTab({ detail }: { detail: Detail }) {
  const id = detail.analysis.id
  const [layoutId, setLayoutId] = useState('')
  const [onlyFirst, setOnlyFirst] = useState(false)
  const qc = useQueryClient()
  const toast = useToast()
  const { data, isLoading } = useQuery({ queryKey: ['entries', id, layoutId, detail.entries_count], queryFn: () => api.entries(id, layoutId || undefined) })
  const toggle = useMutation({
    mutationFn: ({ eid, v }: { eid: string; v: boolean }) => api.patchEntry(eid, { is_first_sale: v }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['entries', id] }); qc.invalidateQueries({ queryKey: ['analysis', id] }) },
    onError: (e: Error) => toast(e.message, 'bad'),
  })
  const names = new Map(detail.layouts.map((l) => [l.id, l.project_name]))
  const rows = (data ?? []).filter((e) => !onlyFirst || e.is_first_sale)

  if (detail.entries_count === 0) return <Empty icon={<FileText size={24} />} title="No EC rows yet">Rows appear here once ECs are retrieved and parsed. You can also upload an EC PDF from the Plan tab.</Empty>
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <select className="input !w-auto !py-2" value={layoutId} onChange={(e) => setLayoutId(e.target.value)}>
          <option value="">All layouts</option>
          {detail.layouts.map((l) => <option key={l.id} value={l.id}>{l.project_name}</option>)}
        </select>
        <label className="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4 accent-[rgb(var(--brand))]" checked={onlyFirst} onChange={(e) => setOnlyFirst(e.target.checked)} /> Counted sales only</label>
        <span className="ml-auto text-xs text-muted">{rows.length} rows · toggle “Counts” to include or exclude a document</span>
      </div>
      <div className="card max-h-[70vh] overflow-auto">
        <table className="w-full border-separate border-spacing-0 text-left">
          <thead className="sticky top-0 z-10"><tr>
            {['Counts', 'Registered', 'Document', 'Nature', 'Seller(s)', 'Buyer(s)', 'Plot', 'Area sqft', 'Price', '₹ / sqft', ...(layoutId ? [] : ['Layout'])].map((h) => <th key={h} className="th">{h}</th>)}
          </tr></thead>
          <tbody>
            {isLoading && <tr><td className="td" colSpan={11}><Spinner /></td></tr>}
            {rows.map((e) => (
              <tr key={e.id} className={clsx('hover:bg-brand/5', e.is_first_sale && 'bg-ok/[0.06]')}>
                <td className="td"><button role="switch" aria-checked={e.is_first_sale} onClick={() => toggle.mutate({ eid: e.id, v: !e.is_first_sale })} className={clsx('relative h-5 w-9 rounded-full transition', e.is_first_sale ? 'bg-ok' : 'bg-line')}><span className={clsx('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all', e.is_first_sale ? 'left-[18px]' : 'left-0.5')} /></button>{e.overridden && <span className="ml-1.5 font-mono text-[9px] text-brand" title="You changed this">edited</span>}</td>
                <td className="td whitespace-nowrap">{date(e.reg_date)}</td>
                <td className="td whitespace-nowrap font-mono text-xs">{e.doc_no}</td>
                <td className="td whitespace-nowrap">{e.nature}</td>
                <td className="td min-w-[180px]">{e.executants.join(', ')}{e.executants_en.length > 0 && <span className="block text-xs text-muted">{e.executants_en.join(', ')}</span>}</td>
                <td className="td min-w-[180px]">{e.claimants.join(', ')}{e.claimants_en.length > 0 && <span className="block text-xs text-muted">{e.claimants_en.join(', ')}</span>}</td>
                <td className="td text-center">{e.plot_nos.join(', ') || '–'}</td>
                <td className="td text-right">{num(e.area_sqft)}</td>
                <td className="td whitespace-nowrap text-right">{inr(e.consideration ?? e.market_value)}</td>
                <td className="td whitespace-nowrap text-right font-semibold">{e.price_per_sqft ? inr(e.price_per_sqft) : '–'}</td>
                {!layoutId && <td className="td whitespace-nowrap text-xs text-muted">{names.get(e.layout_id)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

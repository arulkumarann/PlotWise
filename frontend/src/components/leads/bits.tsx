import { ExternalLink } from 'lucide-react'
import clsx from 'clsx'
import type { EcStatus, LeadClass, SheetData } from '../../lib/api'
import { CLASS, EC_STATUS } from '../../lib/leads'

/** `label`: the class as the server names it ("Not sure" when too few website prices were found). */
export function ClassPill({ cls, label, className }: { cls: LeadClass; label?: string; className?: string }) {
  const c = CLASS[cls]
  return (
    <span className={clsx('inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.14em]', className)}
      style={{ background: c.tint, borderColor: c.ring + '66' }}>
      <span className="h-2 w-2 rounded-full" style={{ background: c.ring }} />{label || c.label}
    </span>
  )
}

export function EcPill({ status, className }: { status: EcStatus; className?: string }) {
  const s = EC_STATUS[status] ?? EC_STATUS.none
  const tone = { muted: 'bg-muted/10 text-muted border-muted/25', brand: 'bg-brand/10 text-brand border-brand/30', ok: 'bg-ok/10 text-ok border-ok/30', warn: 'bg-warn/10 text-warn border-warn/30', bad: 'bg-bad/10 text-bad border-bad/30' }[s.tone]
  const live = status === 'preparing' || status === 'running'
  return (
    <span className={clsx('inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.14em]', tone, className)}>
      {live && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}{s.label}
    </span>
  )
}

const isLink = (v: unknown) => typeof v === 'string' && /^https?:\/\//.test(v)

/** Excel 1 as the sheet itself: the client's columns, each row coloured by class. Click a row to open the lead. */
export function SheetGrid({ data, onOpen }: { data: SheetData; onOpen?: (id: string) => void }) {
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-3 text-xs text-muted">
        {data.legend.map((l) => <span key={l.label} className="inline-flex items-center gap-1.5"><span className="h-3.5 w-3.5 rounded-sm border border-black/10" style={{ background: '#' + l.fill }} />{l.label}</span>)}
      </div>
      <div className="max-h-[70vh] overflow-auto rounded-2xl border border-line bg-white text-[#111]">
        <table className="border-collapse text-[12px]" style={{ fontFamily: 'Cambria, Georgia, serif' }}>
          <thead className="sticky top-0 z-10">
            <tr>
              {data.columns.map((c, i) => (
                <th key={c.key} className={clsx('border border-[#808080] px-2 py-2 text-center font-bold text-white', i === 0 && 'sticky left-0 z-20')}
                  style={{ background: '#4472C4', minWidth: Math.max(70, c.width * 7), maxWidth: Math.max(70, c.width * 9) }}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.id} onClick={() => onOpen?.(r.id)} className={clsx(onOpen && 'cursor-pointer hover:brightness-95')} style={{ background: '#' + r.fill }}>
                {r.cells.map((v, i) => {
                  const col = data.columns[i]
                  const left = col.key === 'land_details' || col.key === 'class_reason' || col.key === 'pin_url'
                  return (
                    <td key={col.key} className={clsx('border border-[#808080] px-2 py-1.5 align-middle', left ? 'text-left' : 'text-center', i === 0 && 'sticky left-0 z-[5]')}
                      style={{ background: '#' + r.fill }}>
                      {isLink(v) ? <a href={String(v)} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} className="inline-flex items-center gap-1 text-[#0563C1] underline">Open map <ExternalLink size={11} /></a>
                        : typeof v === 'number' ? new Intl.NumberFormat('en-IN').format(v) : String(v)}
                    </td>
                  )
                })}
              </tr>
            ))}
            {data.rows.length === 0 && <tr><td colSpan={data.columns.length} className="px-4 py-10 text-center text-muted">No leads match these filters.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

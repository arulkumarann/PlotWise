import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Copy, Download, Eye, FileSpreadsheet, Globe, RefreshCw, X } from 'lucide-react'
import { api, type ShareLink } from '../../lib/api'
import { useToast } from '../ui'

/** The two Excels: read them here, download them, or send a public link that opens as a page in the browser without signing in. */
export function ExcelFiles() {
  const qc = useQueryClient()
  const toast = useToast()
  const { data, error } = useQuery({ queryKey: ['shares'], queryFn: api.shares, refetchInterval: 30000 })
  const done = (msg: string) => () => { toast(msg, 'ok'); qc.invalidateQueries({ queryKey: ['shares'] }) }
  const bad = (e: Error) => toast(e.message, 'bad')
  const renew = useMutation({ mutationFn: (k: string) => api.renewShare(k), onSuccess: done('New public link made. An older one no longer opens'), onError: bad })
  const off = useMutation({ mutationFn: (k: string) => api.turnOffShare(k), onSuccess: done('Public link turned off'), onError: bad })
  const copy = async (url: string, what: string) => {
    try { await navigator.clipboard.writeText(url); toast(`${what} copied`, 'ok') } catch { toast('Could not copy. Press and hold the link to copy it', 'warn') }
  }

  const row = (kind: ShareLink['kind'], title: string, text: string, href: string) => {
    const s = data?.links.find((l) => l.kind === kind)
    const url = s?.view ? window.location.origin + s.view : ''
    const file = s?.path ? api.publicUrl(s.path) : ''
    const busy = renew.isPending || off.isPending
    return (
      <div className="flex min-w-0 flex-col justify-between rounded-2xl border border-line bg-card/60 p-4">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
          <div className="flex min-w-0 items-start gap-3"><FileSpreadsheet size={20} className="mt-0.5 shrink-0 text-ok" /><div className="min-w-0"><p className="font-semibold">{title}</p><p className="text-xs text-muted">{text}</p></div></div>
          <div className="flex shrink-0 gap-2">
            <Link className="btn btn-primary btn-sm" to={`/app/excel/${kind}`}><Eye size={13} /> View</Link>
            <a className="btn btn-ghost btn-sm" href={href} download><Download size={13} /> Download</a>
          </div>
        </div>
        {s && (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/60 pt-3">
            {url ? (
              <>
                <a href={url} target="_blank" rel="noreferrer" title={url} className="inline-flex min-w-0 basis-full items-center gap-1.5 text-xs text-brand hover:underline"><Globe size={12} className="shrink-0" /><span className="truncate">{url.replace(/^https?:\/\//, '')}</span></a>
                <button className="btn btn-ghost btn-sm" title="Opens as a page in the browser" onClick={() => copy(url, 'Viewing link')}><Copy size={12} /> Copy viewing link</button>
                <button className="btn btn-ghost btn-sm" title="Downloads the Excel file straight away" onClick={() => copy(file, 'Download link')}><Copy size={12} /> Copy download link</button>
                <button className="btn btn-ghost btn-sm !px-2.5" disabled={busy} aria-label={`Make a new public link for ${title}`} title="Make a new link. The old one stops working" onClick={() => confirm('Make a new link? The old one stops working for everyone who has it.') && renew.mutate(kind)}><RefreshCw size={12} /></button>
                <button className="btn btn-ghost btn-sm !px-2.5 hover:!border-bad/50 hover:text-bad" disabled={busy} aria-label={`Turn off the public link for ${title}`} title="Turn this link off" onClick={() => confirm('Turn this public link off? It stops working for everyone who has it.') && off.mutate(kind)}><X size={12} /></button>
              </>
            ) : <><span className="flex-1 text-xs text-muted">Public link is off</span><button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => renew.mutate(kind)}><Globe size={12} /> Turn on</button></>}
          </div>
        )}
      </div>
    )
  }

  return (
    <section className="card p-5" aria-label="Excel files">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1"><p className="label">The two Excels</p><p className="text-xs text-muted">Public links open without a login and show everything, phone numbers and names included.</p></div>
      {error && <p className="mb-3 text-xs text-bad">Could not load the public links: {(error as Error).message}</p>}
      <div className="grid gap-3 lg:grid-cols-2">
        {row('leads', '1 · Leads', data ? `All ${data.leads} leads in one sheet` : 'All leads in one sheet', api.leadsExportUrl())}
        {row('final', '2 · Final analysis', data ? (data.analysed ? `${data.analysed} analysed lead${data.analysed === 1 ? '' : 's'} with nearby layouts, prices, plots sold and locations` : 'Fills up as leads are analysed') : 'Every analysed lead with its nearby layouts', api.finalExportUrl())}
      </div>
    </section>
  )
}

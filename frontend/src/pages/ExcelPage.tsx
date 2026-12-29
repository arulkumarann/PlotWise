import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Download, RefreshCw } from 'lucide-react'
import clsx from 'clsx'
import { api, ApiError } from '../lib/api'
import { dtime } from '../lib/format'
import { Logo, Spinner } from '../components/ui'
import { WorkbookView } from '../components/WorkbookView'

/** One of the two Excels, read in the browser. With a link key (/view/<key>) it opens without signing in; inside the app it goes by name. */
export default function ExcelPage({ inside }: { inside?: boolean }) {
  const { token = '', kind = '' } = useParams()
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ['excel-view', inside ? kind : token],
    queryFn: () => (inside ? api.shareView(kind) : api.publicView(token)),
    staleTime: 60_000, refetchOnWindowFocus: false,
    retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status === 404),
  })
  const title = data ? `PlotWise ${data.title}` : 'PlotWise Excel'
  useEffect(() => {
    const before = document.title
    document.title = title
    const tag = document.createElement('meta') // these pages hold phone numbers: search engines must not list them
    tag.name = 'robots'
    tag.content = 'noindex, nofollow'
    document.head.appendChild(tag)
    return () => { document.title = before; tag.remove() }
  }, [title])

  const gone = error instanceof ApiError && error.status === 404
  const href = data ? (inside ? (data.kind === 'leads' ? api.leadsExportUrl() : api.finalExportUrl()) : api.publicFileUrl(token, data.file)) : ''
  return (
    <div className="flex h-[100dvh] flex-col bg-base">
      <header className="flex shrink-0 items-center gap-3 border-b border-line px-3 py-2.5 sm:px-5">
        {inside ? <Link to="/app" className="btn btn-ghost btn-sm !px-2.5" aria-label="Back to leads"><ArrowLeft size={14} /></Link> : <Logo size={30} text={false} />}
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-[17px] font-semibold leading-tight">{data?.title ?? 'Excel'}</h1>
          <p className="truncate text-[11px] text-muted">{data ? `As of ${dtime(data.at)}` : 'PlotWise'}</p>
        </div>
        {data && (
          <>
            <button className="btn btn-ghost btn-sm !px-2.5" onClick={() => refetch()} disabled={isFetching} aria-label="Refresh" title="Get the latest"><RefreshCw size={13} className={clsx(isFetching && 'animate-spin')} /></button>
            <a className="btn btn-primary btn-sm" href={href} download><Download size={13} /> <span className="hidden sm:inline">Download Excel</span><span className="sm:hidden">Excel</span></a>
          </>
        )}
      </header>
      {data ? <WorkbookView data={data} tall />
        : error ? (
          <div className="grid flex-1 place-items-center px-6 text-center">
            <div>
              <p className="text-lg font-semibold">{gone ? 'This link does not work any more' : 'Could not open the Excel'}</p>
              <p className="mt-1 text-sm text-muted">{gone ? 'It was renewed or turned off. Ask the person who sent it for the new link.' : (error as Error).message}</p>
              {!gone && <button className="btn btn-primary mt-5" onClick={() => refetch()} disabled={isFetching}>Try again</button>}
            </div>
          </div>
        ) : <div className="grid flex-1 place-items-center text-brand"><span className="grid justify-items-center gap-3 text-sm text-muted"><Spinner className="!h-6 !w-6 text-brand" />Opening the Excel</span></div>}
    </div>
  )
}

import { Component, lazy, Suspense, type ReactNode } from 'react'
import { ExternalLink, MapPin } from 'lucide-react'
import clsx from 'clsx'
import { mapsUrl } from '../lib/leads'
import type { Dot, MapPoint } from '../lib/map'
import { Spinner } from './ui'

const LeafletMap = lazy(() => import('./LeafletMap'))

/** A map that cannot load must never take the page down with it: the location links still work. */
class Guard extends Component<{ children: ReactNode }, { bad: boolean }> {
  state = { bad: false }
  static getDerivedStateFromError() { return { bad: true } }
  render() {
    return this.state.bad ? <p className="grid h-full place-items-center px-6 text-center text-sm text-muted">The map could not load. Reload the page to try again; the location links still work.</p> : this.props.children
  }
}

/** The round letter a layout has on the map. */
export function Mark({ children, on }: { children: ReactNode; on?: boolean }) {
  return <span className={clsx('inline-grid h-6 min-w-6 shrink-0 place-items-center rounded-full px-1 text-[11px] font-bold leading-none text-white transition', on ? 'bg-[#0b1030] dark:bg-white dark:text-[#0b1030]' : 'bg-[#2f5bff]')}>{children}</span>
}

/** Opens a position in Google Maps. */
export function LocationLink({ lat, lon, name, children = 'Location' }: { lat: number | null | undefined; lon: number | null | undefined; name: string; children?: ReactNode }) {
  if (lat == null || lon == null) return <span className="text-xs text-muted">No location</span>
  return (
    <a href={mapsUrl(lat, lon)} target="_blank" rel="noreferrer" title={`Open ${name} in Google Maps`} className="inline-flex items-center gap-1 whitespace-nowrap text-xs font-semibold text-brand hover:underline">
      <MapPin size={12} />{children}<ExternalLink size={10} />
    </a>
  )
}

/** Small map: the lead as a red pin, nearby layouts as A, B, C, and other registered ones as grey dots. */
export function NearbyMap({ lead, points, dots = [], active = null, onPick = () => {}, leadWord = 'The lead', className }: {
  lead: { lat: number | null; lon: number | null; name: string } | null; points: MapPoint[]; dots?: Dot[]; active?: string | null; onPick?: (id: string | null) => void; leadWord?: string; className?: string
}) {
  const at = lead && lead.lat != null && lead.lon != null ? { lat: lead.lat, lon: lead.lon, name: lead.name } : null
  const placed = points.filter((p) => p.lat != null && p.lon != null)
  if (!at && placed.length === 0) return null
  return (
    <figure className={className}>
      <div className="relative z-0 isolate h-[300px] overflow-hidden rounded-2xl border border-line bg-brand-soft/40">
        <Guard><Suspense fallback={<div className="grid h-full place-items-center text-brand"><Spinner /></div>}><LeafletMap lead={at} points={placed} dots={dots} active={active} onPick={onPick} /></Suspense></Guard>
      </div>
      <figcaption className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted">
        {at && <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded-full border-2 border-white bg-[#e11d48] shadow" />{leadWord} <LocationLink lat={at.lat} lon={at.lon} name={at.name} /></span>}
        {placed.length > 0 && <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded-full border-2 border-white bg-[#2f5bff] shadow" />Nearby layouts, {placed[0].mark}{placed.length > 1 ? ` to ${placed[placed.length - 1].mark}` : ''}</span>}
        {dots.length > 0 && <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-white bg-[#64748b] shadow" />Other registered layouts</span>}
        {placed.length < points.length && <span>{points.length - placed.length} without a location</span>}
      </figcaption>
    </figure>
  )
}

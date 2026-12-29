import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { spread, type Dot, type MapPoint } from '../lib/map'

// Names come from chats and websites, so they only ever go in as text, never as HTML.
function el(cls: string, text: string): HTMLElement {
  const d = document.createElement('div')
  d.className = cls
  d.textContent = text
  return d
}

/** The map itself (loaded only when a page shows one). The lead is the red pin, layouts are lettered circles. */
export default function LeafletMap({ lead, points, dots, active, onPick }: { lead: { lat: number; lon: number; name: string } | null; points: MapPoint[]; dots: Dot[]; active: string | null; onPick: (id: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const markers = useRef<Record<string, L.Marker>>({})
  const pick = useRef(onPick)
  pick.current = onPick

  useEffect(() => {
    const m = L.map(box.current!, { scrollWheelZoom: false, dragging: !L.Browser.mobile, zoomSnap: 0.5, attributionControl: true })
    m.attributionControl.setPrefix(false)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>' }).addTo(m)
    m.setView([12.9, 80.1], 10)
    map.current = m
    const ro = new ResizeObserver(() => m.invalidateSize())
    ro.observe(box.current!)
    return () => { ro.disconnect(); m.remove(); map.current = null }
  }, [])

  // The page refreshes itself every few seconds: redraw (and re-centre) only when a position or a name really changed.
  const sig = JSON.stringify([lead, points.map((p) => [p.id, p.mark, p.name, p.lat, p.lon, p.distance_km])])
  useEffect(() => {
    const m = map.current
    if (!m) return
    const group = L.layerGroup().addTo(m)
    const at: L.LatLngTuple[] = []
    const drawn: { p: MapPoint; mk: L.Marker; root: HTMLElement; line: HTMLElement }[] = []
    markers.current = {}
    points.forEach((p) => {
      if (p.lat == null || p.lon == null) return
      at.push([p.lat, p.lon])
      const root = document.createElement('div'), line = el('pw-line', '')
      root.append(line, el('pw-mark', p.mark))
      const mk = L.marker([p.lat, p.lon], { icon: L.divIcon({ className: '', html: root, iconSize: [26, 26], iconAnchor: [13, 13] }), alt: `${p.mark}: ${p.name}` })
      mk.bindTooltip(el('', `${p.mark} · ${p.name}${p.distance_km != null ? ` · ${p.distance_km} km` : ''}`), { direction: 'top' })
      mk.on('mouseover', () => pick.current(p.id)).on('mouseout', () => pick.current(null)).addTo(group)
      markers.current[p.id] = mk
      drawn.push({ p, mk, root, line })
    })
    if (lead) {
      at.push([lead.lat, lead.lon])
      L.marker([lead.lat, lead.lon], { icon: L.divIcon({ className: '', html: el('pw-lead', ''), iconSize: [30, 38], iconAnchor: [15, 37] }), zIndexOffset: 500, alt: `Lead: ${lead.name}` })
        .bindTooltip(el('', `Lead · ${lead.name}`), { direction: 'top', offset: [0, -34] }).addTo(group)
    }
    // Letters that would cover each other or the lead move apart, with a thin line back to their exact spot.
    const settle = () => {
      const px = (lat: number, lon: number) => m.latLngToLayerPoint([lat, lon])
      const pin = lead ? px(lead.lat, lead.lon) : null
      const by = spread(drawn.map(({ p }) => { const q = px(p.lat!, p.lon!); return { x: q.x, y: q.y } }), pin ? [{ x: pin.x, y: pin.y - 22, r: 15 }, { x: pin.x, y: pin.y, r: 5 }] : [])
      drawn.forEach(({ mk, root, line }, i) => {
        const { x, y } = by[i]
        ;(root.lastElementChild as HTMLElement).style.translate = `${x}px ${y}px`
        line.style.width = `${Math.hypot(x, y)}px`
        line.style.transform = `rotate(${Math.atan2(y, x)}rad)`
        mk.getTooltip()!.options.offset = L.point(x, y - 12)
      })
    }
    if (at.length > 1) m.fitBounds(at, { padding: [34, 34], maxZoom: 15, animate: false })
    else if (at.length) m.setView(at[0], 14, { animate: false })
    settle()
    m.on('zoomend', settle)
    return () => { m.off('zoomend', settle); group.remove() }
  }, [sig]) // eslint-disable-line react-hooks/exhaustive-deps

  // Grey dots lie under the letters and do not change what part of the map is shown.
  const dotSig = JSON.stringify(dots)
  useEffect(() => {
    const m = map.current
    if (!m) return
    const group = L.layerGroup().addTo(m)
    dots.forEach((d) => L.circleMarker([d.lat, d.lon], { radius: 5, color: '#fff', weight: 1.5, fillColor: '#64748b', fillOpacity: 1 }).bindTooltip(el('', d.name), { direction: 'top' }).addTo(group))
    return () => { group.remove() }
  }, [dotSig]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    Object.entries(markers.current).forEach(([id, mk]) => {
      mk.setZIndexOffset(id === active ? 1000 : 0)
      mk.getElement()?.querySelector('.pw-mark')?.classList.toggle('pw-mark-on', id === active)
    })
  }, [active, sig])

  return <div ref={box} className="pw-map h-full w-full" role="region" aria-label="Map of the lead and the nearby layouts" />
}

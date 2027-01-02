import { useState } from 'react'
import clsx from 'clsx'
import type { NearbyItem, NearbyList, OtherItem } from '../../lib/api'
import { aboutKm, date, num } from '../../lib/format'
import { LocationLink, Mark } from '../NearbyMap'

const FIRST = 10

function Row({ r }: { r: NearbyItem }) {
  return (
    <tr>
      <td className="td"><div className="flex items-start gap-2.5">{r.mark ? <Mark>{r.mark}</Mark> : <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full bg-muted/60" />}<div className="min-w-0"><p className="font-semibold">{r.name}</p><p className="text-[11px] text-muted">{r.developer}</p></div></div></td>
      <td className="td whitespace-nowrap">{r.distance_km != null ? <><p className="font-mono">{r.distance_km} km</p><LocationLink lat={r.lat} lon={r.lon} name={r.name} children="Map" /></> : <span className="text-xs text-muted">{r.village}</span>}</td>
      <td className="td font-mono">{num(r.plots)}</td>
      <td className="td whitespace-nowrap font-mono text-xs">{date(r.registered)}</td>
      <td className="td whitespace-nowrap text-xs">{r.state === 'in' ? <span className="text-ok">{r.mark ? 'In the analysis' : 'Switched off'}</span> : r.state === 'new' ? <strong className="text-brand">New</strong> : <span className="text-muted">Not searched</span>}</td>
    </tr>
  )
}

function OtherRow({ r }: { r: OtherItem }) {
  return (
    <tr>
      <td className="td"><div className="flex items-start gap-2.5">{r.mark ? <Mark>{r.mark}</Mark> : <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full bg-muted/60" />}<div className="min-w-0"><p className="font-semibold">{r.name}</p><p className="text-[11px] text-muted">{r.developer || r.village}</p></div></div></td>
      <td className="td whitespace-nowrap"><p className="font-mono">{aboutKm(r.distance_km, r.about_km)}</p><LocationLink lat={r.lat} lon={r.lon} name={r.name} children="Map" /></td>
      <td className="td font-mono">{num(r.plots)}</td>
      <td className="td whitespace-nowrap font-mono text-xs">{r.registered ? date(r.registered) : r.year ?? '–'}</td>
      <td className="td whitespace-nowrap font-mono">{r.price ? <a className="hover:text-brand hover:underline" href={r.price_url || r.url} target="_blank" rel="noreferrer">{r.price}</a> : '–'}</td>
      <td className="td whitespace-nowrap text-xs">{r.url ? <a className="text-brand hover:underline" href={r.url} target="_blank" rel="noreferrer">{r.source === 'cmda' ? 'CMDA plan' : 'Website'}</a> : r.source === 'cmda' ? 'CMDA' : 'Website'}</td>
      <td className="td whitespace-nowrap text-xs">{r.mark ? <span className="text-ok">In the analysis</span> : r.state === 'in' ? <span className="text-ok">Switched off</span> : <span className="text-muted">Not used</span>}</td>
    </tr>
  )
}

/** Layouts that TNRERA does not have: approved by CMDA, or named on property websites. */
export function OtherLayouts({ data }: { data: NearbyList }) {
  const [all, setAll] = useState(false)
  if (!data.others_total) return null
  return (
    <section className="card p-6">
      <p className="label">Nearby layouts not in TNRERA</p>
      <p className="mt-2 text-sm">{num(data.others_total)} found within {data.radius_km} km, nearest first. They come from CMDA's approved plans and from property websites.</p>
      <p className="mt-1 text-xs text-muted">The nearest {data.max_other} join the analysis. Website ones give a price. CMDA ones have survey numbers, so they get an EC. Distances are about right: the place is worked out from the village and the survey number.</p>
      <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[640px] border-collapse"><thead><tr>{['Layout', 'Distance', 'Plots', 'Approved', 'Website ₹/sqft', 'Source', 'Used'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
        <tbody>{(all ? data.others : data.others.slice(0, FIRST)).map((r) => <OtherRow key={r.reg_no} r={r} />)}</tbody></table></div>
      {data.others.length > FIRST && <button className="mt-3 text-xs font-semibold text-brand hover:underline" onClick={() => setAll(!all)}>{all ? `Show the nearest ${FIRST}` : `Show ${data.others.length < data.others_total ? `the nearest ${data.others.length}` : `all ${data.others_total}`}`}</button>}
    </section>
  )
}

/** Every layout TNRERA has near the pin since 2020, nearest first, so nothing nearby is missed. */
export function NearbyLayouts({ data, analysed }: { data: NearbyList; analysed: boolean }) {
  const [all, setAll] = useState(false)
  const [loose, setLoose] = useState(false)
  if (!data.total) return null
  const head = <thead><tr>{['Layout', 'Distance', 'Plots', 'Registered', 'EC'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
  return (
    <section className="card p-6">
      <p className="label">All registered layouts nearby</p>
      <p className="mt-2 text-sm">{num(data.total)} layouts registered since {data.from_year} within {data.radius_km} km, nearest first.</p>
      <p className="mt-1 text-xs text-muted">{analysed && data.new > 0 ? <><strong className="text-brand">{data.new} new</strong> will be added when you press the blue button at the top. </> : null}ECs are searched for the nearest {data.max} with {data.min_plots} or more plots (Settings, Nearby layouts).</p>
      <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[520px] border-collapse">{head}<tbody>{(all ? data.rows : data.rows.slice(0, FIRST)).map((r) => <Row key={r.reg_no} r={r} />)}</tbody></table></div>
      {data.rows.length > FIRST && <button className="mt-3 text-xs font-semibold text-brand hover:underline" onClick={() => setAll(!all)}>{all ? `Show the nearest ${FIRST}` : `Show ${data.rows.length < data.total ? `the nearest ${data.rows.length}` : `all ${data.total}`}`}</button>}
      {data.unplaced_total > 0 && (
        <div className="mt-5 border-t border-line/60 pt-4">
          <button className="text-left text-sm font-semibold hover:text-brand" onClick={() => setLoose(!loose)} aria-expanded={loose}>{num(data.unplaced_total)} more in the same villages, distance not known {loose ? '−' : '+'}</button>
          <p className="mt-1 text-xs text-muted">TNRERA gives no exact map location for these (mostly 2020 to 2023), so they get no letter and no EC search.</p>
          {loose && <div className={clsx('mt-3 max-h-80 overflow-auto')}><table className="w-full min-w-[520px] border-collapse">{head}<tbody>{data.unplaced.map((r) => <Row key={r.reg_no} r={r} />)}</tbody></table></div>}
        </div>
      )}
    </section>
  )
}

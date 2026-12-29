import { useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { TrendingUp } from 'lucide-react'
import clsx from 'clsx'
import type { MonthRow, Monthly, Pace } from '../../lib/api'
import { inr, month, num } from '../../lib/format'

const FIRST = 12
const plots = (n: number) => `${num(n)} plot${n === 1 ? '' : 's'}`
const span = (n: number) => (n <= 36 ? `${n} month${n === 1 ? '' : 's'}` : `${Math.round(n / 12)} years`)
const more = 'mt-3 text-xs font-semibold text-brand hover:underline'

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return <div className="rounded-2xl border border-line p-3.5"><p className="text-xs text-muted">{label}</p><p className="display mt-1 text-3xl leading-none">{value}</p>{note && <p className="mt-1.5 text-[11px] text-muted">{note}</p>}</div>
}

/** This land's own plots at the speed nearby layouts sold: how long it takes, and the profit month by month. */
export function LandMonths({ pace, monthly }: { pace: Pace | null; monthly: Monthly }) {
  const [all, setAll] = useState(false)
  const plan = pace?.plan ?? []
  const target = pace?.target ?? 12
  const goal = target === 12 ? '1 year' : `${target} months`
  const withPrice = plan.some((r) => r.price != null)
  return (
    <section className="card p-6">
      <p className="label">Plots sold per month</p>
      {!pace?.months || !pace.each ? (
        <p className="mt-3 text-sm text-muted">{pace && !pace.each ? 'The ECs read so far show no layout sales nearby, so the speed is not known yet.' : 'Needs the land extent and an EC analysis with sales nearby.'}</p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-2 gap-3">
            <Stat label="Plots from this land" value={num(pace.plots)} note={`about ${num(pace.plot_sqft)} sqft each`} />
            <Stat label="A nearby layout sells" value={`${num(pace.each, 1)} a month`} note={`average of ${pace.layouts} layout${pace.layouts === 1 ? '' : 's'}, first ${monthly.window} months`} />
            <Stat label="All plots sold in" value={span(pace.months)} />
            <Stat label="Profit per month" value={pace.per_month ? `${num(pace.per_month, 1)}%` : '–'} note={pace.per_month ? 'total profit ÷ months' : undefined} />
          </div>
          {pace.early
            ? <p className="mt-4 flex items-start gap-2 rounded-xl border border-ok/40 bg-ok/10 p-3 text-sm"><TrendingUp size={16} className="mt-0.5 shrink-0 text-ok" /><span><strong>Sells before {goal}{pace.per_month ? ': more profit' : ''}.</strong>{pace.per_month ? ` The money comes back in ${span(pace.months)}, a pace of about ${num(pace.per_year)}% a year.` : ''}</span></p>
            : pace.months > target && <p className="mt-4 rounded-xl border border-warn/40 bg-warn/10 p-3 text-sm"><strong>Takes longer than {goal}.</strong> To sell all in {goal}, it must sell {num(Math.ceil(pace.plots / target))} plots a month.</p>}
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[380px] border-collapse">
              <thead><tr>{['Month', 'Plots sold', 'Sold so far', ...(withPrice ? ['Price / sqft', 'Profit so far'] : [])].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody>
                {(all ? plan : plan.slice(0, FIRST)).map((r) => (
                  <tr key={r.n}><td className="td font-mono">{r.n}</td><td className="td font-mono">{r.sold}</td><td className="td font-mono">{r.total} of {pace.plots}</td>
                    {withPrice && <><td className="td font-mono">{inr(r.price)}</td><td className={clsx('td font-mono', r.profit != null && r.profit < 0 && 'text-bad')}>{r.profit == null ? '–' : `${r.profit.toFixed(1)}%`}</td></>}</tr>
                ))}
              </tbody>
            </table>
          </div>
          {plan.length > FIRST && <button className={more} onClick={() => setAll(!all)}>{all ? 'Show the first 12 months' : `Show ${plan.length} months`}</button>}
          {pace.unfinished > 0 && <p className="mt-3 text-xs text-muted">Some EC searches did not finish, so the real speed may be higher.</p>}
          <p className="mt-3 text-xs text-muted">Shown for you to judge. The class goes by the total profit.</p>
        </>
      )}
    </section>
  )
}

/** What nearby layouts really sold, month by month, from their sale deeds. */
export function NearbyMonths({ monthly }: { monthly: Monthly }) {
  const [all, setAll] = useState(false)
  if (!monthly.months.length) return null
  const rows: MonthRow[] = [...monthly.months].reverse()
  const left = [monthly.no_sales > 0 && `${monthly.no_sales} with no sales yet`, monthly.unsure > 0 && `${monthly.unsure} where the count is not sure`].filter(Boolean).join(' and ')
  return (
    <div className="mt-6">
      <p className="label mb-2">Nearby sales month by month</p>
      <ResponsiveContainer width="100%" height={200}>
        <ComposedChart data={monthly.months.map((m) => ({ ...m, name: month(m.month) }))} margin={{ top: 6, right: 6, left: -12, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 5" stroke="rgb(var(--line))" vertical={false} />
          <XAxis dataKey="name" tick={{ fontSize: 10, fill: 'rgb(var(--muted))' }} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={18} />
          <YAxis yAxisId="u" tick={{ fontSize: 10, fill: 'rgb(var(--muted))' }} tickLine={false} axisLine={false} allowDecimals={false} />
          <YAxis yAxisId="p" orientation="right" tick={{ fontSize: 10, fill: 'rgb(var(--muted))' }} tickLine={false} axisLine={false} tickFormatter={(v) => `₹${v}`} />
          <Tooltip contentStyle={{ borderRadius: 14, border: '1px solid rgb(var(--line))', background: 'rgb(var(--card))', fontSize: 12 }} />
          <Bar yAxisId="u" dataKey="sold" name="Plots sold" fill="rgb(47 91 255)" radius={[4, 4, 0, 0]} maxBarSize={22} />
          <Line yAxisId="p" type="monotone" dataKey="ppsf" name="Registered price / sqft" stroke="rgb(217 119 6)" strokeWidth={2} dot={{ r: 2 }} connectNulls />
        </ComposedChart>
      </ResponsiveContainer>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[420px] border-collapse">
          <thead><tr>{['Month', 'Plots sold', 'Layouts', 'Per layout', 'Registered ₹/sqft'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
          <tbody>
            {(all ? rows : rows.slice(0, FIRST)).map((r) => (
              <tr key={r.month}><td className="td whitespace-nowrap font-mono">{month(r.month)}</td><td className="td font-mono">{r.sold}</td><td className="td font-mono">{r.layouts}</td><td className="td font-mono">{num(r.each, 1)}</td><td className="td font-mono">{inr(r.ppsf)}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > FIRST && <button className={more} onClick={() => setAll(!all)}>{all ? 'Show the last 12 months' : `Show ${rows.length} months`}</button>}
      <p className="mt-3 text-xs text-muted">From sale deeds, so the price is usually the guideline value. {left && `Left out: ${left}. `}Altogether {plots(monthly.sold)} sold in the layouts' first {monthly.window} months.</p>
    </div>
  )
}

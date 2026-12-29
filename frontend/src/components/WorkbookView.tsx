import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import clsx from 'clsx'
import type { WorkbookPreview } from '../lib/api'

type Sheet = WorkbookPreview['sheets'][number]
const STEP = 150 // rows drawn at a time; more are added while scrolling, so a long sheet opens at once
const nf = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 6 })
/** What a bare address is shown as: "Open map" for a place, else the name of the website. */
const urlText = (u: string) => (/google\.[a-z.]+\/maps|maps\.app\.goo\.gl|goo\.gl\/maps/.test(u) ? 'Open map' : u.replace(/^https?:\/\/(www\.)?/, '').split('/')[0])
const isUrl = (v: unknown): v is string => typeof v === 'string' && /^https?:\/\//.test(v)

/** White text on the dark header colours, black on the light ones. */
function inkOn(hex: string): string {
  const n = parseInt(hex, 16)
  return ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 < 140 ? '#fff' : '#111'
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(() => setW(el.clientWidth))
    setW(el.clientWidth)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w] as const
}

function SheetTable({ sheet, tall }: { sheet: Sheet; tall?: boolean }) {
  const [box, boxW] = useWidth()
  const [shown, setShown] = useState(STEP)
  const [tops, setTops] = useState<number[]>([])
  const headRows = useRef<(HTMLTableRowElement | null)[]>([])
  const more = useRef<HTMLDivElement>(null)

  const widths = useMemo(() => sheet.widths.map((w) => Math.max(34, Math.min(boxW && boxW < 640 ? 190 : 330, Math.round(w * 7.2) + 10))), [sheet, boxW])
  // the frozen columns of the Excel, as many as leave room to read the rest (on a phone that is often just the first)
  const left = useMemo(() => {
    const at: number[] = []
    let x = 0
    for (let c = 0; c < sheet.left; c++) {
      if (x + widths[c] > boxW * 0.5) break
      at.push(x)
      x += widths[c]
    }
    return at
  }, [sheet, widths, boxW])
  const { hidden, anchor } = useMemo(() => {
    const hidden = new Set<string>()
    const anchor = new Map<string, { rs: number; cs: number }>()
    for (const m of sheet.merges) {
      anchor.set(`${m.r}:${m.c}`, m)
      for (let r = 0; r < m.rs; r++) for (let c = 0; c < m.cs; c++) if (r || c) hidden.add(`${m.r + r}:${m.c + c}`)
    }
    return { hidden, anchor }
  }, [sheet])

  // one side per column: left where the texts are long, centred otherwise
  const leftCols = useMemo(() => sheet.widths.map((_, c) => sheet.rows.slice(sheet.head, 400).some((r, i) => String(r[c]?.v ?? '').length > 28 && !isUrl(r[c]?.v) && !anchor.has(`${sheet.head + i}:${c}`))), [sheet, anchor])
  const frozen = left.length ? left[left.length - 1] + widths[left.length - 1] : 0

  useLayoutEffect(() => { // header rows stay in view one under the other
    let y = 0
    const next = headRows.current.slice(0, sheet.head).map((tr) => { const at = y - 1; y += tr?.getBoundingClientRect().height ?? 0; return at }) // 1px up, so no hairline of the rows below shows on screens with odd pixel sizes
    setTops((old) => (old.length === next.length && old.every((v, i) => v === next[i]) ? old : next))
  }, [sheet, widths])
  useEffect(() => {
    const el = more.current
    if (!el || shown >= sheet.rows.length) return
    const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) setShown((n) => n + STEP) }, { root: box.current, rootMargin: '900px' })
    io.observe(el)
    return () => io.disconnect()
  }, [shown, sheet, box])

  return (
    <div ref={box} tabIndex={0} aria-label={`Sheet ${sheet.name}`} className={clsx('overflow-auto overscroll-contain border-line bg-white text-[#111]', tall ? 'min-h-0 flex-1 border-t' : 'max-h-[70vh] rounded-2xl border')}>
      <table className="border-separate border-spacing-0 text-[12px] leading-snug" style={{ tableLayout: 'fixed', width: widths.reduce((a, b) => a + b, 0), fontFamily: 'Calibri, Carlito, "Segoe UI", Arial, sans-serif' }}>
        <colgroup>{widths.map((w, i) => <col key={i} style={{ width: w }} />)}</colgroup>
        <tbody>
          {sheet.rows.slice(0, shown).map((row, r) => {
            const isHead = r < sheet.head
            return (
              <tr key={r} ref={isHead ? (el) => { headRows.current[r] = el } : undefined}>
                {row.map((c, k) => {
                  const key = `${r}:${k}`
                  if (hidden.has(key)) return null
                  const span = anchor.get(key)
                  const cs = span?.cs ?? 1
                  const pinned = k + cs <= left.length
                  const style: CSSProperties = { background: c.bg ? '#' + c.bg : '#fff', color: c.bg ? inkOn(c.bg) : undefined, fontWeight: c.b ? 700 : 400 }
                  if (isHead || pinned) {
                    style.position = 'sticky'
                    style.zIndex = (isHead ? 2 : 0) + (pinned ? 1 : 0)
                    if (isHead) style.top = tops[r] ?? 0
                    if (pinned) style.left = left[k] - 1
                  }
                  const from = (k < left.length ? left[k] : frozen) + 8
                  const wide = cs > 3 // a lead's band or a heading over many columns: its text stays in view while scrolling sideways
                  const text = isUrl(c.v) ? urlText(c.v) : typeof c.v === 'number' ? nf.format(c.v) : c.v
                  const href = c.h ?? (isUrl(c.v) ? c.v : undefined)
                  return (
                    <td key={k} rowSpan={span?.rs} colSpan={span?.cs} style={style}
                      className={clsx('border-b border-r border-[#c3c9d6] px-2 py-1.5 align-middle [overflow-wrap:anywhere]', wide || (!isHead && leftCols[k]) ? 'text-left' : 'text-center')}>
                      {href ? <a href={href} target="_blank" rel="noreferrer" className={clsx('underline-offset-2', wide ? 'sticky inline-block decoration-[#111]/40 hover:underline' : 'underline', !wide && inkOn(c.bg ?? 'FFFFFF') === '#111' && 'text-[#0b57b0]')} style={wide ? { left: from, maxWidth: boxW - from - 16 } : undefined}>{text}</a>
                        : wide ? <span className="sticky inline-block" style={{ left: from, maxWidth: boxW - from - 16 }}>{text}</span> : text}
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
      {shown < sheet.rows.length && <div ref={more} className="sticky left-0 w-40 p-3 text-xs text-[#555]">Loading more rows</div>}
    </div>
  )
}

/** Any generated workbook read in the browser: one tab per sheet, its colours, links and frozen rows as in the Excel. `tall` fills the page. */
export function WorkbookView({ data, tall }: { data: WorkbookPreview; tall?: boolean }) {
  const [i, setI] = useState(0)
  const sh = data.sheets[i] ?? data.sheets[0]
  if (!sh) return null
  return (
    <div className={clsx(tall && 'flex min-h-0 flex-1 flex-col')}>
      <div role="tablist" aria-label="Sheets" className={clsx('flex gap-1.5', tall ? 'shrink-0 overflow-x-auto px-3 py-2 sm:px-5' : 'mb-3 flex-wrap')}>
        {data.sheets.map((s, k) => (
          <button key={s.name} role="tab" aria-selected={k === i} onClick={() => setI(k)}
            className={clsx('shrink-0 whitespace-nowrap rounded-full border px-3.5 py-1.5 text-xs font-semibold transition', k === i ? 'border-brand bg-brand/10 text-brand' : 'border-line text-muted hover:text-ink')}>{s.name}</button>
        ))}
      </div>
      <SheetTable key={sh.name} sheet={sh} tall={tall} />
      {sh.truncated && <p className={clsx('text-xs text-muted', tall ? 'shrink-0 px-3 py-2 sm:px-5' : 'mt-2')}>Showing the first part of this sheet (it has {nf.format(sh.total_rows)} rows and {sh.total_cols} columns). Download the Excel for all of it.</p>}
    </div>
  )
}

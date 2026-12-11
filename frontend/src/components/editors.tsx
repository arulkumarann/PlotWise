import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import clsx from 'clsx'

/** Click-to-edit cell. Saves on Enter/blur, Escape cancels. */
export function EditableCell({
  value, type = 'text', onSave, display, className, align = 'left',
}: {
  value: string | number | null
  type?: 'text' | 'number' | 'date'
  onSave: (v: string | number | null) => void | Promise<void>
  display?: string
  className?: string
  align?: 'left' | 'center'
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => { if (editing) { ref.current?.focus(); ref.current?.select() } }, [editing])

  const commit = () => {
    setEditing(false)
    const raw = draft.trim()
    const next = raw === '' ? null : type === 'number' ? Number(raw) : raw
    if (type === 'number' && next !== null && Number.isNaN(next)) return
    if ((next ?? '') !== (value ?? '')) onSave(next)
  }
  if (editing)
    return (
      <input
        ref={ref}
        type={type}
        step="any"
        className="input !rounded-lg !px-2 !py-1 text-[13px]"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') setEditing(false) }}
      />
    )
  const shown = display ?? (value === null || value === '' ? '' : String(value))
  return (
    <button
      type="button"
      onClick={() => { setDraft(value == null ? '' : String(value)); setEditing(true) }}
      className={clsx('block min-h-[26px] w-full cursor-text rounded-lg px-1.5 py-0.5 text-[13px] transition hover:bg-brand/10', align === 'center' ? 'text-center' : 'text-left', !shown && 'text-muted/50', className)}
      title="Click to edit"
    >
      {shown || '—'}
    </button>
  )
}

/** Chips with free typing: Enter / comma / space-less paste adds, Backspace removes the last. */
export function ChipInput({ values, onChange, placeholder = 'Add…' }: { values: string[]; onChange: (v: string[]) => void; placeholder?: string }) {
  const [text, setText] = useState('')
  const add = (raw: string) => {
    const parts = raw.split(/[,;\n]/).map((s) => s.trim()).filter(Boolean)
    if (parts.length) onChange([...new Set([...values, ...parts])])
    setText('')
  }
  return (
    <div className="flex min-h-[42px] flex-wrap items-center gap-1.5 rounded-xl border border-line bg-card/80 px-2 py-1.5 focus-within:border-brand focus-within:ring-4 focus-within:ring-brand/15">
      {values.map((v) => (
        <span key={v} className="chip !py-0.5 font-mono text-[12px]">
          {v}
          <button type="button" aria-label={`Remove ${v}`} onClick={() => onChange(values.filter((x) => x !== v))} className="text-muted hover:text-bad"><X size={12} /></button>
        </span>
      ))}
      <input
        className="min-w-[90px] flex-1 bg-transparent px-1 py-1 text-sm outline-none placeholder:text-muted/70"
        value={text}
        placeholder={values.length ? '' : placeholder}
        onChange={(e) => (/[,;]$/.test(e.target.value) ? add(e.target.value) : setText(e.target.value))}
        onPaste={(e) => { const t = e.clipboardData.getData('text'); if (/[,;\n]/.test(t)) { e.preventDefault(); add(t) } }}
        onBlur={() => text && add(text)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); add(text) }
          if (e.key === 'Backspace' && !text && values.length) onChange(values.slice(0, -1))
        }}
      />
    </div>
  )
}

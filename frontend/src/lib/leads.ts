import type { EcStatus, LeadClass, LeftOut } from './api'

/** Subham's four levels, best first. The keys are older than the names. */
export const LEVELS: LeadClass[] = ['good', 'mid', 'avg', 'bad']

/** Row colours: the same as the Excel (green, yellow, orange, red, grey). `tint` is a see-through version that reads in light and dark mode. */
export const CLASS: Record<LeadClass, { label: string; fill: string; tint: string; ring: string }> = {
  good: { label: 'Best', fill: '#A8E6A1', tint: 'rgba(34,197,94,0.14)', ring: '#22c55e' },
  mid: { label: 'Economical', fill: '#FFE699', tint: 'rgba(234,179,8,0.17)', ring: '#eab308' },
  avg: { label: 'Average', fill: '#F8CBAD', tint: 'rgba(249,115,22,0.15)', ring: '#f97316' },
  bad: { label: 'Not feasible', fill: '#F4A6A6', tint: 'rgba(239,68,68,0.14)', ring: '#ef4444' },
  '': { label: 'Not classified', fill: '#E3E3E3', tint: 'rgba(148,163,184,0.13)', ring: '#94a3b8' },
}

export const EC_STATUS: Record<EcStatus, { label: string; tone: 'muted' | 'brand' | 'ok' | 'warn' | 'bad' }> = {
  none: { label: 'No analysis', tone: 'muted' },
  no_pin: { label: 'Needs a pin', tone: 'warn' },
  queued: { label: 'Ready to run', tone: 'brand' },
  preparing: { label: 'Preparing', tone: 'brand' },
  running: { label: 'Running', tone: 'brand' },
  review: { label: 'Analysed', tone: 'ok' },
  failed: { label: 'Needs attention', tone: 'bad' },
}

/** Why an EC has more sale deeds than the layout has sales. */
export function leftOut(l: LeftOut | undefined): string {
  const bits = [[l?.before, 'before this layout was registered'], [l?.other_layout, 'in other layouts on the same survey numbers'], [l?.resale, 'resales of a plot already counted']] as const
  const shown = bits.filter(([n]) => n)
  return shown.length ? `Not counted: ${shown.map(([n, why]) => `${n} ${why}`).join(', ')}` : ''
}

export const mapsUrl = (lat: number, lon: number) => `https://www.google.com/maps?q=${lat},${lon}`

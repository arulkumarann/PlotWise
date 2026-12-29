/** 0 -> A, 1 -> B ... 25 -> Z, 26 -> AA: the letter a layout has on the map, in the lists and in the Excel. */
export function letter(i: number): string {
  let s = ''
  for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + ((n - 1) % 26)) + s
  return s
}

export interface MapPoint { id: string; mark: string; name: string; lat: number | null; lon: number | null; distance_km?: number | null }

/** A registered layout that is not in the analysis: a small dot without a letter. */
export interface Dot { id: string; name: string; lat: number; lon: number }

/** Letters for a list of layouts: the included ones without the subject land, in list order (the same rule the Excel uses). */
export function marksOf<T extends { id: string; role?: string; enabled?: boolean }>(layouts: T[]): Record<string, string> {
  const out: Record<string, string> = {}
  layouts.filter((l) => l.enabled !== false && l.role !== 'subject').forEach((l, i) => { out[l.id] = letter(i) })
  return out
}

export interface Spot { x: number; y: number; r: number }

/** Markers that would cover each other (or the lead's pin) are moved apart just enough to be read. Works in screen pixels;
 *  returns how far each one moved. Zoomed in far enough, nothing overlaps and every shift is 0. */
export function spread(at: { x: number; y: number }[], fixed: Spot[] = [], r = 14): { x: number; y: number }[] {
  const p = at.map((a) => ({ ...a }))
  for (let round = 0; round < 80; round++) {
    let moved = false
    const push = (a: { x: number; y: number }, b: { x: number; y: number }, need: number, seed: number, both: boolean) => {
      let dx = a.x - b.x, dy = a.y - b.y
      let d = Math.hypot(dx, dy)
      if (d >= need - 0.5) return
      if (d < 0.01) { dx = Math.cos(seed * 2.4); dy = Math.sin(seed * 2.4); d = 1 } // the very same spot: leave in different directions
      const k = (need - d) / d / (both ? 2 : 1)
      a.x += dx * k; a.y += dy * k
      if (both) { b.x -= dx * k; b.y -= dy * k }
      moved = true
    }
    for (let i = 0; i < p.length; i++) {
      for (let j = 0; j < i; j++) push(p[i], p[j], r * 2, i, true)
      fixed.forEach((f) => push(p[i], f, r + f.r, i + 1, false))
    }
    if (!moved) break
  }
  return p.map((q, i) => ({ x: Math.round(q.x - at[i].x), y: Math.round(q.y - at[i].y) }))
}

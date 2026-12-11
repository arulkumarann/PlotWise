/** Read a latitude/longitude pair the way people paste it from Google Maps or a lead:
 *  "12.7534, 80.1837"  ·  "12.7534° N, 80.1837° E"  ·  12°45'12.2"N 80°11'01.3"E  ·  12°45'12.2, 80°11'01.3" */
export function parseLatLon(input: string): [number, number] | null {
  const s = input.replace(/[′’]/g, "'").replace(/[″”“]/g, '"').trim()
  // degrees ° minutes ' seconds " with an optional hemisphere letter
  const dms = [...s.matchAll(/(\d+(?:\.\d+)?)\s*°\s*(?:(\d+(?:\.\d+)?)\s*')?\s*(?:(\d+(?:\.\d+)?)\s*(?:"|'')?)?\s*([NSEWnsew])?/g)]
  if (dms.length >= 2) {
    const val = (m: RegExpMatchArray) => {
      const v = parseFloat(m[1]) + (m[2] ? parseFloat(m[2]) / 60 : 0) + (m[3] ? parseFloat(m[3]) / 3600 : 0)
      return m[4] && /[SWsw]/.test(m[4]) ? -v : v
    }
    return ok(val(dms[0]), val(dms[1]))
  }
  const d = s.replace(/°/g, ' ').match(/(-?\d+(?:\.\d+)?)\s*([NSns])?\s*[,\s]\s*(-?\d+(?:\.\d+)?)\s*([EWew])?/)
  if (!d) return null
  return ok(d[2] && /[Ss]/.test(d[2]) ? -parseFloat(d[1]) : parseFloat(d[1]), d[4] && /[Ww]/.test(d[4]) ? -parseFloat(d[3]) : parseFloat(d[3]))
}

const ok = (lat: number, lon: number): [number, number] | null =>
  Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? [round(lat), round(lon)] : null

const round = (v: number) => Math.round(v * 1e6) / 1e6

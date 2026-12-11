import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parseLatLon } from './geo.ts'

const near = (got: [number, number] | null, lat: number, lon: number) => {
  assert.ok(got, 'should parse')
  assert.ok(Math.abs(got[0] - lat) < 1e-4 && Math.abs(got[1] - lon) < 1e-4, `got ${got}`)
}

test('plain decimals', () => {
  near(parseLatLon('12.6251, 80.1400'), 12.6251, 80.14)
  near(parseLatLon('12.6251 80.1400'), 12.6251, 80.14)
})
test('decimal degrees with symbols and hemispheres', () => near(parseLatLon('12.7534° N, 80.1837° E'), 12.7534, 80.1837))
test('the exact text pasted from Google Maps (degrees, minutes, seconds)', () => {
  near(parseLatLon('12°45\'12.2, 80°11\'01.3"'), 12.753389, 80.183694)
  near(parseLatLon('12°45\'12.2"N 80°11\'01.3"E'), 12.753389, 80.183694)
  near(parseLatLon('12°45′12.2″N, 80°11′01.3″E'), 12.753389, 80.183694)
})
test('southern/western hemispheres are negative; nonsense is rejected', () => {
  near(parseLatLon('12.5°S, 80.1°W'), -12.5, -80.1)
  assert.equal(parseLatLon('hello'), null)
  assert.equal(parseLatLon('120.5, 80.1'), null)
})

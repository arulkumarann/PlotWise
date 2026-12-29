import { test } from 'node:test'
import assert from 'node:assert/strict'
import { letter, marksOf, spread } from './map.ts'

test('letters run A to Z, then AA', () => {
  assert.deepEqual([0, 1, 25, 26, 27, 52].map(letter), ['A', 'B', 'Z', 'AA', 'AB', 'BA'])
})

test('the subject land and layouts left out get no letter, and do not use one up', () => {
  assert.deepEqual(marksOf([{ id: 's', role: 'subject' }, { id: 'a', role: 'peer' }, { id: 'off', role: 'peer', enabled: false }, { id: 'b', role: 'peer', enabled: true }]), { a: 'A', b: 'B' })
})

test('markers that do not touch stay exactly where they are', () => {
  assert.deepEqual(spread([{ x: 0, y: 0 }, { x: 60, y: 0 }], [{ x: 0, y: 80, r: 15 }]), [{ x: 0, y: 0 }, { x: 0, y: 0 }])
})

test('markers on top of each other, and of the lead, end up apart', () => {
  const at = [{ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 3, y: 1 }, { x: -12, y: 4 }, { x: 8, y: -30 }, { x: 0, y: 0 }]
  const lead = [{ x: 0, y: -22, r: 15 }, { x: 0, y: 0, r: 4 }]
  const now = spread(at, lead).map((s, i) => ({ x: at[i].x + s.x, y: at[i].y + s.y }))
  now.forEach((a, i) => {
    now.slice(0, i).forEach((b) => assert.ok(Math.hypot(a.x - b.x, a.y - b.y) > 25, 'two letters overlap'))
    assert.ok(Math.hypot(a.x, a.y + 22) > 26, 'a letter covers the lead')
  })
})

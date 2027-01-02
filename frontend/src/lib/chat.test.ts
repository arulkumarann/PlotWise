import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chatStart } from './chat.ts'

const m = (id: string, ts: string, evidence = false) => ({ id, ts, evidence })

test('the chat opens at the first message of the newest group used for the lead', () => {
  const chat = [m('a', '2026-12-01T10:00:00', true), m('b', '2026-12-01T10:01:00'), m('c', '2026-12-20T09:00:00', true), m('d', '2026-12-20T09:30:00'), m('e', '2026-12-20T11:00:00', true), m('f', '2026-12-28T11:00:00')]
  assert.equal(chatStart(chat), 'c')
  assert.equal(chatStart(chat.slice(0, 2)), 'a')
})

test('with no used message it opens at the latest one', () => {
  assert.equal(chatStart([m('a', '2026-12-01T10:00:00'), m('b', '2026-12-02T10:00:00')]), 'b')
  assert.equal(chatStart([]), '')
})

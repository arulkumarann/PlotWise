/** Messages further apart than this were sent on another occasion. */
const GAP_MS = 12 * 3600 * 1000

/** Where the chat of a lead opens: the first message of the newest group that was used for the lead, or the latest message when none was. */
export function chatStart(messages: { id: string; ts: string; evidence: boolean }[]): string {
  const used = messages.filter((m) => m.evidence)
  if (used.length === 0) return messages.length ? messages[messages.length - 1].id : ''
  let i = used.length - 1
  while (i > 0 && Date.parse(used[i].ts) - Date.parse(used[i - 1].ts) <= GAP_MS) i--
  return used[i].id
}

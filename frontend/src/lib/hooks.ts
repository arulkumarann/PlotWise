import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { API, api, type LiveState, type LogEvent } from './api'
import { withToken } from './auth'

const ACTIVE = new Set(['preparing', 'running'])

export function useMeta() {
  return useQuery({ queryKey: ['meta'], queryFn: api.meta, refetchInterval: 4000 })
}

export function useAnalyses() {
  return useQuery({
    queryKey: ['analyses'],
    queryFn: api.analyses,
    refetchInterval: (q) => (q.state.data?.some((a) => ACTIVE.has(a.status)) ? 2000 : 8000),
  })
}

export function useAnalysis(id: string) {
  return useQuery({
    queryKey: ['analysis', id],
    queryFn: () => api.analysis(id),
    refetchInterval: (q) => (q.state.data && (ACTIVE.has(q.state.data.analysis.status) || q.state.data.running) ? 1500 : false),
  })
}

export function useCaptchas() {
  return useQuery({ queryKey: ['captchas'], queryFn: api.captchas, refetchInterval: 1200, refetchIntervalInBackground: true })
}

/** Live log + state for one analysis over SSE (falls back to polling the log if the stream drops). */
export function useAnalysisStream(id: string | undefined) {
  const qc = useQueryClient()
  const [events, setEvents] = useState<LogEvent[]>([])
  const [live, setLive] = useState<LiveState | null>(null)
  const [connected, setConnected] = useState(false)
  const lastId = useRef(0)

  useEffect(() => {
    if (!id) return
    setEvents([])
    setLive(null)
    lastId.current = 0
    let es: EventSource | null = null
    let poll: number | undefined
    let closed = false

    const push = (e: LogEvent) => {
      if (e.id <= lastId.current) return
      lastId.current = e.id
      setEvents((prev) => [...prev.slice(-399), e])
    }
    const open = () => {
      es = new EventSource(withToken(`${API}/api/analyses/${id}/events?since=${lastId.current}`))
      es.onopen = () => setConnected(true)
      es.addEventListener('log', (m) => push(JSON.parse((m as MessageEvent).data)))
      es.addEventListener('state', (m) => {
        const s = JSON.parse((m as MessageEvent).data) as LiveState
        setLive(s)
        qc.invalidateQueries({ queryKey: ['analysis', id] })
        qc.invalidateQueries({ queryKey: ['captchas'] })
      })
      es.onerror = () => {
        setConnected(false)
        es?.close()
        if (!closed) {
          poll = window.setTimeout(async () => {
            try { (await api.log(id, lastId.current)).forEach(push) } catch { /* offline */ }
            if (!closed) open()
          }, 2500)
        }
      }
    }
    open()
    return () => {
      closed = true
      es?.close()
      window.clearTimeout(poll)
    }
  }, [id, qc])

  return { events, live, connected }
}

/** Title badge + optional desktop notification when CAPTCHAs are waiting. */
export function useCaptchaAlerts(count: number) {
  const prev = useRef(0)
  useEffect(() => {
    document.title = count > 0 ? `(${count}) CAPTCHA waiting — PlotWise` : 'PlotWise — land market analysis'
    if (count > prev.current && 'Notification' in window && Notification.permission === 'granted' && document.hidden) {
      new Notification('PlotWise needs a CAPTCHA', { body: `${count} waiting in the queue`, icon: '/pwa-192.png', tag: 'pw-captcha' })
    }
    prev.current = count
  }, [count])
}

export function useOnline() {
  const [on, setOn] = useState(navigator.onLine)
  useEffect(() => {
    const up = () => setOn(true)
    const down = () => setOn(false)
    window.addEventListener('online', up)
    window.addEventListener('offline', down)
    return () => {
      window.removeEventListener('online', up)
      window.removeEventListener('offline', down)
    }
  }, [])
  return on
}

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(t)
  }, [value, ms])
  return v
}

import { announceSignedOut, clearToken, getToken, withToken } from './auth'

export const API = ((import.meta.env.VITE_API_URL as string | undefined) ?? '').replace(/\/$/, '')

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (init.body && !(init.body instanceof FormData)) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(API + path, { ...init, headers: { ...headers, ...(init.headers as Record<string, string>) } })
  } catch {
    throw new ApiError('Cannot reach the PlotWise server. Check your internet. If that is fine the server is restarting: try again in a minute', 0)
  }
  if (res.status === 401 && path !== '/api/auth/login') {
    clearToken()
    announceSignedOut()
  }
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
    } catch { // no reason from PlotWise itself
      if (res.status >= 502 && res.status <= 504) msg = 'The PlotWise server did not answer. It may be restarting: try again in a minute'
      else if (res.status === 500) msg = 'Something went wrong on the PlotWise server. Try again in a minute'
    }
    throw new ApiError(msg, res.status)
  }
  return res.json() as Promise<T>
}

const body = (b: unknown) => JSON.stringify(b)

// ------------------------------------------------------------------ types
export interface Analysis {
  id: string; name: string; subject_name: string; subject_lat: number | null; subject_lon: number | null
  radius_km: number; status: string; stage: string; stage_progress: number; progress: number
  area_price?: Partial<WebPrices> | null
  overrides: Record<string, unknown>; error: string; created_at: string; updated_at: string
  layout_count?: number; entries_count?: number; pending_captchas?: number
}
export interface PlanVillage { village: string; surveys: string[] }
export interface PlanEntry {
  zone: string; district: string; sro: string; villages: PlanVillage[]; confidence: number; note: string
  alternatives: { zone: string; district: string; sro: string; village: string; score: number }[]
}
export interface WebListing { ppsf: number; sqft: number | null; total: number | null; place: string; site: string; url: string }
export interface WebPrices { median: number | null; low: number | null; high: number | null; n: number; sites: string[]; listings: WebListing[]; at?: string | null; places?: string[]; error?: string; wider?: { village: string; km: number | null }[] }
/** Plot sales in the EC that are not counted for the layout. */
export interface LeftOut { before?: number; other_layout?: number; resale?: number }
export interface Metrics {
  no_data?: boolean; no_portal_data?: boolean; left_out?: LeftOut; unsure?: boolean; partial?: boolean; months?: Record<string, number>
  units?: Record<string, number>; ppsf?: Record<string, number>; total_sold?: number; avg_ppsf?: number | null
  first_sale?: string | null; last_sale?: string | null; size_range?: string; sold_sqft?: number; total_value?: number
}
/** Something wrong with a layout's details, found before its EC is searched. stop = it is not searched until this is corrected. */
export interface Problem { level: 'stop' | 'check'; text: string }
/** A period (dates as YYYY-MM-DD) without EC data. sales = plots may have been sold then; retry = another run can bring it. */
export interface Gap { start: string; end: string; why: string; retry: boolean; sales: boolean }
export interface Layout {
  id: string; analysis_id: string; role: 'peer' | 'subject'; sort: number; enabled: boolean; source: string; status: string
  developer: string; project_name: string; phase: string; city: string; region: string; micro_market: string
  project_type: string; current_status: string; launched_sqft: number | null; launched_units: number | null
  unsold_units: number | null; unit_size_range: string; launch_bsp: number | null; current_bsp: string
  absorbed_pct: number | null; launch_date: string | null; completion_date: string | null
  lat: number | null; lon: number | null; distance_km: number | null; village: string; taluk: string; district: string
  rera_no: string; survey_numbers: string[]; plan: PlanEntry[]; provenance: Record<string, { source: string; confidence?: number; url?: string }>
  notes: string; metrics: Metrics
  ec_window?: { start: string; end: string; why: string }
  problems?: Problem[]
  gaps?: Gap[]
}
export interface ECTask {
  id: string; layout_id: string; zone: string; district: string; sro: string; items: { village: string; survey: string; sub?: string }[]
  start_date: string; end_date: string
  status: string; attempts: number; message: string; entry_count: number; has_pdf: boolean
  parent_id: string; part: string
}
export interface StageDef { key: string; label: string; weight: number }
export interface Detail {
  analysis: Analysis; layouts: Layout[]; tasks: ECTask[]; stages: StageDef[]
  entries_count: number; pending_captchas: number; running: boolean
}
export interface ECEntryRow {
  id: string; layout_id: string; serial: number; doc_no: string; nature: string; reg_date: string | null
  executants: string[]; claimants: string[]; executants_en: string[]; claimants_en: string[]
  consideration: number | null; market_value: number | null; property_type: string; area_sqft: number | null
  plot_nos: string[]; price_per_sqft: number | null; is_first_sale: boolean; overridden: boolean; village: string
  survey_extent: string; layout_name: string
  own?: '' | 'counted' | 'name' | 'promoter' | 'survey'  // why it is about this layout; '' = something else on the same survey number
}
export interface CaptchaItem {
  id: string; analysis_id: string; analysis_name: string; label: string; attempt: number; created_at: string
}
export interface LogEvent { id: number; ts: string; stage: string; level: 'info' | 'warn' | 'error' | 'ok'; message: string; data: Record<string, unknown> }
export interface LiveState { status: string; stage: string; stage_progress: number; progress: number; error: string; pending_captchas: number }
export interface SettingSpec {
  key: string; group: string; label: string; type: 'text' | 'number' | 'bool' | 'select'; default: unknown
  options?: string[]; min?: number; max?: number; help?: string
}
export interface Meta {
  stages: StageDef[]
  env: { gemini: boolean; tngis_credentials: boolean; tngis_calibrated: boolean; web_providers: string[]; web_active: string; gemini_grounding: 'ok' | 'quota' }
  counts: { rera: number; geo: number; cmda: number; cmda_left: number; other: number; web: number }
  sync: Record<'rera' | 'geo' | 'cmda', { running: boolean; message: string; updated: string | null; error: string }>
}
export interface ReraItem {
  reg_no: string; project_name: string; developer: string; village: string; taluk: string; district: string
  plots: number | null; lat: number | null; lon: number | null; reg_date: string | null; survey_numbers: string[]
  distance_km: number | null; score: number | null; suggested?: boolean
}
export interface LayoutInput {
  project_name: string; role?: string; source?: string; developer?: string; village?: string; taluk?: string
  district?: string; rera_no?: string; lat?: number | null; lon?: number | null; survey_numbers?: string[]
}

// ------------------------------------------------------------------ leads
export type LeadClass = 'good' | 'mid' | 'avg' | 'bad' | ''  // Best, Economical, Average, Not feasible
/** The profit sum of an outright land. Costs and prices are per sqft of plot, land prices per acre. */
export interface Profit {
  pct: number; cls: LeadClass; land_cost: number; dev_cost: number; total_cost: number; sell: number; ask_per_acre: number; saleable_per_acre: number
  levels: { cls: LeadClass; label: string; profit: number; sell_at: number; max_per_acre: number | null }[]
}
/** This land at the speed of nearby layouts. Leads analysed long ago may lack the newer parts until they are worked out again. */
export interface Pace {
  plots: number; plot_sqft: number; sold_nearby: number; quarters: number; unfinished: number
  layouts?: number; each?: number | null; months?: number | null; per_month?: number | null; per_year?: number | null; early?: boolean | null; target?: number
  plan?: { n: number; sold: number; total: number; price: number | null; profit: number | null }[]
}
export interface MonthRow { month: string; sold: number; layouts: number; each: number | null; ppsf: number | null }
export interface Monthly { each: number | null; layouts: number; no_sales: number; unsure: number; sold: number; window: number; months: MonthRow[] }
export interface NearbyItem {
  reg_no: string; name: string; developer: string; plots: number | null; registered: string | null; village: string; distance_km: number | null
  lat: number | null; lon: number | null; mark: string; state: 'in' | 'new' | ''
}
/** A layout that is not on TNRERA's list: approved by CMDA, or named on websites. Its place on the map is about right. */
export interface OtherItem extends NearbyItem { source: 'cmda' | 'web'; url: string; about_km: number | null; year: number | null; surveys: number; price: string; price_url: string }
export interface NearbyList { max_other: number; others: OtherItem[]; others_total: number; from_year: number; radius_km: number; max: number; min_plots: number; total: number; new: number; rows: NearbyItem[]; unplaced: NearbyItem[]; unplaced_total: number }
export type EcStatus = 'none' | 'no_pin' | 'queued' | 'preparing' | 'running' | 'review' | 'failed'
export interface Lead {
  title: string  // the name of the area, without numbers
  title_size: string  // size and area: where two lands of one area must be told apart
  place: string
  doubles: { id: string; title: string; from: string; analysed: boolean }[]  // the same land sent by other people
  id: string; contact: string; created_at: string; updated_at: string; first_msg_at: string | null; last_msg_at: string | null
  mediator_name: string; mobile: string; party_type: string; mode: string; deal_type: string; land_extent: string; land_details: string
  road_width: string; frontage: string; price_terms: string; pin_url: string; vc_remarks: string; meeting_schedule: string; notes: string
  extent_sqft: number | null; ask_per_sqft: number | null; landowner_share_pct: number | null; advance_inr: number | null
  lat: number | null; lon: number | null; pin_source: string
  pin_options: { lat: number | null; lon: number | null; url: string }[]  // several locations came together: one has to be chosen
  pin_moved: boolean  // the pin is not where the analysis was made
  analysis_id: string; ec_status: EcStatus; ec_note: string
  ec_hold: boolean  // its analysis was deleted by a person: in automatic mode it waits for Run
  lead_class: LeadClass; class_by: string; class_reason: string; classified_at: string | null
  archived: boolean; offer_count: number; msg_count: number; edited: string[]; confidence: number | null
  class_label: string; repeat: boolean; pin_link: string; analysis_status: string; analysis_progress: number
  unfinished_searches: number; price_source: 'web' | ''; price_error?: string
  needs: string; ratio_pct: number | null; market_ppsf: number | null; profit: Profit | null; needed?: Needed | null; pace: Pace | null
}
export interface LeadsSummary {
  total: number; by_class: Record<string, number>; by_ec: Record<string, number>; by_deal: Record<string, number>
  repeat: number; new_week: number; archived: number; pending_senders: number
  extract: { running: boolean; at: string | null; error: string; stats: Record<string, number>; gemini: boolean; auto: boolean; total: number; done: number; current: string; started_at: string | null }
  worker: { alive: boolean; enabled: boolean; started_at: string | null; last_pass_at: string | null; passes: number; last_error: string }
  ec_mode: 'queue' | 'auto'; max_parallel_ec: number; rera_layouts: number; messages: number
  web_error?: string  // the search account does not work: no credit or a wrong key
  media: { configured: boolean; pending: number; ok: number; expired: number; failed: number; placeholder: number }
}
export interface JinaKey { name: string; left: number | null; state: 'in_use' | 'ready' | 'used_up' | 'refused'; checked_at: number | null }
export interface OwnSearch { installed: boolean; running: boolean; error: string }
export interface LogLine { id: number; ts: string; kind: 'read' | 'media' | 'pin' | 'ec' | 'system'; level: 'info' | 'ok' | 'warn' | 'error'; message: string; ref: string }
export interface LeadMessage {
  id: string; direction: 'in' | 'out'; ts: string; type: string; text: string; lat: number | null; lon: number | null
  media_status: string; media_mime: string; media_error: string; media_url: string; evidence: boolean
}
/** The nearby plot price is not known: what plots would have to sell at for each level. */
export interface Needed { land_cost: number; dev_cost: number; total_cost: number; ask_per_acre: number; saleable_per_acre: number; levels: { cls: LeadClass; label: string; profit: number; sell_at: number }[] }
export interface LeadDetail {
  lead: Lead
  bench: { market_ppsf: number | null; price_source?: 'web' | ''; web?: WebPrices; unfinished?: number; layouts: number; units_recent: number; window_quarters: number } | null
  facts: string[]
  analysis: null | {
    id: string; name: string; status: string; stage: string; progress: number; error: string; radius_km: number; running: boolean
    layouts: { id: string; name: string; developer: string; distance_km: number | null; units: number | null; registered: string | null; sold: number | null; unsure: boolean; left_out: LeftOut; per_month: number | null; current_bsp: string; last_sale: string | null; role: string; lat: number | null; lon: number | null; problems?: Problem[]; gaps?: Gap[]; no_portal_data?: boolean; other?: 'cmda' | 'web' | ''; price_only?: boolean; about_km?: number | null; year?: number | null }[]
    monthly: Monthly
  }
  contact: { wa_id: string; profile_name: string; book_name: string }
  messages: LeadMessage[]
  classes: { cls: LeadClass; label: string; fill: string }[]
}
export interface SheetData {
  columns: { label: string; key: string; width: number }[]
  rows: { id: string; cls: LeadClass; fill: string; cells: (string | number)[]; analysis_id: string }[]
  legend: { cls: LeadClass; label: string; fill: string }[]
}
export interface WorkbookCell { v: string | number; bg?: string; b?: boolean; h?: string }
export interface WorkbookPreview {
  sheets: { name: string; rows: WorkbookCell[][]; merges: { r: number; c: number; rs: number; cs: number }[]; truncated: boolean; total_rows: number; total_cols: number; head: number; left: number; widths: number[] }[]
}
export interface ExcelView extends WorkbookPreview { kind: 'leads' | 'final'; title: string; file: string; at: string }
export interface ShareLink { kind: 'leads' | 'final'; enabled: boolean; path: string; view: string; created_at: string }
export interface Shares { links: ShareLink[]; leads: number; analysed: number }
export interface LeadFilters { cls?: string; status?: string; deal?: string; q?: string; archived?: boolean }
const qs = (f: LeadFilters) => {
  const p = new URLSearchParams()
  Object.entries(f).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== false) p.set(k, String(v)) })
  const s = p.toString()
  return s ? `?${s}` : ''
}

// ------------------------------------------------------------------ calls
export const api = {
  authStatus: () => req<{ required: boolean; authenticated: boolean }>('/api/auth/status'),
  login: (username: string, password: string) =>
    req<{ token: string; required: boolean }>('/api/auth/login', { method: 'POST', body: body({ username, password }) }),
  meta: () => req<Meta>('/api/meta'),
  settings: () => req<{ schema: SettingSpec[]; values: Record<string, unknown> }>('/api/settings'),
  saveSettings: (v: Record<string, unknown>) => req<{ schema: SettingSpec[]; values: Record<string, unknown>; rechecked?: number }>('/api/settings', { method: 'PUT', body: body(v) }),
  resetSettings: () => req<{ schema: SettingSpec[]; values: Record<string, unknown>; rechecked?: number }>('/api/settings/reset', { method: 'POST' }),
  dataStatus: () => req<Pick<Meta, 'counts' | 'sync'>>('/api/data/status'),
  startSync: (kind: 'rera' | 'geo' | 'cmda') => req<{ ok: boolean }>(`/api/data/${kind}/sync`, { method: 'POST' }),

  analyses: () => req<Analysis[]>('/api/analyses'),
  analysis: (id: string) => req<Detail>(`/api/analyses/${id}`),
  createAnalysis: (b: unknown) => req<Detail>('/api/analyses', { method: 'POST', body: body(b) }),
  patchAnalysis: (id: string, b: unknown) => req<Detail>(`/api/analyses/${id}`, { method: 'PATCH', body: body(b) }),
  deleteAnalysis: (id: string) => req<{ ok: boolean }>(`/api/analyses/${id}`, { method: 'DELETE' }),
  prepare: (id: string) => req<{ ok: boolean }>(`/api/analyses/${id}/prepare`, { method: 'POST' }),
  run: (id: string, fresh = false) => req<{ ok: boolean }>(`/api/analyses/${id}/run${fresh ? '?fresh=true' : ''}`, { method: 'POST' }),
  refreshWebsites: (id: string) => req<{ ok: boolean }>(`/api/analyses/${id}/websites`, { method: 'POST' }),
  cancel: (id: string) => req<{ ok: boolean }>(`/api/analyses/${id}/cancel`, { method: 'POST' }),
  recompute: (id: string) => req<Detail>(`/api/analyses/${id}/recompute`, { method: 'POST' }),
  log: (id: string, since = 0) => req<LogEvent[]>(`/api/analyses/${id}/log?since=${since}`),
  entries: (id: string, layoutId?: string) => req<ECEntryRow[]>(`/api/analyses/${id}/entries${layoutId ? `?layout_id=${layoutId}` : ''}`),
  addLayout: (id: string, l: LayoutInput) => req<Detail>(`/api/analyses/${id}/layouts`, { method: 'POST', body: body(l) }),
  patchLayout: (id: string, b: Partial<Layout>) => req<Layout>(`/api/layouts/${id}`, { method: 'PATCH', body: body(b) }),
  deleteLayout: (id: string) => req<{ ok: boolean }>(`/api/layouts/${id}`, { method: 'DELETE' }),
  putPlan: (id: string, plan: PlanEntry[]) => req<Layout>(`/api/layouts/${id}/plan`, { method: 'PUT', body: body(plan) }),
  patchEntry: (id: string, b: Partial<ECEntryRow>) => req<{ entry: ECEntryRow; layout: Layout }>(`/api/entries/${id}`, { method: 'PATCH', body: body(b) }),
  uploadEC: (layoutId: string, file: File) => {
    const f = new FormData()
    f.append('file', file)
    return req<{ entries: number; village: string; sro: string }>(`/api/layouts/${layoutId}/ec-upload`, { method: 'POST', body: f })
  },
  ecFileUrl: (taskId: string) => withToken(`${API}/api/ec-files/${taskId}`),
  exportUrl: (id: string) => withToken(`${API}/api/analyses/${id}/export.xlsx`),

  leads: (f: LeadFilters = {}) => req<Lead[]>(`/api/leads${qs(f)}`),
  leadsSummary: () => req<LeadsSummary>('/api/leads/summary'),
  leadsSheet: (f: LeadFilters = {}) => req<SheetData>(`/api/leads/preview${qs(f)}`),
  leadsExportUrl: (f: LeadFilters = {}) => withToken(`${API}/api/leads/export.xlsx${qs(f)}`),
  finalExportUrl: () => withToken(`${API}/api/leads/final.xlsx`),
  shares: () => req<Shares>('/api/share'),
  renewShare: (kind: string) => req<ShareLink>(`/api/share/${kind}`, { method: 'POST' }),
  turnOffShare: (kind: string) => req<ShareLink>(`/api/share/${kind}`, { method: 'DELETE' }),
  shareView: (kind: string) => req<ExcelView>(`/api/share/${kind}/view`),
  publicView: (token: string) => req<ExcelView>(`/api/public/${encodeURIComponent(token)}/view`),
  publicFileUrl: (token: string, file: string) => `${API}/api/public/${encodeURIComponent(token)}/${file}`,
  /** The full public address of a shared Excel. It carries no login: the address itself is the key. */
  publicUrl: (path: string) => `${API || window.location.origin}${path}`,
  extractLeads: () => req<{ ok: boolean; pending: number }>('/api/leads/extract', { method: 'POST' }),
  leadLog: (f: { kind?: string; level?: string; limit?: number } = {}) => req<LogLine[]>(`/api/leads/log${qs(f as LeadFilters)}`),
  lead: (id: string) => req<LeadDetail>(`/api/leads/${id}`),
  leadNearby: (id: string) => req<NearbyList>(`/api/leads/${id}/nearby`),
  patchLead: (id: string, b: Partial<Lead>) => req<{ lead: Lead; warnings: string[] }>(`/api/leads/${id}`, { method: 'PATCH', body: body(b) }),
  runLeadEc: (id: string, fresh = false) => req<{ ok: boolean; message: string }>(`/api/leads/${id}/ec${fresh ? '?fresh=true' : ''}`, { method: 'POST' }),
  jinaKeys: () => req<JinaKey[]>('/api/jina-keys'),
  ownSearch: () => req<OwnSearch>('/api/own-search'),
  checkOwnSearch: () => req<{ results: number; seconds: number; error: string; status: OwnSearch }>('/api/own-search/check', { method: 'POST' }),
  checkJinaKeys: () => req<JinaKey[]>('/api/jina-keys/check', { method: 'POST' }),
  clearLead: (id: string, what: 'ec' | 'web' | 'all') => req<{ ok: boolean; message: string }>(`/api/leads/${id}/clear`, { method: 'POST', body: body({ what }) }),
  deleteLeads: (ids: string[], withAnalysis: boolean) => req<{ deleted: number; analyses: number }>('/api/leads/delete', { method: 'POST', body: body({ ids, with_analysis: withAnalysis }) }),
  setLeadClass: (id: string, cls: string, reason = '') => req<{ lead: Lead }>(`/api/leads/${id}/class`, { method: 'POST', body: body({ cls, reason }) }),
  analysisPreview: (id: string) => req<WorkbookPreview>(`/api/analyses/${id}/preview`),
  mediaUrl: (path: string) => withToken(`${API}${path}`),

  captchas: () => req<CaptchaItem[]>('/api/captchas'),
  captchaImage: (id: string, nonce: string | number = '') => withToken(`${API}/api/captchas/${id}/image${nonce !== '' ? `?k=${nonce}` : ''}`),
  solve: (id: string, text: string) => req<{ ok: boolean }>(`/api/captchas/${id}/solve`, { method: 'POST', body: body({ text }) }),
  refreshCaptcha: (id: string) => req<{ ok: boolean }>(`/api/captchas/${id}/refresh`, { method: 'POST' }),
  skipCaptcha: (id: string) => req<{ ok: boolean }>(`/api/captchas/${id}/skip`, { method: 'POST' }),

  reraSearch: (q: string) => req<ReraItem[]>(`/api/rera/search?q=${encodeURIComponent(q)}`),
  reraNearby: (lat: number, lon: number, radius: number) => req<ReraItem[]>(`/api/rera/nearby?lat=${lat}&lon=${lon}&radius=${radius}`),
  suggestGemini: (b: { area: string; lat: number | null; lon: number | null; radius_km: number }) =>
    req<{ name: string; developer?: string | null; village?: string | null; note?: string | null }[]>('/api/suggest/gemini', { method: 'POST', body: body(b) }),
  zones: () => req<{ id: string; name: string }[]>('/api/geo/zones'),
  districts: (zone: string) => req<{ id: string; name: string }[]>(`/api/geo/districts?zone=${encodeURIComponent(zone)}`),
  sros: (zone: string, district: string) => req<{ id: string; name: string }[]>(`/api/geo/sros?zone=${encodeURIComponent(zone)}&district=${encodeURIComponent(district)}`),
  villages: (zone: string, district: string, sro: string) =>
    req<{ id: string; name: string }[]>(`/api/geo/villages?zone=${encodeURIComponent(zone)}&district=${encodeURIComponent(district)}&sro=${encodeURIComponent(sro)}`),
}

const KEY = 'plotwise_token'

export const getToken = (): string => localStorage.getItem(KEY) ?? ''
export const setToken = (t: string) => localStorage.setItem(KEY, t)
export const clearToken = () => localStorage.removeItem(KEY)

/** A 401 anywhere in the app tells the sign-in gate to show the form again. */
export const UNAUTH_EVENT = 'plotwise:unauth'
export const announceSignedOut = () => window.dispatchEvent(new Event(UNAUTH_EVENT))

/** Adds the token to an address that a browser opens itself (image, download, PDF tab, event stream). */
export function withToken(url: string): string {
  const t = getToken()
  if (!t) return url
  return url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(t)
}

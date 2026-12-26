import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

type Theme = 'light' | 'dark'
const Ctx = createContext<{ theme: Theme; toggle: () => void }>({ theme: 'light', toggle: () => {} })

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.getAttribute('data-theme') as Theme) || 'light')
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    document.querySelector('meta[name=theme-color]')?.setAttribute('content', theme === 'dark' ? '#0b1030' : '#2f5bff')
  }, [theme])
  return <Ctx.Provider value={{ theme, toggle: () => setTheme((t) => {
    const next: Theme = t === 'dark' ? 'light' : 'dark'
    localStorage.setItem('pw-theme-choice', next)  // remembered only when someone picks it; light is the default
    return next
  }) }}>{children}</Ctx.Provider>
}

export const useTheme = () => useContext(Ctx)

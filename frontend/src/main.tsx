import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router-dom'
import { registerSW } from 'virtual:pwa-register'
import App from './App'
import { ToastProvider } from './components/ui'
import { ThemeProvider } from './lib/theme'
import './index.css'

const qc = new QueryClient({
  defaultOptions: { queries: { staleTime: 1500, retry: 1, refetchOnWindowFocus: true } },
})

// The app is saved on the device so it opens fast; a tab left open would keep showing the old version after an update.
// Look for a new one every minute and when the tab is opened again (it then reloads by itself), but never while something is being typed.
const typing = () => ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName ?? '')
registerSW({
  immediate: true,
  onRegisteredSW: (_url, reg) => {
    if (!reg) return
    const look = () => { if (!document.hidden && !typing() && navigator.onLine) reg.update().catch(() => { /* offline or mid-deploy: next time */ }) }
    window.setInterval(look, 60_000)
    document.addEventListener('visibilitychange', look)
  },
})

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </ToastProvider>
      </QueryClientProvider>
    </ThemeProvider>
  </React.StrictMode>,
)

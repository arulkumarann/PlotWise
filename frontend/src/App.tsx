import { lazy, Suspense } from 'react'
import { Link, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/AppShell'
import { AuthGate } from './components/AuthGate'
import { Spinner } from './components/ui'
import Landing from './pages/Landing'

const Leads = lazy(() => import('./pages/Leads'))
const LeadDetail = lazy(() => import('./pages/LeadDetail'))
const Logs = lazy(() => import('./pages/Logs'))
const Analyses = lazy(() => import('./pages/Analyses'))
const NewAnalysis = lazy(() => import('./pages/NewAnalysis'))
const AnalysisDetail = lazy(() => import('./pages/AnalysisDetail'))
const Captchas = lazy(() => import('./pages/Captchas'))
const DataPage = lazy(() => import('./pages/DataPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))
const ExcelPage = lazy(() => import('./pages/ExcelPage'))

const Loading = () => (
  <div className="grid h-60 place-items-center text-brand"><Spinner className="!h-6 !w-6" /></div>
)

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/view/:token" element={<ExcelPage />} />
        <Route path="/app/excel/:kind" element={<AuthGate><ExcelPage inside /></AuthGate>} />
        <Route path="/app" element={<AuthGate><AppShell /></AuthGate>}>
          <Route index element={<Leads />} />
          <Route path="leads/:id" element={<LeadDetail />} />
          <Route path="logs" element={<Logs />} />
          <Route path="analyses" element={<Analyses />} />
          <Route path="new" element={<NewAnalysis />} />
          <Route path="a/:id" element={<AnalysisDetail />} />
          <Route path="captchas" element={<Captchas />} />
          <Route path="data" element={<DataPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
        <Route
          path="*"
          element={
            <div className="grid min-h-screen place-items-center text-center">
              <div>
                <p className="display text-7xl">404</p>
                <p className="mt-2 text-muted">That page does not exist.</p>
                <Link to="/app" className="btn btn-primary mt-6">Open the app</Link>
              </div>
            </div>
          }
        />
      </Routes>
    </Suspense>
  )
}

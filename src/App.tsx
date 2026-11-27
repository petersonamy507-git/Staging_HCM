import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { AppShell } from './components/layout/AppShell'
import { DevToolsGuard } from './components/ui/DevToolsGuard'
import { ErrorBoundary } from './components/ui/ErrorBoundary'
import { LoadingBar } from './components/ui/LoadingBar'
import { SelectSearch } from './components/ui/SelectSearch'
import { ModalHost } from './components/modals/ModalHost'
import { CatalogPage, ModuleIndex } from './components/pages/CatalogPage'
import { DashboardPage } from './components/pages/DashboardPage'
import { ReportsPage } from './components/pages/ReportsPage'
import { SetupPasswordPage } from './components/pages/SetupPasswordPage'
import { SignInPage } from './components/pages/SignInPage'
import { canOpenDashboard, isFinance, isHr } from './lib/access'
import { NoAccess, NotFound } from './components/pages/NoAccess'
import { AppProvider, useApp } from './state/AppProvider'

const dashTabs = new Set(['attendance', 'payroll', 'recruitment', 'matrix', '360', 'helpdesk', 'organogram', 'trend', 'system'])

function DashboardRoute() {
  const { tab = 'ess' } = useParams()
  const { account } = useApp()
  if (!dashTabs.has(tab)) return <Navigate to="/" replace />
  if (!canOpenDashboard(account, tab)) return <Navigate to="/" replace />
  if (tab === '360') return <Navigate to="/dashboard/matrix" replace />
  return <DashboardPage section={tab} />
}

function Workspace() {
  const { account, ready } = useApp()
  const location = useLocation()
  if (!ready) return null
  if (!account) return window.location.pathname === '/setup-password' ? <SetupPasswordPage /> : <SignInPage />
  return (
      <AppShell>
        <ErrorBoundary resetKey={location.pathname}>
        <Routes>
          <Route path="/" element={<DashboardPage section="ess" />} />
          <Route path="/dashboard" element={<Navigate to="/" replace />} />
          <Route path="/dashboard/:tab" element={<DashboardRoute />} />
          <Route path="/reports" element={<Navigate to={isFinance(account) ? '/reports/salarysheet' : '/reports/attendancedetail'} replace />} />
          <Route path="/reports/:section" element={isHr(account) || isFinance(account) ? <ReportsPage /> : <NoAccess />} />
          <Route path="/:module" element={<ModuleIndex />} />
          <Route path="/:module/:section" element={<CatalogPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
        </ErrorBoundary>
        <ModalHost />
      </AppShell>
  )
}

export function App() {
  return (
    <AppProvider>
      <LoadingBar />
      <DevToolsGuard />
      <Workspace />
      <SelectSearch />
    </AppProvider>
  )
}

import { Link } from 'react-router-dom'
import { canOpenDashboard } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import dashboard from '../../data/dashboard.json'
import { EssDashboard } from '../dashboard/EssDashboard'
import { AttendanceDashboard } from '../dashboard/AttendanceDashboard'
import { MatrixDashboard } from '../dashboard/MatrixDashboard'
import { OrganogramDashboard } from '../dashboard/OrganogramDashboard'
import { PayrollDashboard } from '../dashboard/PayrollDashboard'
import { SystemDashboard } from '../dashboard/SystemDashboard'

const dashTabs = dashboard.tabs

export function DashboardPage({ section }: { section: string }) {
  const { account } = useApp()
  const current = section === '360' ? 'matrix' : section
  let body = <EssDashboard />
  if (section === 'attendance') body = <AttendanceDashboard />
  else if (section === 'payroll') body = <PayrollDashboard />
  else if (section === 'recruitment') body = <RecruitmentDash />
  else if (section === 'matrix' || section === '360') body = <MatrixDashboard />
  else if (section === 'helpdesk') body = <HelpDeskDash />
  else if (section === 'organogram') body = <OrganogramDashboard />
  else if (section === 'trend') body = <TrendDash />
  else if (section === 'system') body = <SystemDashboard />
  return (
    <div className="dash-page">
      <nav className="dash-tabs nav nav-pills" aria-label="Dashboard">
        {dashTabs.filter((tab) => tab.visible && canOpenDashboard(account, tab.id)).map((tab) => (
          <Link key={tab.id} className={current === tab.id ? 'active' : ''} to={tab.href}>{tab.label}</Link>
        ))}
      </nav>
      {body}
    </div>
  )
}

function Breakdown({ title, rows }: { title: string; rows: readonly (readonly string[])[] }) {
  return (
    <section className="card">
      <header className="card-head"><div className="card-title"><span>{title}</span></div></header>
      <div className="card-body scroll">
        {rows.length ? rows.map(([label, count]) => (
          <div className="count-row" key={label}><span>{label}</span><b>{count}</b></div>
        )) : <div className="empty">No Record Found</div>}
      </div>
    </section>
  )
}

function RecruitmentDash() {
  const tiles = ['Total Hiring by Job Title', 'Todays Interview', 'Job Post', 'Upcoming Interview', 'Pending Job Requests', 'Pending Evaluation']
  return (
    <div className="dash">
      <div className="tile-grid">
        {tiles.map((title) => <Breakdown key={title} title={title} rows={[]} />)}
      </div>
    </div>
  )
}

function HelpDeskDash() {
  const tiles = ['Tickets by Station', 'Tickets by Department', 'Tickets by Sub Department', 'Tickets by Employee Group', 'Tickets by Category', 'Tickets by Type', 'Tickets by Agents']
  return (
    <div className="dash">
      <div className="tile-grid">
        {tiles.map((title) => <Breakdown key={title} title={title} rows={[]} />)}
      </div>
    </div>
  )
}

function TrendDash() {
  return (
    <div className="dash">
      <div className="tile-grid">
        {['Top 10 Stations', 'Top 10 Departments', 'Top 10 Designation', 'Top 10 Employee', 'Employee Overtime'].map((title) => (
          <Breakdown key={title} title={title} rows={[]} />
        ))}
      </div>
    </div>
  )
}


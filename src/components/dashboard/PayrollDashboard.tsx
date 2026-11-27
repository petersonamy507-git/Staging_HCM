import { useState } from 'react'
import { AreaChart, BarChart, PieChart, full, type Row } from './Charts'
import { DashCard, FilterCard, queryOf, SimpleTable, useFetch, type Selection } from './Common'
import { Loading } from '../ui/Loading'

type Card = { rows: [string, string][]; chart: 'bar' | 'area' | 'pie' | 'none' }

const now = new Date()
const YEARS = Array.from({ length: now.getFullYear() - 2014 }, (_, at) => String(now.getFullYear() - at))
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

const CARDS: { id: string; title: string; month: boolean; year?: boolean; columns?: string[]; chart?: 'bar' | 'area' | 'pie' | 'none'; wide?: boolean }[] = [
  { id: 'yearly', title: 'YEARLY SALARY ANALYSIS', month: false, year: false, chart: 'bar', wide: true },
  { id: 'high-station', title: 'HIGH SALARIES STATIONS WISE', month: true },
  { id: 'monthly', title: 'MONTHLY SALARY ANALYSIS', month: false, chart: 'area', wide: true },
  { id: 'high-department', title: 'HIGH SALARIES DEPARTMENTS WISE', month: true },
  { id: 'breakdown', title: 'SALARY BREAKDOWN', month: true, chart: 'bar', wide: true },
  { id: 'high-designation', title: 'HIGH SALARIES DESIGNATIONS WISE', month: true },
  { id: 'station-wise', title: 'STATION WISE SALARIES', month: true, chart: 'pie', wide: true },
  { id: 'ranges', title: 'NO OF EMPLOYEES BY SALARIES', month: false, year: false, columns: ['Range', 'No of Employees'] },
  { id: 'designation-wise', title: 'DESIGNATION WISE SALARIES', month: true, chart: 'pie', wide: true },
  { id: 'statistics', title: 'MORE STATISTICS', month: true },
  { id: 'department-wise', title: 'DEPARTMENT WISE SALARIES', month: true, chart: 'pie', wide: true },
]

function PayrollCard({ def, filters }: { def: (typeof CARDS)[number]; filters: string }) {
  const [year, setYear] = useState(String(now.getFullYear()))
  const [month, setMonth] = useState('--ALL--')
  const params = [def.year === false ? '' : `year=${year}`, def.month && month !== '--ALL--' ? `month=${MONTHS.indexOf(month) + 1}` : '', filters].filter(Boolean).join('&')
  const { data, error, loading } = useFetch<Card>(`/dashboard/payroll/${def.id}?${params}`)
  const rows: Row[] = (data?.rows ?? []).map(([name, value]) => [name, Number(value)])
  const money = def.id !== 'ranges'
  const controls = (
    <>
      {def.year === false ? null : <select className="input" aria-label="Year" value={year} onChange={(event) => setYear(event.target.value)}>{YEARS.map((item) => <option key={item}>{item}</option>)}</select>}
      {def.month ? <select className="input" aria-label="Month" value={month} onChange={(event) => setMonth(event.target.value)}><option>--ALL--</option>{MONTHS.map((item) => <option key={item}>{item}</option>)}</select> : null}
    </>
  )
  const chart = def.chart ?? data?.chart
  return (
    <DashCard title={def.title} extra={controls} wide={def.wide}>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className={chart && chart !== 'none' ? 'table-chart' : ''}>
        <SimpleTable columns={def.columns ?? ['Name', 'Amount']} rows={rows.map(([name, value]) => [name, money ? full(value) : String(value)])} empty={loading ? <Loading /> : 'No Record Found'} />
        {loading || !rows.length ? null : chart === 'bar' ? <BarChart rows={rows} label={def.title} colorEach={def.id === 'breakdown'} /> : chart === 'area' ? <AreaChart rows={rows} /> : chart === 'pie' ? <PieChart rows={rows} /> : null}
      </div>
    </DashCard>
  )
}

/** Payroll Dashboard: totals from generated payslips, one card per reference widget with its own year and month. */
export function PayrollDashboard() {
  const [filters, setFilters] = useState<Selection>({})
  const query = queryOf(filters)
  return (
    <div className="dash">
      <div className="tile-grid payroll-grid">
        <FilterCard applied={filters} onApply={setFilters} />
        {CARDS.map((def) => <PayrollCard key={`${def.id}-${query}`} def={def} filters={query} />)}
      </div>
    </div>
  )
}

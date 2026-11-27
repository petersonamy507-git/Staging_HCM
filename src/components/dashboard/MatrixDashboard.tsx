import { useState } from 'react'
import { BarChart, GroupedBarChart, PieChart, type Row } from './Charts'
import { DashCard, FilterCard, queryOf, SimpleTable, useFetch, type Selection } from './Common'
import { Loading } from '../ui/Loading'

type Year = { year: number; previous: number; joined: number; total: number; exits: number; retention: string; turnover: string }
type Matrix = {
  total: number
  station: [string, number][]; gender: [string, number][]; department: [string, number][]; status: [string, number][]
  designation: [string, number][]; age: [string, number][]; group: [string, number][]; years: Year[]
  /** Former employees whose record has no leaving date, so no exit year to count them in. */
  without_leaving_date: number
}

const rows = (list: [string, number][] | undefined): Row[] => (list ?? []).map(([name, value]) => [name, Number(value)])

function Breakdown({ title, data, chart, loading }: { title: string; data: Row[]; chart: 'bar' | 'pie'; loading: boolean }) {
  return (
    <DashCard title={title} wide>
      <div className="table-chart stacked">
        <SimpleTable columns={['Name', 'Employees']} rows={data} empty={loading ? <Loading /> : 'No Record Found'} />
        {chart === 'bar' ? <BarChart rows={data} colorEach label={title} /> : <PieChart rows={data} />}
      </div>
    </DashCard>
  )
}

/** Employee Matrix: headcount by station, gender, department, status, designation, age and group, plus retention and turnover by year. */
export function MatrixDashboard() {
  const [filters, setFilters] = useState<Selection>({})
  const query = queryOf(filters)
  const { data, error, loading } = useFetch<Matrix>(`/dashboard/matrix${query ? `?${query}` : ''}`)
  const years = data?.years ?? []
  const yearTable = (last: 'retention' | 'turnover') => years.map((item) => [String(item.year), item.previous, item.joined, item.total, item.exits, item[last]])
  const chronological = [...years].reverse()
  return (
    <div className="dash">
      <FilterCard applied={filters} onApply={setFilters} compact>
        <p className="muted">{loading ? <Loading /> : `${data?.total ?? 0} active employees in this selection`}</p>
      </FilterCard>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="tile-grid matrix-grid">
        <Breakdown title="EMPLOYEE BY STATION" data={rows(data?.station)} chart="bar" loading={loading} />
        <Breakdown title="EMPLOYEE BY GENDER" data={rows(data?.gender)} chart="pie" loading={loading} />
        <Breakdown title="EMPLOYEE BY DEPARTMENT" data={rows(data?.department)} chart="bar" loading={loading} />
        <Breakdown title="EMPLOYEE BY STATUS" data={rows(data?.status)} chart="pie" loading={loading} />
        <Breakdown title="EMPLOYEE BY DESIGNATION" data={rows(data?.designation)} chart="bar" loading={loading} />
        <Breakdown title="EMPLOYEE BY AGE GROUP" data={rows(data?.age)} chart="pie" loading={loading} />
        <Breakdown title="EMPLOYEE BY GROUP" data={rows(data?.group)} chart="bar" loading={loading} />
        <DashCard title="EMPLOYEES RETENTION" wide>
          <div className="table-chart stacked">
            <SimpleTable columns={['Year', 'Previous Employee', 'New Joinings', 'Total Employees', 'Employee Exits', 'Retention Rate']} rows={yearTable('retention')} empty={loading ? <Loading /> : 'No Record Found'} />
            <BarChart rows={chronological.map((item) => [String(item.year), Number.parseFloat(item.retention)])} label="Retention rate" />
          </div>
        </DashCard>
        <DashCard title="EMPLOYEES TURNOVER" wide>
          <div className="table-chart stacked">
            <SimpleTable columns={['Year', 'Previous Employee', 'New Joinings', 'Total Employees', 'Employee Exits', 'Turnover Rate']} rows={yearTable('turnover')} empty={loading ? <Loading /> : 'No Record Found'} />
            <BarChart rows={chronological.map((item) => [String(item.year), Number.parseFloat(item.turnover)])} label="Turnover rate" />
          </div>
        </DashCard>
        <DashCard title="EMPLOYEES JOINING/EXIT RADAR" wide>
          {data?.without_leaving_date ? <p className="muted hours-note">{data.without_leaving_date} former employees have no leaving date on their record and are not counted in the exits.</p> : null}
          <div className="table-chart stacked">
            <SimpleTable columns={['Year', 'New Joinings', 'Employee Exits']} rows={years.map((item) => [String(item.year), item.joined, item.exits])} empty={loading ? <Loading /> : 'No Record Found'} />
            <GroupedBarChart categories={chronological.map((item) => String(item.year))} series={[
              { name: 'New Joinings', color: '#356AE6', values: chronological.map((item) => item.joined) },
              { name: 'Employee Exits', color: '#DC2626', values: chronological.map((item) => item.exits) },
            ]} />
          </div>
        </DashCard>
      </div>
    </div>
  )
}

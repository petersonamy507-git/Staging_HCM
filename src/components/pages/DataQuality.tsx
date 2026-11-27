import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Pager } from '../attendance/Shared'
import { Button } from '../ui/Button'
import { Panel } from '../ui/Panel'

type Rule = { id: string; title: string; group: string; severity: 'high' | 'medium' | 'low'; count: number }
type Summary = { active_employees: number; employees_with_issues: number; score: number; rules: Rule[] }
type Issue = { employee_id: number; code: string; name: string; designation: string; station: string; department: string; detail: string }
type Issues = { rule: string; total: number; items: Issue[] }

const GROUPS = ['Missing', 'Invalid', 'Duplicate', 'Consistency']

/** Employee > Data Quality: what is missing, malformed or duplicated in the employee records, with a link to fix each one. */
export function DataQuality() {
  const app = useApp()
  const [summary, setSummary] = useState<Summary | null>(null)
  const [error, setError] = useState('')
  const [rule, setRule] = useState<Rule | null>(null)
  const [page, setPage] = useState(1)
  const [issues, setIssues] = useState<Issues | null>(null)
  const size = 25

  const refresh = useCallback(() => {
    setError('')
    api<Summary>('/data-quality/summary').then(setSummary).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not run the checks.'))
  }, [])
  useEffect(() => { refresh() }, [refresh])
  useEffect(() => {
    if (!rule) { setIssues(null); return }
    api<Issues>(`/data-quality/issues?rule=${rule.id}&page=${page}&size=${size}`).then(setIssues).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the list.'))
  }, [rule, page])

  const exportAll = async () => {
    if (!rule) return
    try {
      const rows: string[][] = []
      for (let at = 1; at <= 40; at += 1) {
        const part = await api<Issues>(`/data-quality/issues?rule=${rule.id}&page=${at}&size=200`)
        rows.push(...part.items.map((item) => [item.code, item.name, item.designation, item.department, item.station, item.detail]))
        if (rows.length >= part.total || !part.items.length) break
      }
      app.download(`DataQuality-${rule.id}.csv`, [['Code', 'Name', 'Designation', 'Department', 'Station', 'Detail'], ...rows])
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not export.', 'bad')
    }
  }

  return (
    <Panel title="Data Quality" extra={<Button variant="ghost" onClick={refresh}>Re-check</Button>}>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {summary ? (
        <>
          <div className="dq-top">
            <div className={`dq-score ${summary.score >= 90 ? 'good' : summary.score >= 70 ? 'fair' : 'poor'}`} role="img" aria-label={`Data accuracy ${summary.score} percent`}>
              <b>{summary.score}%</b><span>of active employees have no data problem</span>
            </div>
            <div className="dq-facts">
              <p><b>{summary.active_employees}</b> active employees checked</p>
              <p><b>{summary.employees_with_issues}</b> have at least one problem</p>
              <p className="muted">Pick a check below to see who is affected and fix each record.</p>
            </div>
          </div>
          {GROUPS.map((group) => (
            <section key={group} className="dq-group">
              <h4>{group}</h4>
              <div className="dq-rules">
                {summary.rules.filter((item) => item.group === group).map((item) => (
                  <button key={item.id} type="button" className={`dq-rule ${item.severity}${rule?.id === item.id ? ' on' : ''}${item.count ? '' : ' ok'}`} onClick={() => { setRule(item); setPage(1) }} disabled={!item.count}>
                    <b>{item.count}</b><span>{item.title}</span>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </>
      ) : error ? null : <p className="muted">Checking…</p>}
      {rule && issues ? (
        <section className="dq-list">
          <div className="table-tools">
            <h4>{issues.rule} ({issues.total})</h4>
            <div className="toolbar-btns"><Button variant="ghost" onClick={() => void exportAll()}>Export CSV</Button></div>
          </div>
          <div className="table-wrap">
            <table className="wide">
              <thead><tr><th>S#</th><th>Code</th><th>Employee</th><th>Designation</th><th>Department</th><th>Station</th><th>Detail</th><th>Fix</th></tr></thead>
              <tbody>
                {issues.items.map((item, index) => (
                  <tr key={`${item.employee_id}-${index}`}>
                    <td>{(page - 1) * size + index + 1}</td><td>{item.code}</td><td>{item.name}</td><td>{item.designation || '--'}</td><td>{item.department || '--'}</td><td>{item.station || '--'}</td><td>{item.detail || '--'}</td>
                    <td><Link className="linkish" to={`/employee/list?form=${item.employee_id}`}>Open record</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={page} size={size} total={issues.total} onPage={setPage} />
        </section>
      ) : null}
    </Panel>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { PAYROLL_SETUPS_SCREEN } from '../../data/payrollCatalogs'
import { ApiError, api } from '../../lib/api'
import { constantNames, recordNames } from '../../lib/options'
import { useApp } from '../../state/AppProvider'
import { Button, ButtonLink } from '../ui/Button'
import { KeyValue } from '../ui/Feedback'
import { Panel } from '../ui/Panel'

type Salary = { payroll_setup: string; salary_type: string; monthly_gross: string; details: Record<string, string>; modified_by?: string }
type Line = { title?: string; type?: string; amount?: string; employer?: string }
type Rec = { cells: (string | string[])[]; status: string }

const TYPES = ['Monthly Salary', 'Hourly Salary', 'Daily Salary']
const OT_RATE = ['Times Per Hour Salary', 'Fixed Amount']
const money = (value: number) => value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const parse = (raw: string | undefined): Line[] => { try { return JSON.parse(raw ?? '[]') as Line[] } catch { return [] } }

/** Salary Setup: one employee's salary, payment details and overtime rates; the breakup follows the payroll setup. */
export function SalarySetupPage() {
  const app = useApp()
  const [employeeId, setEmployeeId] = useState('')
  const [setups, setSetups] = useState<string[]>([])
  const [banks, setBanks] = useState<string[]>([])
  const [branches, setBranches] = useState<string[]>([])
  const [form, setForm] = useState<Salary | null>(null)
  const [config, setConfig] = useState<Record<string, string>>({})
  const [recurring, setRecurring] = useState<{ allowances: Rec[]; deductions: Rec[] }>({ allowances: [], deductions: [] })
  const [busy, setBusy] = useState(false)
  const employee = app.employees.find((item) => item.id === employeeId)
  const label = employee ? `${employee.name} (${employee.code})` : ''

  useEffect(() => {
    recordNames(PAYROLL_SETUPS_SCREEN).then(setSetups).catch(() => setSetups([]))
    constantNames('employer-bank').then(setBanks).catch(() => setBanks([]))
    // the branch alone does not say whose account it is (every account of the group is at "UBL Ameen"), so the list reads "<branch> - <account title>" like the reports
    api<{ items: Rec[] }>('/records/constant-bank-branch?size=200')
      .then((page) => setBranches(page.items.filter((row) => row.status !== 'Inactive').map((row) => { const [, , branch = '', , , title = ''] = row.cells.map(String); return title ? `${branch} - ${title}` : branch }).filter(Boolean).sort((a, b) => a.localeCompare(b))))
      .catch(() => setBranches([]))
  }, [])
  useEffect(() => {
    if (!employeeId) { setForm(null); return }
    api<Salary | null>(`/payroll/salaries/${employeeId}`)
      .then((saved) => setForm(saved ? { ...saved, monthly_gross: String(saved.monthly_gross), details: saved.details ?? {} } : { payroll_setup: '', salary_type: 'Monthly Salary', monthly_gross: '', details: { otEnabled: 'OFF', wdOtRate: OT_RATE[0], holidayOtRate: OT_RATE[0], ghOtRate: OT_RATE[0], shOtRate: OT_RATE[0], otTimes: '1', paymentDetails: 'ON', paymentMethod: 'Bank' } }))
      .catch((failure) => { setForm(null); app.notify(failure instanceof ApiError ? failure.message : 'Could not load the salary.', 'bad') })
    Promise.all([api<{ items: Rec[] }>('/records/payroll-recurring-allowance?size=200'), api<{ items: Rec[] }>('/records/payroll-recurring-deduction?size=200')])
      .then(([allowances, deductions]) => setRecurring({ allowances: allowances.items, deductions: deductions.items }))
      .catch(() => setRecurring({ allowances: [], deductions: [] }))
  }, [employeeId, app.notify])
  useEffect(() => {
    if (!form?.payroll_setup) { setConfig({}); return }
    api<Record<string, string>>(`/settings/${encodeURIComponent(`payroll-setup:${form.payroll_setup}`)}`).then(setConfig).catch(() => setConfig({}))
  }, [form?.payroll_setup])

  const gross = Number(form?.monthly_gross || 0)
  const breakup = useMemo(() => {
    const basic = gross * (Number(config.basicPercent || 100) / 100)
    const lines: [string, number][] = [[`Basic Salary (${Number(config.basicPercent || 100)}%)`, basic]]
    for (const line of parse(config.allowances)) {
      const amount = Number(line.amount || 0)
      const value = line.type === 'Fixed Amount' ? amount : line.type?.includes('Basic') ? basic * amount / 100 : gross * amount / 100
      if (line.title && value) lines.push([line.title, value])
    }
    return lines
  }, [config, gross])
  const mine = (rows: Rec[]) => rows.filter((row) => row.status !== 'Inactive' && String(row.cells[0]) === label)
  const allowances = mine(recurring.allowances).filter((row) => row.cells[4] === 'Yes')
  const deductions = mine(recurring.deductions)
  const setupDeductions = parse(config.deductions).map((line) => {
    const amount = Number(line.amount || 0)
    return [line.title ?? '', line.type === 'Fixed Amount' ? amount : line.type?.includes('Monthly') ? gross * amount / 100 : gross * amount / 100] as [string, number]
  }).filter(([title, value]) => title && value)
  const estimated = gross + allowances.reduce((sum, row) => sum + Number(row.cells[3] || 0), 0) - deductions.reduce((sum, row) => sum + Number(row.cells[5] || 0), 0) - setupDeductions.reduce((sum, [, value]) => sum + value, 0)

  const set = (patch: Partial<Salary>) => setForm((state) => (state ? { ...state, ...patch } : state))
  const detail = (key: string) => form?.details[key] ?? ''
  const setDetail = (key: string, value: string) => setForm((state) => (state ? { ...state, details: { ...state.details, [key]: value } } : state))
  const toggle = (key: string, text: string) => <label className="field toggle-field"><span>{text}</span><input type="checkbox" checked={detail(key) === 'ON'} onChange={(event) => setDetail(key, event.target.checked ? 'ON' : 'OFF')} /></label>
  const select = (key: string, text: string, options: string[]) => (
    <label className="field"><span>{text}</span><select className="input" value={detail(key)} onChange={(event) => setDetail(key, event.target.value)}><option value="">Select One</option>{options.map((option) => <option key={option}>{option}</option>)}</select></label>
  )
  const number = (key: string, text: string) => <label className="field"><span>{text}</span><input className="input" type="number" min="0" value={detail(key)} onChange={(event) => setDetail(key, event.target.value)} /></label>

  const save = async () => {
    if (!form || !employeeId) return
    if (!form.payroll_setup) { app.notify('Choose a Payroll Setup.', 'bad'); return }
    if (!(gross > 0)) { app.notify('Monthly Gross Salary is required.', 'bad'); return }
    setBusy(true)
    try {
      await api(`/payroll/salaries/${employeeId}`, { method: 'PUT', body: { payroll_setup: form.payroll_setup, salary_type: form.salary_type, monthly_gross: String(gross), details: form.details } })
      app.notify(`Salary saved for ${employee?.name}.`)
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not save the salary.', 'bad')
    } finally {
      setBusy(false)
    }
  }

  const people = app.employees.filter((item) => item.accountStatus === 'Active').sort((a, b) => a.name.localeCompare(b.name))
  return (
    <Panel title="Employee Salary" extra={<ButtonLink to="/payroll/UploadPayroll" variant="ghost" size="sm">Upload Excel</ButtonLink>}>
      <div className="filters">
        <label className="field"><span>Employee<b className="req"> *</b></span>
          <select className="input" value={employeeId} onChange={(event) => setEmployeeId(event.target.value)}>
            <option value="">Select One</option>
            {people.map((item) => <option key={item.id} value={item.id} data-search={`${item.cnic} ${item.cnic.replace(/\D/g, '')} ${item.punch}`}>{item.name} ({item.code})</option>)}
          </select>
        </label>
        {form ? (
          <>
            <label className="field"><span>Payroll Setup<b className="req"> *</b></span>
              <select className="input" value={form.payroll_setup} onChange={(event) => set({ payroll_setup: event.target.value })}><option value="">Select One</option>{setups.map((name) => <option key={name}>{name}</option>)}</select>
            </label>
            <label className="field"><span>Salary Type</span>
              <select className="input" value={form.salary_type} onChange={(event) => set({ salary_type: event.target.value })}>{TYPES.map((type) => <option key={type}>{type}</option>)}</select>
            </label>
          </>
        ) : null}
      </div>
      {!form ? <p className="empty">Select an employee.</p> : (
        <>
          <div className="log-tabs inner-nav">{TYPES.map((type) => <button key={type} type="button" disabled={type !== form.salary_type} className={type === form.salary_type ? 'active' : ''}>{type}</button>)}</div>
          <div className="filters">
            <label className="field"><span>Currency:</span><input className="input" readOnly value={config.payrollCurrency || 'Pakistani rupee [ Rs ]'} /></label>
            {form.salary_type === 'Hourly Salary' ? number('hourlyRate', 'Hourly Rate:') : null}
            {form.salary_type === 'Daily Salary' ? number('dailyRate', 'Daily Rate:') : null}
          </div>
          {toggle('otEnabled', 'Overtime rates of this employee?')}
          {detail('otEnabled') === 'ON' ? (
            <div className="filters">
              {select('wdOtRate', 'WD OT Rate:', OT_RATE)}
              {detail('wdOtRate') === 'Fixed Amount' ? number('wdOtFixed', 'Amount') : number('otTimes', 'Times Per Hour Salary:')}
              {select('holidayOtRate', 'Holiday OT Rate:', OT_RATE)}
              {detail('holidayOtRate') === 'Fixed Amount' ? number('holidayOtFixed', 'Amount') : null}
              {select('ghOtRate', 'GH OT Rate:', OT_RATE)}
              {detail('ghOtRate') === 'Fixed Amount' ? number('ghOtFixed', 'Amount') : null}
              {select('shOtRate', 'SH OT Rate:', OT_RATE)}
              {detail('shOtRate') === 'Fixed Amount' ? number('shOtFixed', 'Amount') : null}
              {number('otLimit', 'Monthly OT Rate Limit:')}
            </div>
          ) : null}
          {toggle('shortTime', 'Short time rates of this employee?')}
          {toggle('paymentDetails', 'Payment Details?')}
          {detail('paymentDetails') === 'ON' ? (
            <div className="filters">
              {select('paymentMethod', 'Payment Method:', ['TR', 'OB', 'Bank', 'Cash'])}{select('employerBank', "Employer's Bank:", banks)}{select('branch', 'Branch:', branches)}
              {select('transactionType', 'Transaction Type:', ['Bank Transfer', 'Telegraphic Transfer', 'Inter Bank Transfer'])}
            </div>
          ) : null}
          {toggle('unlinkCash', 'Unlink Cash Distribution Settings from Payroll Setup')}
          <div className="filters">
            {select('fixedDeductionType', 'Fixed Deduction Type:', ['None', 'Fixed Amount', 'Percentage Of Gross Salary'])}
            <label className="field"><span>Monthly Gross Salary:<b className="req"> *</b></span><input className="input" type="number" min="0" value={form.monthly_gross} onChange={(event) => set({ monthly_gross: event.target.value })} /></label>
            <label className="field"><span>Annual Gross Salary:</span><input className="input" readOnly value={money(gross * 12)} /></label>
          </div>
          <div className="req-layout">
            <div className="req-history">
              <h4>Salary Breakup (Monthly)</h4>
              <table className="wide"><thead><tr><th>S#</th><th>Salary Item</th><th>Amount</th></tr></thead>
                <tbody>{breakup.map(([item, value], index) => <tr key={item}><td>{index + 1}</td><td>{item}</td><td>{money(value)}</td></tr>)}</tbody>
              </table>
            </div>
            <div className="req-history">
              <h4>Recurring Allowances / Deductions</h4>
              <KeyValue rows={[
                ...allowances.map((row) => [`+ ${row.cells[1]}`, money(Number(row.cells[3] || 0))] as [string, string]),
                ...deductions.map((row) => [`− ${row.cells[1]}`, money(Number(row.cells[5] || 0))] as [string, string]),
                ...setupDeductions.map(([title, value]) => [`− ${title} (setup)`, money(value)] as [string, string]),
              ]} />
              <p className="muted">Add or change these under Payroll Settings › Employee Recurring Allowances / Deductions.</p>
              <h4>Estimated Monthly Salary: {money(estimated)}</h4>
            </div>
          </div>
          <div className="filter-actions"><Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button>{form.modified_by ? <span className="muted">Last saved by {form.modified_by}</span> : null}</div>
        </>
      )}
    </Panel>
  )
}

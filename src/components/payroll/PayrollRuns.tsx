import { MultiFilter } from '../ui/MultiSelect'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { PAYROLL_SETUPS_SCREEN } from '../../data/payrollCatalogs'
import { ApiError, api, downloadFile } from '../../lib/api'
import { MONTHS, query, type Details, type Page } from '../../lib/attendance'
import { can } from '../../lib/access'
import { recordNames } from '../../lib/options'
import { useApp } from '../../state/AppProvider'
import { DetailsCell, EmployeeCell, initialOf, OrgFilters, orgQuery, Pager, type Extra, type Values } from '../attendance/Shared'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { FilterToggle, KeyValue, SelectedCount, StatusText } from '../ui/Feedback'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'
import { PayslipSheet, printPayslip } from './PayslipSheet'

export type Payslip = {
  id: number; employee_id: number; code: string; name: string; details: Details; year: number; month: number; payroll_setup: string
  payslip_period: string; payslip_type: string; gross: string; additions: string; deductions: string; tax: string; net: string
  lines: { earnings?: [string, string][]; additions?: [string, string][]; deductions?: [string, string][]; employer?: [string, string][]; attendance?: Record<string, string | number>; disbursement?: { entity: string; status: string; method: string; date: string }; edited?: { by: string; at: string; remark: string }[] }
  status: string; held: boolean; disbursed: boolean; approvals: { by: string; status: string; at?: string }[]; created_by: string; created_at: string
}

const now = new Date()
const YEARS = Array.from({ length: 5 }, (_, at) => String(now.getFullYear() - 2 + at))
const money = (value: string | number) => Number(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const fail = (failure: unknown, fallback: string) => (failure instanceof ApiError ? failure.message : fallback)

function useSetups() {
  const [setups, setSetups] = useState<string[]>([])
  useEffect(() => { recordNames(PAYROLL_SETUPS_SCREEN).then(setSetups).catch(() => setSetups([])) }, [])
  return setups
}

/** One payslip as a document, with Print (which prints the payslip alone on one page). */
export function PayslipView({ slip, onClose }: { slip: Payslip; onClose: () => void }) {
  return (
    <Modal title={`Payslip ${MONTHS[slip.month - 1]} ${slip.year}`} wide onClose={onClose}>
      <PayslipSheet slip={slip} />
      <div className="filter-actions"><Button variant="ghost" onClick={() => printPayslip(slip)}>Print</Button></div>
    </Modal>
  )
}

export function usePayslips(type: 'Salary' | 'FnF' | 'All' = 'Salary') {
  const app = useApp()
  const [filters, setFilters] = useState<Values | null>(null)
  const [rows, setRows] = useState<Payslip[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(10)
  const [loading, setLoading] = useState(false)
  const [search, setSearch] = useState('')
  const load = useCallback(async (values: Values, at: number, perPage: number, text: string) => {
    setLoading(true)
    try {
      const chosen = values.payslip_type && values.payslip_type !== 'All' && values.payslip_type !== '--ALL--' ? values.payslip_type : type
      const params = `${orgQuery(values)}&${query({
        code: values.code, name: values.name, payroll_setup: values.setup, year: values.year, month: values.month && values.month !== '--ALL--' ? MONTHS.indexOf(values.month) + 1 : undefined,
        payslip_status: values.status, disburse: values.disburse, request_type: values.request_type === 'My Requests' ? 'My Requests' : undefined, payslip_type: chosen === 'All' ? undefined : chosen,
        move_to_fnf: values.move_to_fnf, search: text.trim() || undefined, page: at, size: perPage,
      })}`
      const result = await api<Page<Payslip>>(`/payroll/payslips?${params}`)
      setRows(result.items)
      setTotal(result.total)
    } catch (failure) {
      app.notify(fail(failure, 'Could not load payslips.'), 'bad')
    } finally {
      setLoading(false)
    }
  }, [app.notify, type])
  /** The ids of every Pending payslip of the applied filters, all pages ("Approve All"). */
  const pendingIds = async (): Promise<number[]> => {
    if (!filters) return []
    const chosen = filters.payslip_type && filters.payslip_type !== 'All' && filters.payslip_type !== '--ALL--' ? filters.payslip_type : type
    const found: number[] = []
    for (let at = 1; ; at += 1) {
      const result = await api<Page<Payslip>>(`/payroll/payslips?${orgQuery(filters)}&${query({
        code: filters.code, name: filters.name, payroll_setup: filters.setup, year: filters.year, month: filters.month && filters.month !== '--ALL--' ? MONTHS.indexOf(filters.month) + 1 : undefined,
        payslip_status: 'Pending', disburse: filters.disburse, payslip_type: chosen === 'All' ? undefined : chosen, search: search.trim() || undefined, page: at, size: 200,
      })}`)
      found.push(...result.items.map((slip) => slip.id))
      if (!result.items.length || found.length >= result.total) return found
    }
  }
  const apply = (values: Values) => { setFilters(values); setPage(1); void load(values, 1, size, search) }
  const reload = () => { if (filters) void load(filters, page, size, search) }
  const find = (text: string) => { setSearch(text); setPage(1); if (filters) void load(filters, 1, size, text) }
  return { filters, rows, total, page, size, loading, search, find, apply, reload, pendingIds, setPage: (next: number) => { setPage(next); if (filters) void load(filters, next, size, search) }, setSize: (next: number) => { setSize(next); setPage(1); if (filters) void load(filters, 1, next, search) } }
}

export function PayslipTable({ data, checked, setChecked, actions, labels }: {
  data: ReturnType<typeof usePayslips>; checked: Record<number, boolean>; setChecked: (next: Record<number, boolean>) => void
  actions: (slip: Payslip) => React.ReactNode; labels?: { dates: string; details: string; salary: string }
}) {
  const all = data.rows.length > 0 && data.rows.every((row) => checked[row.id])
  return (
    <>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr>
            <th><input type="checkbox" aria-label="Select all" checked={all} onChange={(event) => setChecked(Object.fromEntries(data.rows.map((row) => [row.id, event.target.checked])))} /></th>
            <th>S#</th><th>Employee</th><th>Employee Details</th><th>{labels?.dates ?? 'Payslip Dates'}</th><th>{labels?.details ?? 'Payslip Details'}</th><th>Status</th><th>Disburse</th><th>{labels?.salary ?? 'Total Salary'}</th><th>Approvals</th><th>Added On</th><th>Action</th>
          </tr></thead>
          <tbody>
            {data.rows.map((slip, index) => (
              <tr key={slip.id} className={checked[slip.id] ? 'is-checked' : undefined}>
                <td><input type="checkbox" aria-label="Select row" checked={Boolean(checked[slip.id])} onChange={(event) => setChecked({ ...checked, [slip.id]: event.target.checked })} /></td>
                <td>{(data.page - 1) * data.size + index + 1}</td>
                <td><EmployeeCell code={slip.code} name={slip.name} /></td>
                <td><DetailsCell details={slip.details} /></td>
                <td><KeyValue rows={[['Month', `${MONTHS[slip.month - 1]} ${slip.year}`], ['Period', slip.payslip_period]]} /></td>
                <td><KeyValue rows={[['Payroll Setup', slip.payroll_setup], ['Type', slip.payslip_type], ['Gross', money(slip.gross)], ['Tax', money(slip.tax)]]} /></td>
                <td><StatusText status={slip.status} />{slip.held ? <div className="bad">Hold</div> : null}</td>
                <td>{slip.disbursed ? 'Yes' : 'No'}</td>
                <td>{money(slip.net)}</td>
                <td>{slip.approvals.length ? slip.approvals.map((step) => `${step.by}: ${step.status}`).join(' | ') : 'Pending'}</td>
                <td>{new Date(`${slip.created_at}Z`).toLocaleString('en-GB')}<div className="muted">By {slip.created_by}</div></td>
                <td>{actions(slip)}</td>
              </tr>
            ))}
            {data.rows.length ? null : <tr><td colSpan={12} className="empty">{data.loading ? <Loading /> : data.filters ? 'No Record Found' : 'Select Criteria and Press Apply Button'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={data.page} size={data.size} total={data.total} onPage={data.setPage} />
    </>
  )
}

/** Run Payroll opens the Employees Payslips preview (Save / Save & Disburse) for the group, month and year chosen; with `sheetOnly` the same choices only download the Employee Payslip Detail sheet of payslips that already exist. */
function RunModal({ filters, setups, onClose, onPreview, sheetOnly = false }: { filters: Values | null; setups: string[]; onClose: () => void; onPreview: (values: Values) => void; sheetOnly?: boolean }) {
  const app = useApp()
  // the month and year applied on screen (so Unsave, then Run Payroll, lists the same month again); this month when none is applied
  const [year, setYear] = useState(filters?.year && filters.year !== '--ALL--' ? filters.year : String(now.getFullYear()))
  const [month, setMonth] = useState(filters?.month && filters.month !== '--ALL--' ? filters.month : MONTHS[now.getMonth()])
  const [setup, setSetup] = useState(filters?.setup && filters.setup !== '--ALL--' ? filters.setup : '')
  const [group, setGroup] = useState(filters?.employee_group && filters.employee_group !== '--ALL--' ? filters.employee_group : filters?.setup && filters.setup !== '--ALL--' ? filters.setup : '')
  // Payroll Setup and Employee Group are both applied: only the people who are in that group AND paid by that setup. Choosing a setup that is also the name of a group picks that group
  // too (Inoviotech Pvt Ltd does not bring in the Ivertex Labs people who happen to be paid through it); set the group back to --ALL-- to include them.
  const groups = useMemo(() => [...new Set(app.employees.map((employee) => employee.group).filter(Boolean))].sort((a, b) => a.localeCompare(b)), [app.employees])
  const chooseSetup = (name: string) => { setSetup(name); setGroup(name && groups.includes(name) ? name : '') }
  const scope = () => ({ setup, org: orgQuery({ ...(filters ?? {}), ...(group ? { employee_group: group } : {}) }) })
  const sheetQuery = () => `${scope().org}&year=${year}&month=${MONTHS.indexOf(month) + 1}&payroll_setup=${encodeURIComponent(scope().setup)}`
  const download = async () => {
    try { await downloadFile(`/payroll/payslips/sheet?${sheetQuery()}`, '') } catch (failure) { app.notify(fail(failure, 'Could not download the sheet.'), 'bad') }
  }
  const run = () => {
    onPreview({ ...(filters ?? {}), setup: setup || '--ALL--', ...(group ? { employee_group: group } : {}), month, year })
    onClose()
  }
  return (
    <Modal title={sheetOnly ? 'Download Payroll Sheet' : 'Run Payroll'} onClose={onClose}>
      <p className="muted">{sheetOnly ? 'Downloads the Excel sheet of the payslips already generated for the month, for the payroll setup, employee group and filters chosen.' : 'Shows the payslips of the employees matching the current filters, to Save or Save & Disburse.'}</p>
      <div className="filters">
        <label className="field"><span>Payroll Setup</span><select className="input" value={setup} onChange={(event) => chooseSetup(event.target.value)}><option value="">--ALL--</option>{setups.map((name) => <option key={name}>{name}</option>)}</select></label>
        <div className="field"><span>Employee Group</span><MultiFilter label="Employee Group" all="" value={group} options={groups} onChange={setGroup} /></div>
        <label className="field"><span>Payslip Month</span><select className="input" value={month} onChange={(event) => setMonth(event.target.value)}>{MONTHS.map((name) => <option key={name}>{name}</option>)}</select></label>
        <label className="field"><span>Year</span><select className="input" value={year} onChange={(event) => setYear(event.target.value)}>{YEARS.map((item) => <option key={item}>{item}</option>)}</select></label>
      </div>
      <div className="filter-actions">
        {sheetOnly ? <Button onClick={() => void download()}>Download Sheet (Excel)</Button> : <Button onClick={run}>Run Payroll</Button>}
      </div>
    </Modal>
  )
}

type PreviewRow = {
  employee_id: number; code: string; name: string; details: Details; payroll_setup: string; payslip_period: string; annual_salary: string
  earnings: [string, string][]; others: [string, string][]; deductions: [string, string][]; earnings_total: string; others_total: string; deductions_total: string; net: string
  held: boolean; existing_status: string; remarks: string[]
}
type Preview = { rows: PreviewRow[]; notes: string[]; notesTotal: number; year: number; month: number; setup: string; org: string; values: Values }

/** 12,345 or 12,345.50; a negative amount is written (12,345), as FlowHCM writes it. */
const plain = (value: string | number) => {
  const amount = Number(value || 0)
  const text = Math.abs(amount).toLocaleString('en-US', { maximumFractionDigits: 2 })
  return amount < 0 ? `(${text})` : text
}

const esc = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] as string)

/** The red PDF icon of Employees Payslips: the previewed payslips on a printable page (Save as PDF in the print dialog). */
function printPreview(preview: Preview) {
  const win = window.open('', '_blank', 'width=1000,height=900')  // opened first, while the click still counts
  if (!win) return
  const block = (lines: [string, string][], total: string) => `${lines.map(([label, amount]) => `<div class="l"><span>${esc(label)}</span><span>${plain(amount)}</span></div>`).join('')}<div class="l t"><span>Total</span><span>${plain(total)}</span></div>`
  const rows = preview.rows.map((row, index) => `<tr><td>${index + 1}</td><td>(${esc(row.code)}) ${esc(row.name)}</td><td>${esc(row.payroll_setup)}<br>${esc(row.payslip_period)}<br>Annual Salary ${plain(row.annual_salary)}</td>`
    + `<td>${block(row.earnings, row.earnings_total)}</td><td>${block(row.deductions, row.deductions_total)}</td><td>${block(row.others, row.others_total)}</td><td class="n">${plain(row.net)}</td></tr>`).join('')
  const css = `@page { size: A4 landscape; margin: 0; } * { -webkit-print-color-adjust: exact; print-color-adjust: exact; } body { font: 11px/1.4 system-ui, 'Segoe UI', sans-serif; color: #1c2430; margin: 0; padding: 12mm; }
    h2 { margin: 0 0 8px; font-size: 16px; } table { width: 100%; border-collapse: collapse; } th, td { border: 1px solid #c8d0da; padding: 4px 6px; text-align: left; vertical-align: top; } th { background: #eef2f7; }
    .l { display: flex; justify-content: space-between; gap: 10px; } .t { border-top: 1px solid #c8d0da; margin-top: 2px; font-weight: 700; } .n { font-weight: 700; text-align: right; white-space: nowrap; }`
  win.document.write(`<!doctype html><title>Employees Payslips ${MONTHS[preview.month - 1]} ${preview.year}</title><style>${css}</style><h2>Employees Payslips - ${MONTHS[preview.month - 1]} ${preview.year}</h2>`
    + `<table><thead><tr><th>S#</th><th>Employee</th><th>Payroll Setup</th><th>Earnings</th><th>Deductions</th><th>Others</th><th>Total Salary</th></tr></thead><tbody>${rows}</tbody></table>`)
  win.document.close()
  win.focus()
  win.setTimeout(() => win.print(), 400)
}

function PreviewLines({ title, lines, total }: { title: string; lines: [string, string][]; total: string }) {
  return (
    <div className="pv-block">
      <h4>{title}</h4>
      {lines.map(([label, amount], index) => <div key={`${label}-${index}`} className="pv-line"><span>{label}</span><span>{plain(amount)}</span></div>)}
      <div className="pv-line pv-total"><span>Total</span><span>{plain(total)}</span></div>
    </div>
  )
}

/** Process Payroll > Preview: the payslips a run would make, laid out as FlowHCM does (Earnings, Deductions and Others under each employee), to Save or Save & Disburse. */
function PreviewPanel({ preview, holds, setHolds, ticks, setTicks, busy, onSave, onChange, page, size, onPage, find }: {
  preview: Preview; holds: Record<number, boolean>; setHolds: (next: Record<number, boolean>) => void; ticks: Record<number, boolean>; setTicks: (next: Record<number, boolean>) => void
  busy: boolean; onSave: (ids: number[], disburse: boolean) => void; onChange: (next: Preview | null) => void; page: number; size: number; onPage: (next: number) => void; find: string
}) {
  const app = useApp()
  const month = MONTHS[preview.month - 1]
  const request = (extra: object) => ({ year: preview.year, month: preview.month, payroll_setup: preview.setup, ...extra })
  const [reading, setReading] = useState<PreviewRow | null>(null)
  const remove = (row: PreviewRow) => { onChange({ ...preview, rows: preview.rows.filter((other) => other.employee_id !== row.employee_id) }); app.notify(`${row.name} is left out of this run. Press Preview again to bring them back.`) }
  const toggleHold = (row: PreviewRow) => {
    const now = !holds[row.employee_id]
    setHolds({ ...holds, [row.employee_id]: now })
    app.notify(now ? `${row.name}'s payslip will be saved on hold (not paid until released).` : `${row.name}'s payslip will be saved without a hold.`)
  }
  const recalc = async (id: number) => {
    try {
      const again = await api<{ payslips: PreviewRow[] }>(`/payroll/preview?${preview.org}`, { method: 'POST', body: request({ employee_ids: [id] }) })
      onChange({ ...preview, rows: preview.rows.map((row) => (row.employee_id === id ? again.payslips[0] ?? row : row)) })
      app.notify('Payslip calculated again.')
    } catch (failure) { app.notify(fail(failure, 'Could not calculate the payslip.'), 'bad') }
  }
  const needle = find.trim().toLowerCase()
  const rows = needle ? preview.rows.filter((row) => row.name.toLowerCase().includes(needle) || row.code.toLowerCase().includes(needle)) : preview.rows
  const all = rows.length > 0 && rows.every((row) => ticks[row.employee_id])
  const at = Math.min(page, Math.max(1, Math.ceil(rows.length / size)))
  const shown = rows.slice((at - 1) * size, at * size)
  const mayDisburse = can(app.account, 'approve:payroll')
  return (
    <div className="pv">
      <h3 className="pv-title">Employees Payslips <span className="muted">{month} {preview.year}</span>
        <button type="button" className="icon-btn pv-pdf" aria-label="Print or save the previewed payslips as PDF" title="PDF" disabled={!preview.rows.length} onClick={() => printPreview(preview)}><Icon name="file" /></button>
      </h3>
      <div className="table-wrap">
        <table className="wide pv-table">
          <thead><tr>
            <th><input type="checkbox" aria-label="Select all payslips" checked={all} onChange={(event) => setTicks({ ...ticks, ...Object.fromEntries(rows.map((row) => [row.employee_id, event.target.checked])) })} /></th>
            <th>S#</th><th>Employee Name</th><th>Employee Details</th><th>Payroll Setup</th><th>Payslip Detail</th><th>Total Salary</th><th>Remarks</th><th />
          </tr></thead>
          <tbody>
            {shown.map((row, index) => {
              const held = Boolean(holds[row.employee_id] || row.held)
              return [
                <tr key={`${row.employee_id}-main`} className={ticks[row.employee_id] ? 'is-checked' : undefined}>
                  <td><input type="checkbox" aria-label={`Select ${row.name}`} checked={Boolean(ticks[row.employee_id])} onChange={(event) => setTicks({ ...ticks, [row.employee_id]: event.target.checked })} /></td>
                  <td>{(at - 1) * size + index + 1}</td>
                  <td><EmployeeCell code={row.code} name={row.name} /></td>
                  <td><DetailsCell details={row.details} /></td>
                  <td>{row.payroll_setup}</td>
                  <td><KeyValue rows={[['Payslip Period', row.payslip_period], ['Annual Salary', plain(row.annual_salary)]]} /></td>
                  <td className={Number(row.net) < 0 ? 'bad pv-net' : 'pv-net'}>{plain(row.net)}{held ? <div className="muted">On hold</div> : null}</td>
                  <td>{row.remarks.length ? <ul className="pv-remarks">{row.remarks.map((line) => <li key={line}>{line}</li>)}</ul> : '--'}</td>
                  <td className="pv-actions">
                    <button type="button" className="icon-btn" aria-label={`Remove ${row.name} from this run`} title="Remove from this run" onClick={() => remove(row)}><Icon name="x" /></button>
                    <button type="button" className="icon-btn" aria-label={`Calculate ${row.name} again`} title="Calculate again" onClick={() => void recalc(row.employee_id)}><Icon name="refresh" /></button>
                    <button type="button" className={`icon-btn${held ? ' on' : ''}`} aria-pressed={held} disabled={row.held} aria-label={`Hold the salary of ${row.name}`} title={row.held ? 'On hold (Hold Salary request)' : held ? 'Saved on hold: press to release' : 'Save on hold'}
                      onClick={() => toggleHold(row)}><Icon name="pause" /></button>
                    {row.remarks.length ? <button type="button" className="icon-btn warn" aria-label={`Remarks for ${row.name}`} title="Show the remarks" onClick={() => setReading(row)}><Icon name="alert" /></button> : null}
                  </td>
                </tr>,
                <tr key={`${row.employee_id}-lines`} className={ticks[row.employee_id] ? 'pv-lines is-checked' : 'pv-lines'}>
                  <td />
                  <td />
                  <td colSpan={7}>
                    <div className="pv-grid">
                      <PreviewLines title="Earnings" lines={row.earnings} total={row.earnings_total} />
                      <PreviewLines title="Deductions" lines={row.deductions} total={row.deductions_total} />
                      <PreviewLines title="Others" lines={row.others} total={row.others_total} />
                    </div>
                    <div className="pv-sum">
                      <b>Total Salary:</b> {plain(Number(row.earnings_total) + Number(row.others_total))} - {plain(row.deductions_total)} = <b className={Number(row.net) < 0 ? 'bad' : ''}>{plain(row.net)}</b>
                      <button type="button" className="link-btn" disabled={busy} onClick={() => onSave([row.employee_id], false)}>Save</button>
                      {mayDisburse ? <button type="button" className="link-btn" disabled={busy} onClick={() => onSave([row.employee_id], true)}>Save-Disburse</button> : null}
                    </div>
                  </td>
                </tr>,
              ]
            })}
            {rows.length ? null : <tr><td colSpan={9} className="empty">{needle ? 'No Record Found' : 'No payslip left to save. Press Apply to see the saved payslips; Unsave brings a person back to this list.'}</td></tr>}
          </tbody>
        </table>
      </div>
      <Pager page={at} size={size} total={rows.length} onPage={onPage} />
      {reading ? <Modal title={`Remarks: (${reading.code}) ${reading.name}`} onClose={() => setReading(null)}><ul className="pv-remarks">{reading.remarks.map((line) => <li key={line}>{line}</li>)}</ul></Modal> : null}
      {preview.notesTotal ? <details className="skipped"><summary>{preview.notesTotal} left out of the preview</summary><ul>{preview.notes.map((line) => <li key={line}>{line}</li>)}</ul></details> : null}
    </div>
  )
}
const processExtras = (setups: string[]): Extra[] => [
  { key: 'setup', label: 'Payroll Setup', type: 'select', options: setups, all: '--ALL--' },
  { key: 'period', label: 'Payslip Period', type: 'select', options: ['Monthly Payslip'], initial: 'Monthly Payslip' },
  { key: 'pay_schedule', label: 'Pay Schedule', type: 'select', options: ['Monthly'], initial: 'Monthly' },
  { key: 'month', label: 'Payslip Month', type: 'select', options: MONTHS, all: '--ALL--' },
  { key: 'year', label: 'Year', type: 'select', options: YEARS, all: '--ALL--' },
  { key: 'payslip_type', label: 'Payslip Type', type: 'select', options: ['All', 'Salary', 'FnF'], initial: 'All' },
  { key: 'disburse', label: 'Disburse', type: 'select', options: ['Yes', 'No'], all: 'ALL' },
  { key: 'status', label: 'Action', type: 'select', options: ['Pending', 'Approved', 'Rejected'], all: '--ALL--' },
  { key: 'request_type', label: 'Request Type', type: 'select', options: ['My Requests'], all: 'ALL Requests' },
  { key: 'move_to_fnf', label: 'Move To FnF', type: 'select', options: ['Yes', 'No'], all: 'ALL' },
  { key: 'only_remaining', label: 'Only Remaining Employees', type: 'check' },
]

/** Process Payroll: payslips by month, Run Payroll, disburse and delete. */
export function ProcessPayroll() {
  const app = useApp()
  const setups = useSetups()
  const data = usePayslips('All')
  const [open, setOpen] = useState(true)
  const [checked, setChecked] = useState<Record<number, boolean>>({})
  const [running, setRunning] = useState(false)
  const [sheeting, setSheeting] = useState(false)
  const [view, setView] = useState<Payslip | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [holds, setHolds] = useState<Record<number, boolean>>({})
  const [ticks, setTicks] = useState<Record<number, boolean>>({})
  const [saving, setSaving] = useState(false)
  const [runPage, setRunPage] = useState(1)
  const [runSize, setRunSize] = useState(10)
  const [runFind, setRunFind] = useState('')
  const [box, setBox] = useState('')  // the Search box of the saved list: sent to the server a moment after typing stops
  const [previewing, setPreviewing] = useState(false)
  const extras = useMemo(() => processExtras(setups), [setups])
  useEffect(() => {
    if (box === data.search) return undefined
    const timer = window.setTimeout(() => data.find(box), 400)
    return () => window.clearTimeout(timer)
  }, [box]) // eslint-disable-line react-hooks/exhaustive-deps
  const runPreview = async (values: Values) => {
    const year = Number(values.year)
    const month = MONTHS.indexOf(values.month) + 1
    if (!year || month < 1) { app.notify('Choose the Payslip Month and Year, then press Preview.', 'bad'); return }
    const setup = values.setup && values.setup !== '--ALL--' ? values.setup : ''
    const org = orgQuery(values)
    setPreviewing(true)
    try {
      const found = await api<{ payslips: PreviewRow[]; notes: string[]; notes_total: number }>(`/payroll/preview?${org}`, {
        method: 'POST',
        body: { year, month, payroll_setup: setup, only_remaining: values.only_remaining === 'true', move_to_fnf: values.move_to_fnf && values.move_to_fnf !== 'ALL' ? values.move_to_fnf : '' },
      })
      setPreview({ rows: found.payslips, notes: found.notes, notesTotal: found.notes_total, year, month, setup, org, values })
      setHolds({})
      setTicks({})
      setChecked({})
      setRunPage(1)
      setRunFind('')
    } catch (failure) { setPreview(null); app.notify(fail(failure, 'Could not preview the payslips.'), 'bad') } finally { setPreviewing(false) }
  }
  /** With a run list on screen, Download Sheet makes the Excel sheet of that list as it stands (nothing is saved), so it can be checked by hand before Save. */
  const downloadPreviewSheet = async (shown: Preview) => {
    try {
      if (!shown.rows.length) { await downloadFile(`/payroll/payslips/sheet?${shown.org}&year=${shown.year}&month=${shown.month}&payroll_setup=${encodeURIComponent(shown.setup)}`, ''); return }
      const mine = shown.values
      await downloadFile(`/payroll/preview/sheet?${shown.org}`, '', {
        year: shown.year, month: shown.month, payroll_setup: shown.setup, employee_ids: shown.rows.map((row) => row.employee_id),
        move_to_fnf: mine.move_to_fnf && mine.move_to_fnf !== 'ALL' ? mine.move_to_fnf : '',
      })
    } catch (failure) { app.notify(fail(failure, 'Could not download the sheet.'), 'bad') }
  }
  /** Save / Save-Disburse on the run list: the chosen people get their payslip and leave the run list. One list is on screen at a time: the saved payslips show when Apply is pressed. A saved payslip is final. */
  const saveRun = async (people: number[], disburseToo: boolean) => {
    if (!preview) return
    if (!people.length) { app.notify('Tick the payslips to save, or use Save All.', 'warn'); return }
    setSaving(true)
    try {
      const done = await api<{ saved: number; disbursed: number; waiting: number; held: number; skipped: string[]; skipped_total: number }>(`/payroll/save?${preview.org}`, {
        method: 'POST', body: { year: preview.year, month: preview.month, payroll_setup: preview.setup, employee_ids: people, hold_ids: people.filter((id) => holds[id] || preview.rows.find((row) => row.employee_id === id)?.held), disburse: disburseToo },
      })
      const parts = [`${done.saved} payslip(s) saved for ${MONTHS[preview.month - 1]} ${preview.year}`]
      if (disburseToo) parts.push(`${done.disbursed} disbursed${done.waiting ? `, ${done.waiting} waiting for approval or on hold` : ''}`)
      app.notify(`${parts.join('; ')}. Press Apply to see the saved payslips.`, done.saved ? 'ok' : 'warn')
      setPreview({ ...preview, rows: preview.rows.filter((row) => !people.includes(row.employee_id)) })
      setTicks({})
    } catch (failure) { app.notify(fail(failure, 'Could not save the payslips.'), 'bad') } finally { setSaving(false) }
  }
  const ticked = preview ? preview.rows.filter((row) => ticks[row.employee_id]).map((row) => row.employee_id) : []
  const mayDisburse = can(app.account, 'approve:payroll')
  const ids = Object.entries(checked).filter(([, on]) => on).map(([id]) => Number(id))
  const selected = preview ? ticked.length : ids.length
  const disburse = async (list: number[]) => {
    try {
      const result = await api<{ changed: number }>('/payroll/payslips/disburse', { method: 'POST', body: { ids: list } })
      app.notify(result.changed ? `${result.changed} payslip(s) disbursed.` : 'Only approved payslips that are not on hold can be disbursed.', result.changed ? 'ok' : 'warn')
      setChecked({})
      data.reload()
    } catch (failure) { app.notify(fail(failure, 'Could not disburse.'), 'bad') }
  }
  /** Reverse Disbursement: disbursed payslips go back to the payroll list as Approved and not disbursed (the lock day applies). */
  const reverseDisbursement = async (list: number[]) => {
    if (!await app.confirm({ title: 'Reverse disbursement', message: `Reverse the disbursement of ${list.length} payslip(s)? They leave this list and the employees go back to Run Payroll. Final settlements stay as they are.`, confirmLabel: 'Reverse' })) return
    try {
      const result = await api<{ changed: number; kept: number }>('/payroll/payslips/reverse-disbursement', { method: 'POST', body: { ids: list } })
      app.notify(result.changed ? `${result.changed} payslip(s) reversed. Run Payroll lists them again.` : 'Only disbursed salary payslips can be reversed.', result.changed ? 'ok' : 'warn')
      setChecked({})
      data.reload()
    } catch (failure) { app.notify(fail(failure, 'Could not reverse the disbursement.'), 'bad') }
  }
  /** Unsave: take saved payslips back so the payroll can be edited and saved again (all of the month, or only these people). HR can do this at any time, also after the lock day. */
  const unsave = async (year: number, month: number, setup: string, people: number[], filters: Values) => {
    const what = people.length ? `${people.length} payslip(s) of ${MONTHS[month - 1]} ${year}` : `the whole ${MONTHS[month - 1]} ${year} payroll for the filters on screen`
    if (!await app.confirm({ title: 'Unsave payroll', message: `Unsave ${what}? Payslips already disbursed stay. They can be run and saved again.`, confirmLabel: 'Unsave' })) return
    try {
      const done = await api<{ unsaved: number; kept_total: number }>(`/payroll/unsave?${orgQuery(filters)}`, { method: 'POST', body: { year, month, payroll_setup: setup, employee_ids: people } })
      app.notify(`${done.unsaved} payslip(s) unsaved${done.kept_total ? `; ${done.kept_total} already disbursed and kept` : ''}. Run Payroll lists them again.`, done.unsaved ? 'ok' : 'warn')
      setChecked({})
      data.reload()
    } catch (failure) { app.notify(fail(failure, 'Could not unsave the payroll.'), 'bad') }
  }
  const unsaveTicked = (everybody: boolean) => {
    const chosen = data.filters
    const month = chosen?.month && chosen.month !== '--ALL--' ? MONTHS.indexOf(chosen.month) + 1 : 0
    const year = Number(chosen?.year)
    if (!chosen || month < 1 || !year) { app.notify('Choose the Payslip Month and Year, press Apply, then Unsave.', 'warn'); return }
    const people = everybody ? [] : [...new Set(data.rows.filter((row) => checked[row.id]).map((row) => row.employee_id))]
    if (!everybody && !people.length) { app.notify('Tick the payslips to unsave, or use Unsave All.', 'warn'); return }
    void unsave(year, month, chosen.setup && chosen.setup !== '--ALL--' ? chosen.setup : '', people, chosen)
  }
  const emailPayslips = () => {
    if (!ids.length) { app.notify('Tick the payslips to email.', 'warn'); return }
    app.notify('Payslip email needs the mail server to be set on Organization > Email Settings.', 'warn')
  }
  const remove = async (slip: Payslip) => {
    app.patch({ rowMenu: null })
    if (!await app.confirm({ title: 'Delete payslip', message: `Delete the ${MONTHS[slip.month - 1]} ${slip.year} payslip of ${slip.name}?`, confirmLabel: 'Delete' })) return
    try { await api(`/payroll/payslips/${slip.id}`, { method: 'DELETE' }); app.notify('Payslip deleted.'); data.reload() } catch (failure) { app.notify(fail(failure, 'Could not delete.'), 'bad') }
  }
  return (
    <Panel title="Process Payroll" extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? (
        <OrgFilters key={setups.join('|')} extras={extras} onApply={(values) => { setPreview(null); setTicks({}); data.apply(values) }}>
          {(values) => <Button variant="ghost" disabled={previewing} onClick={() => void runPreview(values)}>{previewing ? 'Preview…' : 'Preview'}</Button>}
        </OrgFilters>
      ) : null}
      <div className="table-tools process-actions">
        <div className="toolbar-btns">
          {preview ? (
            <>
              <Button variant="ghost" disabled={saving || !preview.rows.length} onClick={() => void saveRun(preview.rows.map((row) => row.employee_id), false)}>Save All</Button>
              <Button variant="ghost" disabled={saving || !ticked.length} onClick={() => void saveRun(ticked, false)}>Save</Button>
              {mayDisburse ? <Button variant="ghost" disabled={saving || !ticked.length} onClick={() => void saveRun(ticked, true)}>Save-Disburse</Button> : null}
            </>
          ) : null}
          <Button variant="ghost" disabled={Boolean(preview) || !ids.length} onClick={emailPayslips}>Send Payslip Email</Button>
          <Button variant="ghost" onClick={() => (preview ? void downloadPreviewSheet(preview) : setSheeting(true))}>Download Sheet</Button>
          <Button variant="ghost" disabled={Boolean(preview) || !ids.length} onClick={() => void disburse(ids)}>Disburse</Button>
          {mayDisburse ? <Button variant="ghost" disabled={Boolean(preview) || !ids.length} onClick={() => void reverseDisbursement(ids)}>Reverse Disbursement</Button> : null}
          <Button variant="ghost" disabled={Boolean(preview)} onClick={() => unsaveTicked(false)}>Unsave</Button>
          <Button variant="ghost" disabled={Boolean(preview)} onClick={() => unsaveTicked(true)}>Unsave All</Button>
          <Button onClick={() => setRunning(true)}>+ Run Payroll</Button>
        </div>
      </div>
      <div className="table-tools">
        <div className="tools-left">
          <label className="show-rec">Show<select className="input mini" value={preview ? runSize : data.size} onChange={(event) => { const next = Number(event.target.value); if (preview) { setRunSize(next); setRunPage(1) } else data.setSize(next) }}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
          <SelectedCount count={selected} />
        </div>
        <input className="input mini-search" type="search" placeholder="Search name or code" aria-label="Search" value={preview ? runFind : box}
          onChange={(event) => { if (preview) { setRunFind(event.target.value); setRunPage(1) } else setBox(event.target.value) }} />
      </div>
      {preview ? <PreviewPanel preview={preview} holds={holds} setHolds={setHolds} ticks={ticks} setTicks={setTicks} busy={saving} onSave={(people, disburseToo) => void saveRun(people, disburseToo)} onChange={setPreview} page={runPage} size={runSize} onPage={setRunPage} find={runFind} /> : (
      <>
      <PayslipTable data={data} checked={checked} setChecked={setChecked} actions={(slip) => (
        <RecordMenu token={`payslip:${slip.id}`}>
          <MenuButton onClick={() => { app.patch({ rowMenu: null }); setView(slip) }}>View Payslip</MenuButton>
          {slip.status === 'Approved' && !slip.disbursed && !slip.held ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void disburse([slip.id]) }}>Disburse</MenuButton> : null}
          {slip.disbursed && slip.payslip_type === 'Salary' && mayDisburse ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void reverseDisbursement([slip.id]) }}>Reverse Disbursement</MenuButton> : null}
          {!slip.disbursed && slip.payslip_type === 'Salary' ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); void unsave(slip.year, slip.month, slip.payroll_setup, [slip.employee_id], data.filters ?? {}) }}>Unsave</MenuButton> : null}
          {slip.status !== 'Approved' ? <MenuButton onClick={() => void remove(slip)}>Delete</MenuButton> : null}
        </RecordMenu>
      )} />
      </>
      )}
      {running ? <RunModal filters={data.filters} setups={setups} onClose={() => setRunning(false)} onPreview={(values) => void runPreview(values)} /> : null}
      {sheeting ? <RunModal sheetOnly filters={data.filters} setups={setups} onClose={() => setSheeting(false)} onPreview={() => undefined} /> : null}
      {view ? <PayslipView slip={view} onClose={() => setView(null)} /> : null}
    </Panel>
  )
}

/** Payslip Approvals: approve or reject generated payslips (Pending by default). */
export function PayslipApprovals({ type = 'Salary', title = 'Payslip Approvals' }: { type?: 'Salary' | 'FnF'; title?: string } = {}) {
  const app = useApp()
  const setups = useSetups()
  const data = usePayslips(type)
  const [open, setOpen] = useState(true)
  const [checked, setChecked] = useState<Record<number, boolean>>({})
  const [view, setView] = useState<Payslip | null>(null)
  const extras = useMemo<Extra[]>(() => [
    { key: 'setup', label: 'Payroll Setup', type: 'select', options: setups, all: '--ALL--' },
    { key: 'code', label: 'Employee Code', type: 'text' }, { key: 'name', label: 'Employee Name', type: 'text' },
    { key: 'month', label: 'Payslip Month', type: 'select', options: MONTHS, all: '--ALL--' }, { key: 'year', label: 'Year', type: 'select', options: YEARS, all: '--ALL--' },
    { key: 'status', label: 'Status', type: 'select', options: ['Pending', 'Approved', 'Rejected'], all: '--ALL--', initial: 'Pending' },
    { key: 'disburse', label: 'Disburse', type: 'select', options: ['Yes', 'No'], all: 'ALL' },
  ], [setups])
  // "Show Approved": the payslips that can still be reversed (approved, not yet disbursed), set in the form and applied in one click
  const [patch, setPatch] = useState<{ nonce: number; values: Values } | undefined>()
  // Open with the default filter (Pending) already applied, so the approver sees the queue straight away.
  const loadedFirst = useRef(false)
  useEffect(() => {
    if (loadedFirst.current) return
    loadedFirst.current = true
    data.apply(initialOf(extras))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const [asking, setAsking] = useState<{ ids: number[]; decision: 'Approved' | 'Rejected' | 'Reversed' } | null>(null)
  const decide = (list: number[], decision: 'Approved' | 'Rejected' | 'Reversed') => { app.patch({ rowMenu: null }); setAsking({ ids: list, decision }) }
  const confirm = async (reason: string) => {
    if (!asking) return
    try {
      const result = await api<{ changed: number }>('/payroll/payslips/decision', { method: 'POST', body: { ids: asking.ids, decision: asking.decision, remark: reason } })
      setAsking(null)
      app.notify(result.changed ? `${result.changed} payslip(s) ${asking.decision.toLowerCase()}.` : asking.decision === 'Reversed' ? 'Nothing to reverse: only approved or rejected payslips that are not disbursed can be reversed.' : `No payslip was ${asking.decision.toLowerCase()}.`, result.changed ? 'ok' : 'warn')
      setChecked({})
      data.reload()
      if (type === 'FnF' && asking.decision === 'Approved' && result.changed) void app.reloadEmployees()
    } catch (failure) { return fail(failure, 'Could not update the payslips.') }
  }
  const ids = Object.entries(checked).filter(([, on]) => on).map(([id]) => Number(id))
  return (
    <Panel title={title} extra={<FilterToggle onClick={() => setOpen(!open)} />}>
      {open ? (
        <OrgFilters key={setups.join('|')} extras={extras} onApply={data.apply} patch={patch}>
          {type === 'Salary' ? (values) => <Button variant="ghost" onClick={() => { const chosen = { status: 'Approved', disburse: 'No' }; setPatch({ nonce: Date.now(), values: chosen }); data.apply({ ...values, ...chosen }) }}>Show Approved</Button> : null}
        </OrgFilters>
      ) : null}
      <div className="table-tools">
        <label className="show-rec">Show<select className="input mini" value={data.size} onChange={(event) => data.setSize(Number(event.target.value))}>{[10, 25, 50, 100].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
        <SelectedCount count={ids.length} />
        <div className="toolbar-btns">
          {type === 'Salary' ? <Button variant="ghost" disabled={!ids.length} onClick={() => decide(ids, 'Reversed')}>Reverse</Button> : null}
          <Button variant="ghost" disabled={!ids.length} onClick={() => decide(ids, 'Rejected')}>Reject</Button>
          <Button disabled={!ids.length} onClick={() => decide(ids, 'Approved')}>Approve</Button>
          {data.filters?.status === 'Pending' && data.total ? <Button onClick={() => void data.pendingIds().then((all) => { if (all.length > 5000) app.notify('Narrow the filters: at most 5000 payslips can be approved at once.', 'warn'); else if (all.length) decide(all, 'Approved') }).catch((failure) => app.notify(fail(failure, 'Could not load the payslips.'), 'bad'))}>{`Approve All (${data.total})`}</Button> : null}
        </div>
      </div>
      <PayslipTable data={data} checked={checked} setChecked={setChecked} actions={(slip) => (
        <RecordMenu token={`payslip-approval:${slip.id}`}>
          <MenuButton onClick={() => { app.patch({ rowMenu: null }); setView(slip) }}>View Payslip</MenuButton>
          {slip.status === 'Pending' ? <MenuButton onClick={() => decide([slip.id], 'Approved')}>Approve</MenuButton> : null}
          {slip.status === 'Pending' ? <MenuButton onClick={() => decide([slip.id], 'Rejected')}>Reject</MenuButton> : null}
          {type === 'Salary' && slip.status !== 'Pending' && !slip.disbursed ? <MenuButton onClick={() => decide([slip.id], 'Reversed')}>Reverse {slip.status === 'Rejected' ? 'Rejection' : 'Approval'}</MenuButton> : null}
        </RecordMenu>
      )} />
      {view ? <PayslipView slip={view} onClose={() => setView(null)} /> : null}
      {asking ? (
        <ConfirmDialog
          title={asking.decision === 'Approved' ? 'Approve payslips?' : asking.decision === 'Reversed' ? 'Reverse approval' : 'Reject payslips'} confirmLabel={asking.decision === 'Approved' ? 'Approve' : asking.decision === 'Reversed' ? 'Reverse' : 'Reject'}
          reasonLabel={asking.decision === 'Rejected' ? 'Reason for rejecting' : asking.decision === 'Reversed' ? 'Reason for reversing' : 'Remarks (optional)'} reasonRequired={asking.decision !== 'Approved'}
          onConfirm={confirm} onCancel={() => setAsking(null)}
        >
          <p>{asking.decision === 'Approved' ? `Approve ${asking.ids.length} payslip(s)? Approved payslips can be disbursed.` : asking.decision === 'Reversed' ? `Reverse the approval (or rejection) of ${asking.ids.length} payslip(s)? They go back to Pending. Disbursed payslips and final settlements stay as they are.` : `Reject ${asking.ids.length} payslip(s)? They go back for correction and the run can be repeated.`}</p>
        </ConfirmDialog>
      ) : null}
    </Panel>
  )
}

type DistributionRow = { employee_id: number; code: string; name: string; details: Details; parts: { station: string; percent: string; amount: string }[]; total: string; payslip: boolean }

/** Process Salary Distribution: split each employee's net salary of a month across stations. */
type BankLine = { code: string; name: string; account: string; bank: string; bank_code: string; amount: string; type: string; unique_id: string }
type BankAdvice = { rows: BankLine[]; skipped: string[]; total: string; label: string }

/** Bank advice: the file the bank takes to pay a month's salaries by transfer (UBL IBFT layout), with who is left out and why. */
function BankAdvicePanel() {
  const app = useApp()
  const [month, setMonth] = useState(MONTHS[now.getMonth() === 0 ? 11 : now.getMonth() - 1])
  const [year, setYear] = useState(String(now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear()))
  const [group, setGroup] = useState('')
  const [entity, setEntity] = useState('')
  const [entities, setEntities] = useState<string[]>([])
  useEffect(() => { recordNames('constant-processing-entity').then(setEntities).catch(() => setEntities([])) }, [])
  const [label, setLabel] = useState('')
  const [advice, setAdvice] = useState<BankAdvice | null>(null)
  const [busy, setBusy] = useState(false)
  const groups = useMemo(() => [...new Set(app.employees.map((employee) => employee.group).filter((item) => item && item !== '--'))].sort(), [app.employees])
  const params = () => query({ year: Number(year), month: MONTHS.indexOf(month) + 1, employee_group: group, entity: entity.trim(), label: label.trim() })
  const preview = async () => {
    setBusy(true)
    try { setAdvice(await api<BankAdvice>(`/payroll/bank-advice?${params()}`)) } catch (failure) { setAdvice(null); app.notify(fail(failure, 'Could not prepare the bank file.'), 'bad') } finally { setBusy(false) }
  }
  const download = async () => {
    try { await downloadFile(`/payroll/bank-advice/file?${params()}`, `IBFT-Payroll${month}-${year.slice(2)}.csv`) } catch (failure) { app.notify(fail(failure, 'Could not download the file.'), 'bad') }
  }
  return (
    <Panel title="Bank Advice (IBFT file)">
      <div className="filters">
        <label className="field"><span>Month</span><select className="input" value={month} onChange={(event) => setMonth(event.target.value)}>{MONTHS.map((item) => <option key={item}>{item}</option>)}</select></label>
        <label className="field"><span>Year</span><select className="input" value={year} onChange={(event) => setYear(event.target.value)}>{YEARS.map((item) => <option key={item}>{item}</option>)}</select></label>
        <div className="field"><span>Employee Group</span><MultiFilter label="Employee Group" all="" value={group} options={groups} onChange={setGroup} /></div>
        <div className="field"><span>Processing Entity</span><MultiFilter label="Processing Entity" all="" value={entity} options={entities} onChange={setEntity} /></div>
        <label className="field"><span>Remarks Label</span><input className="input" value={label} placeholder="Defaults to the group's first word" onChange={(event) => setLabel(event.target.value)} /></label>
      </div>
      <div className="filter-actions"><Button onClick={() => void preview()} disabled={busy}>{busy ? 'Working…' : 'Preview'}</Button><Button variant="ghost" onClick={() => void download()} disabled={!advice?.rows.length}>Download CSV</Button></div>
      {advice ? (
        <>
          <p className="muted">{advice.rows.length} payment(s), total <b>{money(advice.total)}</b>. Remarks: {advice.label}.</p>
          <div className="table-wrap">
            <table className="wide slim">
              <thead><tr><th>S#</th><th>Unique ID</th><th>Type</th><th>Beneficiary</th><th>Account No</th><th>Bank</th><th>Code</th><th>Amount</th></tr></thead>
              <tbody>
                {advice.rows.map((row, index) => <tr key={row.unique_id}><td>{index + 1}</td><td>{row.unique_id}</td><td>{row.type}</td><td>{row.name} <span className="muted">({row.code})</span></td><td>{row.account}</td><td>{row.bank}</td><td>{row.bank_code || '--'}</td><td>{money(row.amount)}</td></tr>)}
                {advice.rows.length ? null : <tr><td colSpan={8} className="empty">Nobody can be paid by bank for these filters.</td></tr>}
              </tbody>
            </table>
          </div>
          {advice.skipped.length ? <details className="skipped"><summary>{advice.skipped.length} left out</summary><ul>{advice.skipped.map((line) => <li key={line}>{line}</li>)}</ul></details> : null}
        </>
      ) : null}
    </Panel>
  )
}

export function ProcessSalaryDistribution() {
  const app = useApp()
  const [result, setResult] = useState<{ errors: string[]; rows: DistributionRow[] } | null>(null)
  const [errors, setErrors] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const extras = useMemo<Extra[]>(() => [
    { key: 'month', label: 'Month', type: 'select', options: MONTHS, initial: MONTHS[now.getMonth()] },
    { key: 'year', label: 'Year', type: 'select', options: YEARS, initial: String(now.getFullYear()) },
  ], [])
  const preview = async (values: Values) => {
    setBusy(true)
    try {
      const outcome = await api<{ errors: string[]; rows: DistributionRow[] }>(`/payroll/distribution/preview?${orgQuery(values)}`, { method: 'POST', body: { year: Number(values.year), month: MONTHS.indexOf(values.month) + 1 } })
      setResult(outcome)
      setErrors(outcome.errors)
    } catch (failure) {
      app.notify(fail(failure, 'Could not preview.'), 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Panel title="Process Salary Distribiution">
      <OrgFilters extras={extras} onApply={(values) => void preview(values)}>{busy ? <span className="muted">Working…</span> : null}</OrgFilters>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>Employee Name</th><th>Employee Details</th><th>Salary Distribution Detail</th><th>Total Salary</th></tr></thead>
          <tbody>
            {(result?.rows ?? []).map((row) => (
              <tr key={row.employee_id}>
                <td><EmployeeCell code={row.code} name={row.name} /></td>
                <td><DetailsCell details={row.details} /></td>
                <td>{row.parts.length ? <KeyValue rows={row.parts.map((part) => [`${part.station} (${part.percent}%)`, money(part.amount)])} /> : '--'}{row.payslip ? null : <div className="muted">No payslip for this month</div>}</td>
                <td>{money(row.total)}</td>
              </tr>
            ))}
            {result?.rows.length ? null : <tr><td colSpan={4} className="empty">{result ? 'No Record Found' : 'Select Criteria and Press Preview Button'}</td></tr>}
          </tbody>
        </table>
      </div>
      <BankAdvicePanel />
      {errors.length ? (
        <Modal title="You can not proceed because following error exist" onClose={() => setErrors([])}>
          <table className="wide"><thead><tr><th>S#</th><th>Error</th></tr></thead><tbody>{errors.map((line, index) => <tr key={line}><td>{index + 1}</td><td>{line}</td></tr>)}</tbody></table>
          <div className="filter-actions"><Button onClick={() => setErrors([])}>Ok</Button></div>
        </Modal>
      ) : null}
    </Panel>
  )
}

import { useEffect, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { anyDef, ATTENDANCE_FLAGS } from '../../data/catalogs'
import type { ConstantDef } from '../../data/constants'
import { ApiError, api } from '../../lib/api'
import { chainProblem, defaultChainFor, loadChains, parseChain, saveChains, type Chain } from '../../lib/chains'
import { recordNames } from '../../lib/options'
import { useApp } from '../../state/AppProvider'
import { ApprovalChainEditor } from '../lists/ApprovalChainEditor'
import { CatalogTable } from '../lists/CatalogTable'
import { Button, ButtonLink } from '../ui/Button'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

type GeneralField = { key: string; label: string; type?: 'select' | 'text' | 'number'; options?: string[]; defaultValue?: string }
/** One accordion: an approval chain saved under `chain`, plain fields, or the report signature block. */
type Section = { title: string; chain?: string; fields?: GeneralField[]; signatures?: boolean }

export type SettingsTab =
  | { id: string; label: string; kind: 'catalog'; def: ConstantDef; /** A "View Report" button next to the Add button, linking to this report. */ report?: string }
  | { id: string; label: string; kind: 'general'; screen: string; sections: Section[] }
  | { id: string; label: string; kind: 'flags' }
  | { id: string; label: string; kind: 'compensatory' }
  /** Drawn by the page through `render`. */
  | { id: string; label: string; kind: 'custom' }

const catalogTab = (catalogId: string, id: string): SettingsTab => {
  const def = anyDef(catalogId) as ConstantDef
  return { id, label: def.label, kind: 'catalog', def }
}

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

export const ATTENDANCE_SETTINGS: SettingsTab[] = [
  { ...catalogTab('shift', 'shift'), report: '/reports/shiftPlanReport' } as SettingsTab,
  catalogTab('exemption-reason-type', 'exemptionReasonType'),
  catalogTab('attendance-reason-type', 'attendanceReasonType'),
  catalogTab('attendance-penalty-rule', 'attendancePenaltyRule'),
  { id: 'attendanceFlagsExemption', label: 'Attendance Flags Exemption', kind: 'flags' },
  {
    id: 'attendanceRequestSettings', label: 'General Attendance Setting', kind: 'general', screen: 'attendance-general', sections: [
      { title: 'Attendance Rules', fields: [
        { key: 'lateGraceMinutes', label: 'Late Arrival Grace (minutes)', type: 'number', defaultValue: '30' },
        { key: 'earlyGraceMinutes', label: 'Early Leaving Grace (minutes)', type: 'number', defaultValue: '0' },
      ] },
      { title: 'Attendance Request Forwarding', chain: 'attendance-request' },
      { title: 'Exemption Request Forwarding', chain: 'exemption-request' },
      { title: 'WorkSheet Request Forwarding', chain: 'worksheet' },
      { title: 'Remote Work Request Forwarding', chain: 'remote-work-request' },
      { title: 'Shift Request Forwarding', chain: 'shift-request' },
      { title: 'Attendance Close Forwarding', chain: 'attendance-close' },
      { title: 'Shift Transfer Request', chain: 'shift-transfer-request' },
      { title: 'Attendance Report Signatures', signatures: true },
      { title: 'Weekly Schedule Request Forwarding', chain: 'weekly-schedule-request' },
      { title: 'Off Day Request Forwarding', chain: 'off-day-request' },
    ],
  },
]

const chain = (title: string, key: string): Section => ({ title: `${title} Approval`, chain: key })

export const PAYROLL_SETTINGS: SettingsTab[] = [
  {
    id: 'PayrollSettings', label: 'General Payroll Setting', kind: 'general', screen: 'payroll-general', sections: [
      chain('Advance Salary', 'advance-salary'), chain('Overtime', 'overtime-request'), chain('Allowance', 'allowance'), chain('Deduction', 'deduction'),
      chain('Reimbursement', 'reimbursement'), chain('Bonus', 'bonus'), chain('Commission', 'commission'), chain('Salary Changes', 'salary-changes'),
      chain('Employee Payslips', 'employee-payslips'), chain('Loan', 'loan-request'), chain('Loan Adjustment', 'loan-adjustment'), chain('Leave Encashment', 'leave-encashment'),
      chain('Tax Adjustment', 'tax-adjustment'), chain('PF Withdrawal', 'pf-withdrawal'), chain('Allowance Changes', 'allowance-changes'), chain('Hold Salary', 'hold-salary'),
      chain('Gratuity Withdrawal', 'gratuity-withdrawal'),
    ],
  },
  catalogTab('opening-pf', 'OpeningPF'), catalogTab('recurring-allowance', 'EmployeeRecurringAllowances'), catalogTab('recurring-deduction', 'EmployeeRecurringDeductions'),
  catalogTab('fiscal-year', 'FiscalYear'), catalogTab('loan-type', 'GeneralLoanType'), catalogTab('forex', 'ForexExchangeRate'), catalogTab('cpr', 'CPR'),
  catalogTab('tax-adjustment-type', 'taxAdjustmentType'), catalogTab('withholding-tax-type', 'withholdingTaxType'), catalogTab('salary-distribution', 'SalaryDistribution'),
  catalogTab('allowance-rate', 'AllowanceRate'),
]

export const SEPARATION_SETTINGS: SettingsTab[] = [
  catalogTab('clearance-template', 'ClearanceTemplate'), catalogTab('questionnaire-category', 'ExitInterviewQuestionnaireCategory'), catalogTab('exit-interview-template', 'ExitInterviewTemplate'),
  {
    id: 'EmployeeSeprationSettings', label: 'General Setting', kind: 'general', screen: 'separation-general', sections: [
      { title: 'Final Settlement', chain: 'final-settlement' },
      { title: 'Clearance Setting', fields: [{ key: 'clearanceSameTime', label: 'Send Approval At Same Time (Clearance) ?', type: 'select', options: ['OFF', 'ON'], defaultValue: 'OFF' }] },
    ],
  },
]

export const LEAVE_SETTINGS: SettingsTab[] = [
  catalogTab('leave-type', 'leaveType'),
  { id: 'leaveQuota', label: 'Employee Leave Quota', kind: 'custom' },
  { id: 'OpeningleaveBalance', label: 'Opening leave Balance', kind: 'custom' },
  catalogTab('leave-reason-type', 'LeaveReasonType'),
  { id: 'compensatoryLeave', label: 'Compensatory Leave', kind: 'compensatory' },
  {
    id: 'leaveSettings', label: 'General Leave Settings', kind: 'general', screen: 'leave-general', sections: [
      { title: 'Compensation Leave Forwarding', chain: 'compensation-leave-request' },
      {
        title: 'Leave Quota Settings', fields: [
          { key: 'quotaStart', label: 'Leave Quota Start Date', type: 'select', options: ['Specific Date', 'Employee Joining Date'], defaultValue: 'Specific Date' },
          { key: 'quotaMonth', label: 'Month', type: 'select', options: MONTHS, defaultValue: 'July' },
          { key: 'quotaDay', label: 'Day', type: 'select', options: Array.from({ length: 31 }, (_, at) => String(at + 1)), defaultValue: '1' },
        ],
      },
      { title: 'Station Leave Setting', fields: [{ key: 'stationLeave', label: 'Allow Station Leave', type: 'select', options: ['Yes', 'No'], defaultValue: 'No' }] },
      { title: 'Leave Report Signatures', signatures: true },
    ],
  },
]

function Signatures({ values, set }: { values: Record<string, string>; set: (key: string, value: string) => void }) {
  const count = Math.max(0, Number(values.signatures ?? 0) || 0)
  return (
    <div className="filters">
      <div className="field">
        <span>Number of Signatures:</span>
        <div className="stepper">
          <button type="button" aria-label="Fewer signatures" onClick={() => set('signatures', String(Math.max(0, count - 1)))}>−</button>
          <b>{count}</b>
          <button type="button" aria-label="More signatures" onClick={() => set('signatures', String(Math.min(6, count + 1)))}>+</button>
        </div>
      </div>
      <label className="field toggle-field">
        <span>Include Designation Title</span>
        <input type="checkbox" checked={values.designation === 'ON'} onChange={(event) => set('designation', event.target.checked ? 'ON' : 'OFF')} />
      </label>
      {Array.from({ length: count }, (_, at) => (
        <label key={at} className="field">
          <span>Signature {at + 1} Title:</span>
          <input className="input" value={values[`signature${at + 1}`] ?? ''} onChange={(event) => set(`signature${at + 1}`, event.target.value)} />
        </label>
      ))}
    </div>
  )
}

/** Accordion of forwarding chains and plain settings, saved together. */
function GeneralSettings({ screen, sections }: { screen: string; sections: Section[] }) {
  const app = useApp()
  const [values, setValues] = useState<Record<string, string> | null>(null)
  const [chains, setChains] = useState<Record<string, Chain>>({})
  const [open, setOpen] = useState(sections[0]?.title ?? '')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    Promise.all([api<Record<string, string>>(`/settings/${screen}`), loadChains()])
      .then(([saved, savedChains]) => {
        setValues(saved)
        setChains(Object.fromEntries(sections.filter((section) => section.chain).map((section) => [section.chain as string, parseChain(savedChains[section.chain as string], section.chain as string)])))
      })
      .catch((error) => { setValues({}); app.notify(error instanceof ApiError ? error.message : 'Could not load the settings.', 'bad') })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [screen])

  if (!values) return <p className="muted"><Loading /></p>
  const set = (key: string, value: string) => setValues((current) => ({ ...(current ?? {}), [key]: value }))

  const save = async () => {
    const problem = sections.map((section) => (section.chain ? chainProblem(chains[section.chain]) && `${section.title}: ${chainProblem(chains[section.chain])}` : '')).find(Boolean)
    if (problem) { app.notify(problem, 'bad'); return }
    setBusy(true)
    try {
      await api(`/settings/${screen}`, { method: 'PUT', body: { values } })
      await saveChains(chains)
      app.notify('Settings saved.')
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not save the settings.', 'bad')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="accordion">
      {sections.map((section) => (
        <section key={section.title} className={open === section.title ? 'acc open' : 'acc'}>
          <button type="button" className="acc-head" aria-expanded={open === section.title} onClick={() => setOpen(open === section.title ? '' : section.title)}>
            <span>{section.title}</span><span aria-hidden="true">{open === section.title ? '▴' : '▾'}</span>
          </button>
          {open === section.title ? (
            <div className="acc-body">
              {section.chain ? <ApprovalChainEditor value={chains[section.chain] ?? defaultChainFor(section.chain)} onChange={(next) => setChains((current) => ({ ...current, [section.chain as string]: next }))} /> : null}
              {section.fields ? (
                <div className="filters">
                  {section.fields.map((field) => (
                    <label key={field.key} className="field">
                      <span>{field.label}</span>
                      {field.type === 'select' ? (
                        <select className="input" value={values[field.key] ?? field.defaultValue ?? ''} onChange={(event) => set(field.key, event.target.value)}>
                          {(field.options ?? []).map((option) => <option key={option}>{option}</option>)}
                        </select>
                      ) : (
                        <input className="input" type={field.type === 'number' ? 'number' : 'text'} value={values[field.key] ?? field.defaultValue ?? ''} onChange={(event) => set(field.key, event.target.value)} />
                      )}
                    </label>
                  ))}
                </div>
              ) : null}
              {section.signatures ? <Signatures values={Object.fromEntries(Object.entries(values).filter(([key]) => key.startsWith(`${section.title}:`)).map(([key, value]) => [key.slice(section.title.length + 1), value]))} set={(key, value) => set(`${section.title}:${key}`, value)} /> : null}
            </div>
          ) : null}
        </section>
      ))}
      <div className="filter-actions"><Button onClick={() => void save()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</Button></div>
    </div>
  )
}

type FlagLine = { flag: string; allowed: string; added: string; modified: string }

/** Attendance Flags Exemption: how many exemption requests each flag allows, edited inline and saved together. */
function FlagsExemption() {
  const app = useApp()
  const [lines, setLines] = useState<FlagLine[] | null>(null)
  useEffect(() => {
    api<Record<string, string>>('/settings/attendance-flags-exemption')
      .then((saved) => { try { setLines(JSON.parse(saved.lines ?? '[]') as FlagLine[]) } catch { setLines([]) } })
      .catch(() => setLines([]))
  }, [])
  if (!lines) return <p className="muted"><Loading /></p>
  const stamp = () => new Date().toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
  const setLine = (index: number, patch: Partial<FlagLine>) => setLines(lines.map((line, at) => (at === index ? { ...line, ...patch, modified: stamp() } : line)))
  const save = async () => {
    const bad = lines.findIndex((line) => !line.flag || !/^\d+$/.test(line.allowed))
    if (bad >= 0) { app.notify(`Line ${bad + 1}: choose a flag and enter a whole number.`, 'bad'); return }
    if (new Set(lines.map((line) => line.flag)).size !== lines.length) { app.notify('Each attendance flag can appear once.', 'bad'); return }
    try {
      await api('/settings/attendance-flags-exemption', { method: 'PUT', body: { values: { lines: JSON.stringify(lines) } } })
      app.notify('Attendance flags exemption saved.')
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not save.', 'bad')
    }
  }
  return (
    <div className="const-main">
      <div className="log-section"><span>Attendance Flags Exemption</span></div>
      <div className="table-tools"><span /><div className="toolbar-btns"><Button variant="ghost" onClick={() => setLines([...lines, { flag: '', allowed: '', added: stamp(), modified: '' }])}>(+) Add New Line</Button><Button onClick={() => void save()}>Save</Button></div></div>
      <div className="table-wrap">
        <table className="wide">
          <thead><tr><th>S#</th><th>Attendance Flag</th><th>No. Of Requests Allowed</th><th>Added On</th><th>Modified On</th><th /></tr></thead>
          <tbody>
            {lines.map((line, index) => (
              <tr key={index}>
                <td>{index + 1}</td>
                <td><select className="input" aria-label={`Flag ${index + 1}`} value={line.flag} onChange={(event) => setLine(index, { flag: event.target.value })}><option value="">Select One</option>{ATTENDANCE_FLAGS.map((flag) => <option key={flag}>{flag}</option>)}</select></td>
                <td><input className="input" aria-label={`Requests allowed ${index + 1}`} inputMode="numeric" value={line.allowed} onChange={(event) => setLine(index, { allowed: event.target.value })} /></td>
                <td>{line.added || '--'}</td>
                <td>{line.modified || '--'}</td>
                <td><button type="button" className="link-btn" onClick={() => setLines(lines.filter((_line, at) => at !== index))}>Delete</button></td>
              </tr>
            ))}
            {lines.length ? null : <tr><td colSpan={6} className="empty">No Record Found</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/** Compensatory Leave: rules for earning a leave of the chosen type from overtime. */
function CompensatoryLeave() {
  const app = useApp()
  const [types, setTypes] = useState<string[]>([])
  const [type, setType] = useState('')
  const [values, setValues] = useState<Record<string, string>>({})
  useEffect(() => { recordNames('catalog-leave-type').then(setTypes).catch(() => setTypes([])) }, [])
  useEffect(() => { if (type) api<Record<string, string>>('/settings/compensatory-leave').then(setValues).catch(() => setValues({})) }, [type])
  const key = (name: string) => `${type}:${name}`
  const fields: [string, string][] = [['fullDayHours', 'Overtime Hours For Full Day Compensation'], ['halfDayHours', 'Overtime Hours For Half Day Compensation'], ['expiryDays', 'Compensation Expires After Day(s)']]
  return (
    <div className="const-main">
      <div className="log-section">
        <span>Compensatory Leave</span>
        <select className="input mini" aria-label="Leave Type" value={type} onChange={(event) => setType(event.target.value)}>
          <option value="">Select One</option>
          {types.map((item) => <option key={item}>{item}</option>)}
        </select>
      </div>
      {!type ? <p className="empty">Please Select Leave Type</p> : (
        <form className="filters" onSubmit={(event) => {
          event.preventDefault()
          api('/settings/compensatory-leave', { method: 'PUT', body: { values } }).then(() => app.notify('Compensatory leave saved.')).catch((error) => app.notify(error instanceof ApiError ? error.message : 'Could not save.', 'bad'))
        }}>
          {fields.map(([name, label]) => (
            <label key={name} className="field"><span>{label}</span><input className="input" type="number" min="0" step="0.5" value={values[key(name)] ?? ''} onChange={(event) => setValues({ ...values, [key(name)]: event.target.value })} /></label>
          ))}
          <div className="filter-actions"><Button type="submit">Save</Button></div>
        </form>
      )}
    </div>
  )
}

/** "Attendance Settings" / "Leave Settings": one sidebar item whose screens are inner tabs. */
export function ModuleSettings({ title, tabs, render }: { title: string; tabs: SettingsTab[]; render?: Record<string, () => ReactNode> }) {
  const [params, setParams] = useSearchParams()
  const tab = tabs.find((item) => item.id === params.get('tab')) ?? tabs[0]
  return (
    <Panel title={title}>
      <div className="const-layout">
        <nav className="const-nav" aria-label={title}>
          {tabs.map((item) => <button key={item.id} type="button" className={item.id === tab.id ? 'active' : ''} onClick={() => setParams({ tab: item.id })}>{item.label}</button>)}
        </nav>
        {render?.[tab.id] ? render[tab.id]() : null}
        {!render?.[tab.id] && tab.kind === 'catalog' ? <CatalogTable key={tab.id} def={tab.def} extra={tab.report ? <ButtonLink to={tab.report}>View Report</ButtonLink> : null} /> : null}
        {!render?.[tab.id] && tab.kind === 'general' ? <div className="const-main" key={tab.id}><div className="log-section"><span>{tab.label}</span></div><GeneralSettings screen={tab.screen} sections={tab.sections} /></div> : null}
        {tab.kind === 'flags' ? <FlagsExemption /> : null}
        {!render?.[tab.id] && tab.kind === 'compensatory' ? <CompensatoryLeave /> : null}
      </div>
    </Panel>
  )
}

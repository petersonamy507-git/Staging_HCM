import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ALLOWANCE_TITLES, DEDUCTION_TITLES } from '../../data/requests'
import { PAYROLL_SETUPS_SCREEN } from '../../data/payrollCatalogs'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

type FieldType = 'select' | 'text' | 'number' | 'textarea' | 'readonly' | 'toggle' | 'date'
type SField = { key: string; label: string; type?: FieldType; options?: string[]; initial?: string; suffix?: string }
type Grid = { key: string; label: string; columns: SField[]; seed?: Record<string, string>[] }
type Section = { title: string; fields?: SField[]; grid?: Grid; signatures?: string }
type Tab = { id: string; label: string; sections: Section[]; subtabs?: { label: string; grid: Grid }[] }

const YES_NO = ['Yes', 'No']
const yn = (key: string, label: string, initial = 'No'): SField => ({ key, label, type: 'select', options: YES_NO, initial })
const range = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, at) => String(from + at))
const PER_DAY = [
  'Method 1 - Annual Gross Salary / 365', 'Method 2 - Annual Gross Salary / 260', 'Method 3 - Annual Gross Salary / 312 (52 weeks x 6 Days in a Week)',
  'Method 4 - Basic Salary / Number of Days in Salary Month', 'Method 7 - Monthly Gross Salary / Number of Days in Salary Month', 'Method 8 - Monthly Gross Salary / Fixed Days',
]
const CURRENCIES = ['United Arab Emirates dirham [ AED ]', 'Pakistani rupee [ Rs ]', 'Euro (EUR) [ € ]', 'US DOLLAR [ $ ]', 'Indian rupee [ INR ]', 'Saudi Riyal [SAR]']
const otGrid = (key: string): Grid => ({
  key, label: 'Overtime Slabs', seed: [{ from: '1', to: '99999', amount: "Employee's Overtime Rate", fromBeginning: 'OFF' }],
  columns: [{ key: 'from', label: 'Minutes (From)', type: 'number' }, { key: 'to', label: 'Minutes (To)', type: 'number' },
    { key: 'amount', label: 'Overtime Amount', type: 'select', options: ["Employee's Overtime Rate"] }, { key: 'fromBeginning', label: 'Calculate From Beginning', type: 'select', options: ['OFF', 'ON'] }],
})

/** Field keys read by the payroll engine: basicPercent, perDayMethod, perDayDays, otHours, calculateOvertime, otTaxable, autoAbsence,
 *  allowances, deductions, taxSlabs, gratuityEnabled, gratuityPercent, gratuityAfterMonths. */
const TABS: Tab[] = [
  { id: 'pay-schedule', label: 'Pay Schedule', sections: [{ title: 'Pay Schedule', fields: [
    { key: 'paySchedule', label: 'Pay Schedule:', type: 'select', options: ['Monthly', 'Weekly', 'Every Two Weeks (Bi-weekly)', 'Twice a Month', 'Bi-Monthly'], initial: 'Monthly' },
    { key: 'monthStartDay', label: 'Month Start Day:', type: 'select', options: range(1, 31), initial: '1' },
    { key: 'monthEndDay', label: 'Month End Day:', type: 'readonly' },
  ] }] },
  { id: 'payroll-option', label: 'Payroll Option', sections: [
    { title: 'Payroll Options', fields: [
      { key: 'deleteDays', label: 'No Of Days To Delete Payroll :', type: 'select', options: range(0, 90), initial: '50' },
      { key: 'undisburseDays', label: 'No Of Days To Un Disbursed Payroll :', type: 'select', options: range(0, 90), initial: '50' },
      { key: 'payrollLockDay', label: 'Payroll Lock Day (HR can Unsave until this day of the next month):', type: 'select', options: range(1, 28), initial: '8' },
      { key: 'perDayMethod', label: "Employee's Per Day Salary Calculation Method", type: 'select', options: PER_DAY, initial: PER_DAY[5] },
      { key: 'perDayDays', label: 'Days', type: 'select', options: range(20, 31), initial: '30' },
      { key: 'proRataMethod', label: 'Pro-Rata Salary Calculation Method:', type: 'select', options: ['Method 1 - Based on Annual Gross Salary', 'Method 2 - Based on Total Monthly Salary'], initial: 'Method 2 - Based on Total Monthly Salary' },
    ] },
    { title: 'Payroll Currencies', fields: [
      { key: 'payrollCurrency', label: 'Payroll Currency', type: 'readonly', initial: 'Pakistani rupee [ Rs ]' },
      { key: 'remitCurrency', label: 'Remit Currency', type: 'select', options: CURRENCIES, initial: 'Pakistani rupee [ Rs ]' },
    ] },
    { title: 'Payslip Options', fields: [
      { key: 'payslipFormat', label: 'Payslip Format', type: 'select', options: ['Payslip Format - 1 (Standard)', 'Payslip - USA', 'Payslip - Saudi Arabia'], initial: 'Payslip Format - 1 (Standard)' },
      yn('showLeaveBalance', 'Show leave Balance'), yn('signatureArea', 'Add Signature area at bottom', 'Yes'), yn('showDateRange', 'Show Date Range:', 'Yes'),
      yn('showPF', 'Show PF Contribution:'), yn('showVPS', 'Show VPS Contribution:'), yn('loanTypeWise', 'Loan Type Wise:'),
      { key: 'payslipSignatureCount', label: 'PaySlip Signature Count', type: 'select', options: ['', '1', '2', '3'] }, { key: 'signatureOne', label: 'Signature One' },
      yn('autoSignature', 'Show AutoGenerateSignature', 'Yes'), yn('sumBreakup', 'Show Sum of Salary Breakup'), yn('showAllowanceCalc', 'Show Allowance Calculation', 'Yes'),
      yn('showOvertimeCalc', 'Show Overtime Calculation', 'Yes'), yn('showProfitFund', 'Show Profit Fund'), yn('showFiscalTax', 'Show Fiscal Year Tax'), yn('groupWiseName', 'Show Group Wise Name On Payslip'),
      { key: 'payslipFooter', label: 'Payslip Footer:', type: 'textarea', initial: 'Footer' },
    ] },
    { title: 'Payroll Summary Options', signatures: 'summary' },
  ] },
  { id: 'payslip-items', label: 'Payslip Items', sections: [
    { title: 'Payslip Items', fields: [
      { key: 'basicType', label: 'Basic Salary Type:', type: 'select', options: ['Percentage Based'], initial: 'Percentage Based' },
      { key: 'basicPercent', label: 'Basic Salary Percentage:', type: 'number', initial: '100', suffix: '%' },
    ] },
    { title: 'Allowances', grid: { key: 'allowances', label: 'Allowances', columns: [
      { key: 'title', label: 'Allowance Title', type: 'select', options: ALLOWANCE_TITLES }, { key: 'taxable', label: 'Taxable Allowance', type: 'select', options: YES_NO },
      { key: 'type', label: 'Allowance Type', type: 'select', options: ['Percentage of Annual Gross Salary', 'Fixed Amount', 'Percentage of Basic Salary'] }, { key: 'amount', label: 'Amount / Percentage', type: 'number' },
    ] } },
    { title: 'Recurring Deductions', grid: { key: 'deductions', label: 'Recurring Deductions', columns: [
      { key: 'title', label: 'Deduction Title', type: 'select', options: DEDUCTION_TITLES },
      { key: 'type', label: 'Deduction Type', type: 'select', options: ['Percentage of Annual Gross Salary', 'Fixed Amount', 'Percentage Of Monthly Gross Salary'] },
      { key: 'amount', label: 'Employee Amount / Percentage', type: 'number' }, { key: 'employer', label: "Employer's Share (%)", type: 'number' },
    ] } },
  ] },
  { id: 'tax-rules', label: 'Tax Rules', sections: [{ title: 'Tax Rules', grid: { key: 'taxSlabs', label: 'Annual Tax Slabs', columns: [
    { key: 'from', label: 'Salary From', type: 'number' }, { key: 'to', label: 'Salary To', type: 'number' }, { key: 'tax', label: 'Tax (%)', type: 'number' },
    { key: 'exempted', label: 'Exempted Tax Amount', type: 'number' }, { key: 'additional', label: 'Additional Tax Amount', type: 'number' },
  ] } }] },
  { id: 'salary-setting', label: 'Salary Setting', sections: [
    { title: 'Advance Salary', fields: [
      yn('advancePresentOnly', 'Advance Salary Only For Present Days ?'),
      { key: 'advanceRestatement', label: 'Advance Salary Restatement After Specific Months', type: 'select', options: range(0, 12), initial: '0' },
      { key: 'advancePercent', label: 'Avail Advance Salary Upto Percentage:', type: 'number', initial: '80', suffix: '%' },
      { key: 'advanceLimit', label: 'Advance Salary Request Limit In Fiscal Year', type: 'select', options: range(0, 12), initial: '0' },
      { key: 'advanceAfterDays', label: 'Advance Salary Request After Specific Days From Payroll Start Date', type: 'select', options: range(0, 31), initial: '0' },
      { key: 'advanceAfterMonths', label: 'Advance Salary Request After Specific Month From Joining Date', type: 'select', options: range(0, 24), initial: '0' },
      { key: 'advanceWindow', label: 'No of days to request Advance Salary From Payroll start Date', type: 'select', options: range(0, 31), initial: '0' },
    ] },
    { title: 'Salary Changes', fields: [yn('changeFromDate', 'Is Apply Increment/Decrement From Salary Change Date'), yn('changePrevious', 'Is Apply Salary Changes For Previous Month', 'Yes')] },
  ] },
  { id: 'overtime', label: 'Overtime', sections: [{ title: 'Overtime', fields: [
    yn('calculateOvertime', 'Calculate OverTime ?', 'Yes'),
    { key: 'otPerDayMethod', label: 'Per Day Salary Calculation Method', type: 'select', options: [PER_DAY[3], PER_DAY[4], PER_DAY[5]], initial: PER_DAY[4] },
    { key: 'otHours', label: 'Hour Salary Calculation Method', type: 'select', options: range(1, 12), initial: '8' },
    yn('otFromScheduledOut', 'Calculate Overtime From Scheduled Out Time'), yn('otRound', 'Round Off Overtime'), yn('otBeforeShift', 'Include OT Before Shift'),
    yn('otTaxable', 'Taxable'), yn('otValidateHours', 'Validate OT With Working Hours'), yn('otLimit', 'Limit Overtime'),
  ] }], subtabs: [
    { label: 'Working Day Overtime', grid: otGrid('otWorking') }, { label: 'Holiday Overtime', grid: otGrid('otHoliday') },
    { label: 'Gazetted Holiday Overtime', grid: otGrid('otGazetted') }, { label: 'Special Holiday Overtime', grid: otGrid('otSpecial') },
  ] },
  { id: 'auto-deductions', label: 'Auto Deductions', sections: [
    { title: "Auto Deduction Rule's For Attendance Flags", fields: [
      yn('applyFlagDeductions', 'Apply Auto Deduction(s) For Attendance Flags'), { key: 'deductionRule', label: 'Deduction Rule', type: 'select', options: ['Count Wise', 'Minute Wise'], initial: 'Count Wise' },
      yn('penaltyInTax', 'Include Penalty In Tax Calculation ?', 'Yes'), yn('leaveRuleFirst', 'Check Leave Deduction(s) Rule First', 'Yes'),
    ], grid: { key: 'flagRules', label: 'Attendance Flags', columns: [
      { key: 'flag', label: 'Attendance Flag', type: 'select', options: ['Late', 'Early', 'Short Day', 'Half Day', 'Absent For Short Time', 'Missing Entry'] },
      { key: 'count', label: 'Flag Count', type: 'number' }, { key: 'exempted', label: 'Exempted Count', type: 'number' },
      { key: 'frequency', label: 'Effect Frequency', type: 'select', options: ['Every Occurance', 'Once'] },
      { key: 'amount', label: 'Deduction Amount', type: 'select', options: ["Emp's Per Day Salary (1)", "Emp's Half Day Salary (0.5)", "Emp's Quarter Day Salary (0.25)"] },
    ] } },
    { title: 'Auto Deductions for Absence', fields: [yn('autoAbsence', 'Apply Auto Deduction for Absence'), yn('absentReport', 'Show Employees W.R.T Absent Deduction In Absent Report'), yn('limitOffShifts', 'Limit Off Shifts')] },
    { title: 'Auto Deductions For Short Time', fields: [yn('shortTime', 'Auto Deductions For Short Time')] },
    { title: 'Auto Deductions For Pre Joining Date', fields: [yn('preJoining', 'Apply Auto Deduction For Pre Joining Date', 'Yes'), { key: 'preJoiningAs', label: 'Calculate For Deduction Or Allowance?', type: 'select', options: ['Deduction', 'Allowance'], initial: 'Allowance' }, yn('preJoiningHolidays', 'Calculate For Holidays?', 'Yes'), yn('preJoiningGazetted', 'Calculate For Gazzetted Holidays?', 'Yes')] },
    { title: 'Auto Deductions For Post Leaving Date', fields: [yn('postLeaving', 'Apply Auto Deduction For Post Leaving Date', 'Yes'), { key: 'postLeavingAs', label: 'Calculate For Deduction Or Allowance?', type: 'select', options: ['Deduction', 'Allowance'], initial: 'Deduction' }, yn('postLeavingHolidays', 'Calculate For Holidays?', 'Yes'), yn('postLeavingGazetted', 'Calculate For Gazzetted Holidays?', 'Yes')] },
  ] },
  { id: 'final-settlement', label: 'Final Settlement', sections: [
    { title: 'Final Settlement', fields: [yn('fnfPF', 'Do You Want To Include Pf Deduction Of FnF Month?', 'Yes'), yn('noticePeriod', 'Is it Necessary to Serve Notice Period?')] },
    { title: 'Gratuity', fields: [
      yn('gratuityEnabled', 'Do You Want To Implement Gratuity Policy?'),
      { key: 'gratuityFrom', label: 'Gratuity Applicable From', type: 'select', options: ['Applicable from joining date', 'Applicable from confirmation date'], initial: 'Applicable from joining date' },
      { key: 'gratuityAfterMonths', label: 'Gratuity Start After Specific Month', type: 'select', options: range(0, 60), initial: '0' },
      yn('gratuityFromBeginning', 'Calculate Gratuity From Beginning'), yn('gratuitySlabs', 'Gratuity Slab Wise'),
      { key: 'gratuityBase', label: 'Gratuity Calculation Method', type: 'select', options: ['Basic salary', 'Gross salary'], initial: 'Basic salary' },
      { key: 'gratuityPercent', label: 'Percentage%', type: 'number', initial: '100', suffix: '%' },
      { key: 'gratuitySalaryMethod', label: "Employee's Salary Calculation Method", type: 'select', options: ['Method 1 - (Monthly Salary x 12) / 365', 'Method 3 - Monthly Salary / Fixed Days', 'Method 4 - (Monthly Salary / 30) x 21', 'Method 5 - (Monthly Salary / 30) x 30'], initial: 'Method 3 - Monthly Salary / Fixed Days' },
      { key: 'gratuityDays', label: 'Days', type: 'select', options: range(20, 31), initial: '26' },
      { key: 'gratuityDate', label: 'Gratuity Policy Implementation Date', type: 'date', initial: '2000-01-01' },
      { key: 'gratuityMethod', label: 'Calculate Gratuity Method', type: 'select', options: ['Day Wise', 'Month Wise'], initial: 'Month Wise' },
      yn('gratuityActual', 'Calculate Gratuity Via Actual Spent Time?', 'Yes'), { key: 'gratuityMinDays', label: 'Minimum Days To Be Considered For Month', type: 'select', options: range(1, 31), initial: '1' },
      yn('gratuityTaxable', 'Taxable', 'Yes'), yn('gratuityDeductible', 'Deductible Allowance'),
    ] },
    { title: 'Report Settings', fields: [yn('fnfSumBreakup', 'Show Sum of Salary Breakup'), yn('fnfRemarks', 'Final Settlement Remarks', 'Yes'), yn('fnfAllowanceDeduction', 'Show Allowance Deduction In FnF'), { key: 'fnfFooter', label: 'Final Settlement Footer:', type: 'textarea' }] },
    { title: 'Final Settlement Options', signatures: 'fnf' },
  ] },
  { id: 'vps-policy', label: 'VPS Policy', sections: [{ title: 'Voluntary Pension Scheme', fields: [
    yn('vpsAuto', 'Implement VPS Automatically :'), { key: 'vpsFirstMonthDays', label: 'No of Days to consider VPS in First Month :', type: 'select', options: range(0, 31), initial: '0' },
    yn('vpsArrears', 'Apply Arrears :'), yn('vpsProRata', 'Pro Rata :'), yn('vpsTax', 'Include in Tax :'), { key: 'vpsFund', label: 'Fund :', type: 'select', options: ['Select One', 'Islamic', 'Conventional'], initial: 'Select One' },
    yn('vpsFromChange', 'Calculate From Salary Change Date'), yn('vpsValidate', 'Validate Voluntary Pension Scheme'),
  ] }] },
  { id: 'pf-policy', label: 'PF Policy', sections: [
    { title: 'Provident Fund', fields: [
      yn('pfAuto', 'Implement PF Policy Automatically :', 'Yes'), yn('pfArrears', 'Apply Arrears:', 'Yes'), yn('pfProRata', 'Pro Rata :', 'Yes'), yn('pfWithdrawalLimit', 'Set PF Withdrawal Limit :'),
      yn('pfTax', 'Include in Tax :', 'Yes'), yn('pfFromChange', 'Calculate From Salary Change Date'), { key: 'pfEmployerAfter', label: 'Employer Contribution Start After (specific month)', type: 'number', initial: '0' },
      yn('pfValidate', 'Validate Provident Fund :'),
    ] },
    { title: 'PF Loan Policy', fields: [yn('pfLoan', 'Allow PF Loan')] },
    { title: 'PF Withdrawal Signatures', signatures: 'pf' },
  ] },
  { id: 'cash-bank', label: 'Cash & Bank Settings', sections: [{ title: 'Cash & Bank Settings', fields: [{ key: 'cashDistribution', label: 'Distribute Salary in Cash?', type: 'toggle', initial: 'OFF' }] }] },
]

// Salaried individuals, tax year 2025-26 (Finance Act 2025): annual slabs of taxable income. Check against the current law before use.
const FBR_SLABS = [
  { from: '0', to: '600000', tax: '0', exempted: '0', additional: '0' },
  { from: '600001', to: '1200000', tax: '1', exempted: '600000', additional: '0' },
  { from: '1200001', to: '2200000', tax: '11', exempted: '1200000', additional: '6000' },
  { from: '2200001', to: '3200000', tax: '23', exempted: '2200000', additional: '116000' },
  { from: '3200001', to: '4100000', tax: '30', exempted: '3200000', additional: '346000' },
  { from: '4100001', to: '0', tax: '35', exempted: '4100000', additional: '616000' },
]

type Values = Record<string, string>
type Rec = { id: number; cells: string[]; status: string }

const gridRows = (values: Values, grid: Grid): Record<string, string>[] => {
  try { return JSON.parse(values[grid.key] ?? '') as Record<string, string>[] } catch { return grid.seed ?? [] }
}

function Input({ field, value, onChange }: { field: SField; value: string; onChange: (value: string) => void }) {
  if (field.type === 'select') return <select className="input" value={value} aria-label={field.label} onChange={(event) => onChange(event.target.value)}>{(field.options ?? []).map((option) => <option key={option} value={option}>{option || '--'}</option>)}</select>
  if (field.type === 'textarea') return <textarea className="input" rows={3} value={value} aria-label={field.label} onChange={(event) => onChange(event.target.value)} />
  if (field.type === 'toggle') return <input type="checkbox" aria-label={field.label} checked={value === 'ON'} onChange={(event) => onChange(event.target.checked ? 'ON' : 'OFF')} />
  return (
    <span className="input-suffix">
      <input className="input" aria-label={field.label} readOnly={field.type === 'readonly'} type={field.type === 'number' ? 'number' : field.type === 'date' ? 'date' : 'text'} value={value} onChange={(event) => onChange(event.target.value)} />
      {field.suffix ? <b>{field.suffix}</b> : null}
    </span>
  )
}

function GridEditor({ grid, rows, onChange }: { grid: Grid; rows: Record<string, string>[]; onChange: (rows: Record<string, string>[]) => void }) {
  return (
    <div className="table-wrap">
      <table className="wide">
        <thead><tr><th>S#</th>{grid.columns.map((column) => <th key={column.key}>{column.label}</th>)}<th /></tr></thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              <td>{index + 1}</td>
              {grid.columns.map((column) => (
                <td key={column.key}><Input field={column} value={row[column.key] ?? column.options?.[0] ?? ''} onChange={(value) => onChange(rows.map((item, at) => (at === index ? { ...item, [column.key]: value } : item)))} /></td>
              ))}
              <td><button type="button" className="link-btn" onClick={() => onChange(rows.filter((_item, at) => at !== index))}>Delete</button></td>
            </tr>
          ))}
          {rows.length ? null : <tr><td colSpan={grid.columns.length + 2} className="empty">No Record Found</td></tr>}
        </tbody>
      </table>
      <button type="button" className="link-btn" onClick={() => onChange([...rows, Object.fromEntries(grid.columns.map((column) => [column.key, column.options?.[0] ?? '']))])}>(+) Add New Line</button>
    </div>
  )
}

function Signatures({ prefix, values, set }: { prefix: string; values: Values; set: (key: string, value: string) => void }) {
  const count = Number(values[`${prefix}Signatures`] ?? 0) || 0
  return (
    <div className="filters">
      <div className="field"><span>Number of Signatures:</span>
        <div className="stepper">
          <button type="button" aria-label="Fewer signatures" onClick={() => set(`${prefix}Signatures`, String(Math.max(0, count - 1)))}>−</button><b>{count}</b>
          <button type="button" aria-label="More signatures" onClick={() => set(`${prefix}Signatures`, String(Math.min(6, count + 1)))}>+</button>
        </div>
      </div>
      {count ? <label className="field toggle-field"><span>Include Designation Title</span><input type="checkbox" checked={values[`${prefix}Designation`] === 'ON'} onChange={(event) => set(`${prefix}Designation`, event.target.checked ? 'ON' : 'OFF')} /></label> : null}
      {Array.from({ length: count }, (_, at) => (
        <label key={at} className="field"><span>Signature {at + 1} Title:<b className="req"> *</b></span><input className="input" value={values[`${prefix}Signature${at + 1}`] ?? ''} onChange={(event) => set(`${prefix}Signature${at + 1}`, event.target.value)} /></label>
      ))}
    </div>
  )
}

/** Payroll Setup: one set of payroll policies per company (payroll setup), in 11 tabs. */
export function PayrollSetupPage() {
  const app = useApp()
  const [params, setParams] = useSearchParams()
  const [setups, setSetups] = useState<Rec[]>([])
  const [values, setValues] = useState<Values | null>(null)
  const [subtab, setSubtab] = useState(0)
  const [busy, setBusy] = useState(false)
  const tab = TABS.find((item) => item.id === params.get('panel')) ?? TABS[0]
  const names = setups.filter((row) => row.status !== 'Inactive').map((row) => String(row.cells[0]))
  const setup = names.includes(params.get('setup') ?? '') ? params.get('setup') as string : names[0] ?? ''

  const loadSetups = useCallback(() => api<{ items: Rec[] }>(`/records/${PAYROLL_SETUPS_SCREEN}?size=200`).then((page) => setSetups(page.items)).catch(() => setSetups([])), [])
  useEffect(() => { void loadSetups() }, [loadSetups])
  useEffect(() => {
    if (!setup) { setValues({}); return }
    setValues(null)
    api<Values>(`/settings/${encodeURIComponent(`payroll-setup:${setup}`)}`).then(setValues).catch(() => setValues({}))
  }, [setup])

  const defaults = useMemo(() => Object.fromEntries(TABS.flatMap((item) => item.sections.flatMap((section) => (section.fields ?? []).map((field) => [field.key, field.initial ?? field.options?.[0] ?? ''])))), [])
  const current = (key: string) => values?.[key] ?? defaults[key] ?? ''
  const set = (key: string, value: string) => setValues((state) => ({ ...(state ?? {}), [key]: value }))
  const go = (next: Record<string, string>) => setParams({ panel: tab.id, setup, ...next })

  const save = async () => {
    if (!setup || !values) return
    const missing = TABS.flatMap((item) => item.sections).filter((section) => section.signatures).flatMap((section) => {
      const count = Number(current(`${section.signatures}Signatures`)) || 0
      return Array.from({ length: count }, (_, at) => `${section.signatures}Signature${at + 1}`).filter((key) => !current(key).trim())
    })
    if (missing.length) { app.notify('Every signature needs a title.', 'bad'); return }
    setBusy(true)
    try {
      const start = Number(current('monthStartDay')) || 1
      const all = { ...defaults, ...values, monthEndDay: String(start <= 1 ? 31 : start - 1) }
      await api(`/settings/${encodeURIComponent(`payroll-setup:${setup}`)}`, { method: 'PUT', body: { values: all } })
      setValues(all)
      app.notify(`Payroll setup ${setup} saved.`)
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not save the payroll setup.', 'bad')
    } finally {
      setBusy(false)
    }
  }

  const addSetup = async () => {
    const name = (await app.promptText({ title: 'Add payroll setup', label: 'Payroll Setup name' }))?.trim()
    if (!name) return
    if (names.some((item) => item.toLowerCase() === name.toLowerCase())) { app.notify(`${name} already exists.`, 'bad'); return }
    try {
      await api(`/records/${PAYROLL_SETUPS_SCREEN}`, { method: 'POST', body: { cells: [name], status: 'Active' } })
      await loadSetups()
      go({ setup: name })
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not add the payroll setup.', 'bad')
    }
  }
  const removeSetup = async () => {
    const row = setups.find((item) => item.cells[0] === setup)
    if (!row || !await app.confirm({ title: 'Remove payroll setup', message: `Remove payroll setup ${setup}? Employees whose Salary Setup uses it must be moved to another setup before the next payroll.`, confirmLabel: 'Remove' })) return
    try {
      await api(`/records/${PAYROLL_SETUPS_SCREEN}/${row.id}`, { method: 'PUT', body: { cells: row.cells, status: 'Inactive' } })
      await loadSetups()
      go({ setup: '' })
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not remove the payroll setup.', 'bad')
    }
  }

  const sections = tab.sections
  return (
    <Panel title="Payroll Setup" extra={(
      <div className="company-bar">
        <select className="input" aria-label="Payroll Setup" value={setup} onChange={(event) => go({ setup: event.target.value })}>
          {names.length ? null : <option value="">No payroll setup</option>}
          {names.map((name) => <option key={name}>{name}</option>)}
        </select>
        <button type="button" className="sq" aria-label="Add payroll setup" onClick={() => void addSetup()}><Icon name="plus" /></button>
        <button type="button" className="sq" aria-label="Remove payroll setup" disabled={!setup} onClick={() => void removeSetup()}><Icon name="minus" /></button>
      </div>
    )}>
      <div className="const-layout">
        <nav className="const-nav" aria-label="Payroll Setup">
          {TABS.map((item) => <button key={item.id} type="button" className={item.id === tab.id ? 'active' : ''} onClick={() => { setSubtab(0); setParams({ panel: item.id, setup }) }}>{item.label}</button>)}
        </nav>
        <div className="const-main">
          {!setup ? <p className="empty">Add a payroll setup with the + button.</p> : values === null ? <p className="muted"><Loading /></p> : (
            <>
              {sections.map((section) => (
                <section key={section.title}>
                  <div className="log-section"><span>{section.title}</span>
                    {section.grid?.key === 'taxSlabs' ? <button type="button" className="link-btn" onClick={() => { set('taxSlabs', JSON.stringify(FBR_SLABS)); app.notify('Loaded the 2025-26 salaried slabs. Check them against the current law, then Save.') }}>Update TaxSlabs</button> : null}
                  </div>
                  {section.fields ? (
                    <div className="filters">
                      {section.fields.map((field) => (
                        <label key={field.key} className={field.type === 'toggle' ? 'field toggle-field' : 'field'}><span>{field.label}</span>
                          <Input field={field} value={field.key === 'monthEndDay' ? String((Number(current('monthStartDay')) || 1) <= 1 ? 31 : Number(current('monthStartDay')) - 1) : current(field.key)} onChange={(value) => set(field.key, value)} />
                        </label>
                      ))}
                    </div>
                  ) : null}
                  {section.grid ? <GridEditor grid={section.grid} rows={gridRows(values, section.grid)} onChange={(rows) => set(section.grid!.key, JSON.stringify(rows))} /> : null}
                  {section.signatures ? <Signatures prefix={section.signatures} values={values} set={set} /> : null}
                </section>
              ))}
              {tab.id === 'pay-schedule' ? <LogoBlock value={current('payslipLogo')} onChange={(next) => set('payslipLogo', next)} onError={(message) => app.notify(message, 'bad')} /> : null}
              {tab.subtabs ? (
                <>
                  <div className="log-tabs inner-nav">{tab.subtabs.map((item, at) => <button key={item.label} type="button" className={subtab === at ? 'active' : ''} onClick={() => setSubtab(at)}>{item.label}</button>)}</div>
                  <GridEditor grid={tab.subtabs[subtab].grid} rows={gridRows(values, tab.subtabs[subtab].grid)} onChange={(rows) => set(tab.subtabs![subtab].grid.key, JSON.stringify(rows))} />
                </>
              ) : null}
              <div className="filter-actions"><Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button></div>
            </>
          )}
        </div>
      </div>
    </Panel>
  )
}


const MAX_LOGO_CHARS = 250_000

/** The logo printed at the top of this payroll setup's payslips (kept with the setup as a small data URL). */
function LogoBlock({ value, onChange, onError }: { value: string; onChange: (next: string) => void; onError: (message: string) => void }) {
  const pick = (picture: File | undefined) => {
    if (!picture) return
    if (!picture.type.startsWith('image/')) { onError('Choose a picture (PNG or JPEG).'); return }
    const reader = new FileReader()
    reader.onload = () => {
      const url = String(reader.result)
      if (url.length > MAX_LOGO_CHARS) { onError('The logo must be under about 180 KB.'); return }
      onChange(url)
    }
    reader.readAsDataURL(picture)
  }
  return (
    <section>
      <div className="log-section"><span>Payslip Logo</span></div>
      <div className="company-logo">
        <div className="logo-box">{value ? <img src={value} alt="Payslip logo" /> : <span className="muted">No logo</span>}</div>
        <div className="filter-actions" style={{ paddingLeft: 0 }}>
          <label className="btn ghost" style={{ cursor: 'pointer' }}>{value ? 'Change Logo' : 'Upload Logo'}<input type="file" accept="image/*" hidden onChange={(event) => { pick(event.target.files?.[0]); event.target.value = '' }} /></label>
          {value ? <Button variant="ghost" onClick={() => onChange('')}>Remove</Button> : null}
          <span className="muted">Press Save to keep it.</span>
        </div>
      </div>
    </section>
  )
}

// Payroll Settings tabs and Fund Management (screenshots 0701-0757). Lists that hold an employee's money
// (recurring allowances/deductions, funds, opening PF, CPR, salary distribution) are stored under payroll-*
// screens, which need the payroll permission; the lookups (fiscal year, loan type, forex, tax types, allowance rate)
// are catalog-* screens every signed-in user may read. Cell order is what app/services/payroll.py reads.
import type { ConstantDef, ConstField } from './constants'
import { ALLOWANCE_TITLES, DEDUCTION_TITLES } from './requests'
import { yesNo as yn } from './uploads'

const CONDITIONS = ['None', 'Only For Present Days', '100% Attendance', 'Absent Days Deduction', 'Post Joining And Pre Joining Deduction']
const note = (row: Record<string, string>) => row.Description || 'Uploaded from Excel'

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const YEARS = ['2024', '2025', '2026', '2027', '2028']
const yesNo = (key: string, label: string, defaultValue = 'No'): ConstField => ({ key, label, type: 'select', options: ['No', 'Yes'], defaultValue })
const employee: ConstField = { key: 'employee', label: 'Employee', type: 'select', employees: true, required: true }
const money = (key: string, label: string, required = true): ConstField => ({ key, label, type: 'number', required })
const describe: ConstField = { key: 'description', label: 'Description', type: 'textarea', required: true }
const nowYear = String(new Date().getFullYear())
const nowMonth = MONTHS[new Date().getMonth()]
export const PAYROLL_SETUPS_SCREEN = 'catalog-payroll-setup'

export const payrollCatalogs: ConstantDef[] = [
  {
    id: 'opening-pf', screen: 'payroll-opening-pf', label: 'Opening PF', title: 'Opening PF', add: 'Add Opening PF', deletable: true, actionLabel: 'Action',
    upload: { key: 'opening-pf', map: (r) => ({ year: r.Year, month: r.Month, employeeShare: r.EmployeesShare, employerShare: r.EmployersShare }) },
    fields: [employee, { key: 'year', label: 'Year', type: 'select', options: YEARS, defaultValue: nowYear }, { key: 'month', label: 'Month', type: 'select', options: MONTHS, defaultValue: nowMonth },
      money('employeeShare', "Employee's Share", false), money('employerShare', "Employer's Share", false)],
    columns: [{ label: 'Employee', field: 'employee' }, { label: 'Employee Details', person: true }, { label: 'Year', field: 'year' }, { label: 'Month', field: 'month' }, { label: 'Amount', detail: ['employeeShare', 'employerShare'] }],
    filters: [{ key: 'station', label: 'Station' }, { key: 'department', label: 'Department' }, { key: 'group', label: 'Employee Group' }, { key: 'employee', label: 'Employee' }, { key: 'flag', label: 'Flag', kind: 'flag' }],
  },
  {
    id: 'recurring-allowance', screen: 'payroll-recurring-allowance', label: 'Employee Recurring Allowances', title: 'Recurring Allowances', add: 'Add Recurring Allowances', modalTitle: 'Add Recurring Allowances', deletable: true, actionLabel: 'Action',
    upload: {
      key: 'recurring-allowance',
      map: (r) => ({
        title: r.Title, type: r.AllowanceType, amount: r.Amount, incMonthly: yn(r.IsIncMonthlySalary), condition: r.Condition || 'None', taxable: yn(r.IsTaxable), taxPct: r.TaxPercent,
        startMonth: r.Month || 'None', startYear: r.Year || 'None', description: note(r),
      }),
    },
    fields: [
      employee, { key: 'title', label: 'Title', required: true }, { key: 'type', label: 'Allowance Type', type: 'select', options: ALLOWANCE_TITLES, required: true },
      money('amount', 'Amount'), yesNo('incMonthly', 'Is Include In Monthly Salary'),
      { key: 'condition', label: 'Condition', type: 'select', options: CONDITIONS, defaultValue: 'None' },
      yesNo('taxable', 'Is Taxable'), money('taxPct', 'Tax Percentage', false),
      { key: 'startMonth', label: 'Start Month', type: 'select', options: ['None', ...MONTHS], defaultValue: 'None' },
      { key: 'startYear', label: 'Start Year', type: 'select', options: ['None', ...YEARS], defaultValue: 'None' }, describe,
    ],
    columns: [
      { label: 'Employee Details', field: 'employee' }, { label: 'Allowance Details', detail: ['title', 'type', 'amount'] },
      { label: 'Recurring Checks', detail: ['incMonthly', 'taxable', 'condition'] }, { label: 'Tax Period', detail: ['startMonth', 'startYear'] },
    ],
    filters: [{ key: 'station', label: 'Station' }, { key: 'department', label: 'Department' }, { key: 'group', label: 'Employee Group' }, { key: 'employee', label: 'Employee' },
      { key: 'type', label: 'Allowance Type', options: ALLOWANCE_TITLES }, { key: 'title', label: 'Title', kind: 'text' }, { key: 'flag', label: 'Flag', kind: 'flag' }],
  },
  {
    id: 'recurring-deduction', screen: 'payroll-recurring-deduction', label: 'Employee Recurring Deductions', title: 'Recurring Deductions', add: 'Add Recurring Deductions', deletable: true, actionLabel: 'Action',
    upload: { key: 'recurring-deduction', map: (r) => ({ title: r.Title, type: r.DeductionType, condition: r.Condition || 'None', taxable: yn(r.IsTaxable), amount: r.Amount, description: note(r) }) },
    fields: [
      employee, { key: 'title', label: 'Title', required: true }, { key: 'type', label: 'Deduction Type', type: 'select', options: DEDUCTION_TITLES, required: true },
      { key: 'condition', label: 'Condition', type: 'select', options: CONDITIONS, defaultValue: 'None' }, yesNo('taxable', 'Is Taxable'), money('amount', 'Amount'), describe,
    ],
    columns: [{ label: 'Employee Details', field: 'employee' }, { label: 'Deduction Detail', detail: ['title', 'type', 'condition', 'taxable'] }, { label: 'Amount', field: 'amount' }],
    filters: [{ key: 'station', label: 'Station' }, { key: 'department', label: 'Department' }, { key: 'group', label: 'Employee Group' }, { key: 'employee', label: 'Employee' },
      { key: 'type', label: 'Deduction Type', options: DEDUCTION_TITLES }, { key: 'title', label: 'Title', kind: 'text' }, { key: 'flag', label: 'Flag', kind: 'flag' }],
  },
  {
    id: 'fiscal-year', screen: 'catalog-fiscal-year', label: 'Fiscal Year', title: 'Fiscal Year', add: 'Add Fiscal Year', deletable: true, actionLabel: 'Action',
    fields: [{ key: 'name', label: 'Fiscal Year', required: true, placeholder: '2026-2027' }, { key: 'start', label: 'Start Date', type: 'date', required: true }, { key: 'end', label: 'End Date', type: 'date', required: true }, yesNo('current', 'Is Payroll Current Year')],
    columns: [{ label: 'Fiscal Year', field: 'name' }, { label: 'Start Date', field: 'start' }, { label: 'End Date', field: 'end' }, { label: 'IsPayrollCurrentYear', field: 'current', tick: true }],
  },
  {
    id: 'loan-type', screen: 'catalog-loan-type', label: 'General Loan Type', title: 'General Loan Type', add: 'Add Loan Type', modalTitle: 'Add Loan Type', active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Loan Title', required: true },
      { key: 'category', label: 'Loan Category', type: 'select', options: ['Employee Loan', 'Company Sharing Loan'], defaultValue: 'Employee Loan' },
      { key: 'applicable', label: 'Loan Applicable From', type: 'select', options: ['Applicable from Joining Date', 'Applicable from Confirmation Date'], defaultValue: 'Applicable from Joining Date' },
      yesNo('gratuity', 'Validate From Gratuity'), yesNo('schedule', 'Employee Wise Schedule'),
      { key: 'restatement', label: 'Loan Restatement After Specific Months', type: 'number', defaultValue: '0' }, yesNo('visibility', 'Loan Visibility'),
      yesNo('fee', 'Include Processing Fee ?'), yesNo('noRepaymentDate', "Don't Ask Emp For Repayment Date"),
    ],
    columns: [{ label: 'Loan Title', field: 'name' }, { label: 'Category', field: 'category' }],
  },
  {
    id: 'forex', screen: 'catalog-forex', label: 'Forex Exchange Rate', title: 'Forex Exchange Rate', add: 'Add Forex Rate', deletable: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Forex Currency', type: 'select', required: true, options: ['United Arab Emirates dirham [ AED ]', 'Pakistani rupee [ Rs ]', 'Euro (EUR) [ € ]', 'US DOLLAR [ $ ]', 'Indian rupee [ INR ]', 'Saudi Riyal [SAR]'] },
      { key: 'year', label: 'Year', type: 'select', options: YEARS, defaultValue: nowYear }, { key: 'month', label: 'Month', type: 'select', options: MONTHS, defaultValue: nowMonth },
      { key: 'setup', label: 'Payroll Setup', type: 'select', from: 'payroll-setup', required: true },
      { key: 'schedule', label: 'Payroll Schedule', type: 'select', options: ['Monthly', 'Weekly', 'Every Two Weeks (Bi-weekly)', 'Twice a Month', 'Bi-Monthly'], defaultValue: 'Monthly' },
      money('rate', 'Forex Rate'),
    ],
    columns: [{ label: 'Currency', field: 'name' }, { label: 'Year', field: 'year' }, { label: 'Month', field: 'month' }, { label: 'Rate', field: 'rate' }, { label: 'Payroll Setup', field: 'setup' }],
    createdLabel: true,
  },
  {
    id: 'cpr', screen: 'payroll-cpr', label: 'CPR', title: 'CPR', add: 'Add CPR', deletable: true, actionLabel: 'Action',
    fields: [employee, { key: 'year', label: 'Year', type: 'select', options: YEARS, defaultValue: nowYear }, { key: 'month', label: 'Month', type: 'select', options: MONTHS, defaultValue: nowMonth },
      { key: 'date', label: 'CPR Date', type: 'date' }, { key: 'code', label: 'CPR Code', required: true }, describe],
    columns: [{ label: 'Employee', field: 'employee' }, { label: 'CPR Code', field: 'code' }, { label: 'CPR Date', field: 'date' }, { label: 'Year', field: 'year' }, { label: 'Month', field: 'month' }],
    noStamps: false,
  },
  {
    id: 'tax-adjustment-type', screen: 'catalog-tax-adjustment-type', label: 'Tax Adjustment Type', title: 'Tax Adjustment Type', add: 'Add Tax Adjustment Type', active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Title', required: true },
      { key: 'method', label: 'Adjustment Method', type: 'select', options: ['Tax Credits', 'Deductible Allowances', 'Increase Annual Salary'], defaultValue: 'Tax Credits' },
      { key: 'calculation', label: 'Tax Calculation Method', type: 'select', options: ['Annual Tax/Annual income'], defaultValue: 'Annual Tax/Annual income' },
      { key: 'percent', label: "Person's Taxable Amount (%)", type: 'number' }, { key: 'cap', label: 'Capped Amount', type: 'number' },
    ],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Detail', detail: ['method', 'percent', 'cap'] }],
  },
  {
    id: 'withholding-tax-type', screen: 'catalog-withholding-tax-type', label: 'Withholding Tax Type', title: 'Withholding Tax Type', add: 'Add New Type', active: true, actionLabel: 'Action',
    fields: [{ key: 'name', label: 'Type Name', required: true }],
    columns: [{ label: 'Type Name', field: 'name' }],
  },
  {
    id: 'salary-distribution', screen: 'payroll-salary-distribution', label: 'Salary Distribution', title: 'Salary Distribution', add: 'Add for Salary Distribution', deletable: true, actionLabel: 'Action',
    fields: [employee, { key: 'lines', label: 'Distribution (Station: Percentage)', type: 'lines', stationPercent: true, placeholder: 'NTP INV: 60', required: true }],
    columns: [{ label: 'Employee', field: 'employee' }, { label: 'Distribution Details', field: 'lines' }],
  },
  {
    id: 'allowance-rate', screen: 'catalog-allowance-rate', label: 'Allowance Rate', title: 'Allowance Rate', add: 'Add Allowance Rate', active: true, actionLabel: 'Action',
    fields: [{ key: 'name', label: 'Title', type: 'select', options: ALLOWANCE_TITLES, required: true }, money('rate', 'Rate'),
      { key: 'month', label: 'Month', type: 'select', options: MONTHS, required: true }, { key: 'year', label: 'Year', type: 'select', options: YEARS, required: true }],
    columns: [{ label: 'Title', field: 'name' }, { label: 'Rate', field: 'rate' }, { label: 'Month', field: 'month' }, { label: 'Year', field: 'year' }],
  },
  {
    id: 'payroll-setup', screen: PAYROLL_SETUPS_SCREEN, label: 'Payroll Setup', title: 'Payroll Setup', add: 'Add Payroll Setup', active: true,
    fields: [{ key: 'name', label: 'Payroll Setup', required: true }],
    columns: [{ label: 'Payroll Setup', field: 'name' }],
  },
]

/** Fund Management: provident fund / VPS shares per employee (its own sidebar item). */
export const fundManagement: ConstantDef = {
  id: 'fund', screen: 'payroll-fund', label: 'Fund Management', title: 'Fund Management', add: 'Add Provident Fund', deletable: true, active: true, actionLabel: 'Action',
  upload: {
    key: 'provident-fund',
    map: (r) => ({ fund: 'Provident Fund', method: r.ProvidentFundType || 'Fixed Amount', employeeShare: r.EmployeesShare, orgShare: r.OrganizationShare, arrears: yn(r.ApplyArrears), includeTax: yn(r.IncludeInTax), description: note(r) }),
  },
  fields: [
    employee,
    { key: 'fund', label: 'Fund Type', type: 'select', options: ['Provident Fund', 'Voluntary Pension Scheme (Islamic)', 'Voluntary Pension Scheme (Conventional)'], defaultValue: 'Provident Fund' },
    { key: 'method', label: 'Provident Fund Type', type: 'select', options: ['Percentage Of Basic Salary', 'Percentage Of Gross Salary', 'Fixed Amount'], defaultValue: 'Fixed Amount' },
    money('employeeShare', 'Employee Share (Amount / %)'), money('orgShare', 'Organization Share (Amount / %)'),
    yesNo('arrears', 'Apply Arrears'), yesNo('includeTax', 'Include in Tax'), describe,
    yesNo('fromChange', 'Calculate From Salary Change Date'), { key: 'startAfter', label: 'Employer Contribution Start After (specific month)', type: 'number', placeholder: 'Months' },
    { key: 'exitType', label: 'Exit Type (To Exclude Employer Share)', type: 'select', options: ['Resignation', 'Termination', 'Employee Did Not Join'] },
  ],
  columns: [{ label: 'Employee', field: 'employee' }, { label: 'Employee Details', person: true }, { label: 'Fund Detail', detail: ['fund', 'method'] }, { label: 'Employee Share', field: 'employeeShare' }, { label: 'Organization Share', field: 'orgShare' }],
  filters: [{ key: 'country', label: 'Country' }, { key: 'province', label: 'Province' }, { key: 'city', label: 'City' }, { key: 'area', label: 'Area' }, { key: 'vendor', label: 'Vendor' }, { key: 'station', label: 'Station' },
    { key: 'department', label: 'Department' }, { key: 'sub', label: 'Sub Department' }, { key: 'group', label: 'Employee Group' }, { key: 'employee', label: 'Employee' },
    { key: 'method', label: 'Deduction Method', options: ['Percentage Of Basic Salary', 'Percentage Of Gross Salary', 'Fixed Amount'] }, { key: 'status', label: 'Status', kind: 'status' }, { key: 'flag', label: 'Flag', kind: 'flag' },
    { key: 'fund', label: 'Fund Type', options: ['Provident Fund', 'Voluntary Pension Scheme (Islamic)', 'Voluntary Pension Scheme (Conventional)'] }],
  addVariants: [{ label: 'Add VPS', title: 'Add VPS', defaults: { fund: 'Voluntary Pension Scheme (Islamic)', method: 'Percentage Of Gross Salary' } }],
}

export const payrollCatalogById = (id: string) => [...payrollCatalogs, fundManagement].find((item) => item.id === id)

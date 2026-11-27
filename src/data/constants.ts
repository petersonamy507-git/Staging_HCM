// Definitions for Organization > Constant, transcribed from the "Manage ..." screens in
// "FlowHCM All Module Screenshot.docx" (images 104-247). Each constant is one catalog stored
// through /api/v1/records/constant-<id>; cells follow the order of `fields`.

export type ConstField = {
  key: string
  label: string
  type?: 'text' | 'number' | 'select' | 'date' | 'time' | 'textarea' | 'lines' | 'multi' | 'chain' | 'rows' | 'richtext' | 'switch'
  required?: boolean
  placeholder?: string
  options?: string[]
  /** Option values come from another constant's first field. */
  from?: string
  /** Narrow `from` options to rows whose `matchField` equals this form's `parentField` value. */
  parentField?: string
  matchField?: string
  /** Option values come from the employee directory. */
  employees?: boolean
  /** Option values come from the department list. */
  departments?: boolean
  suffix?: string
  /** `select` Yes/No fields: choosing Yes sets this other field to No (Permanent or Contractual, never both). */
  exclusive?: string
  /** Takes the whole row of the form. */
  full?: boolean
  /** `lines` fields: each line is a station (dropdown) and a percentage (number), stored as "STATION: 60". */
  stationPercent?: boolean
  /** Typed as a password and shown as dots in the list. */
  secret?: boolean
  /** Saved with its default value but not asked for in the form. */
  hidden?: boolean
  /** The list shows the default value when the row has none (rows from before the field existed). */
  showDefault?: boolean
  /** `rows` fields: the columns of the little table (each line is stored as JSON). */
  rowColumns?: { key: string; label: string; type?: 'text' | 'number' | 'select'; employees?: boolean; options?: string[]; defaultValue?: string }[]
  /** `select` fields: the choices are the values employees have for this scope (station, department, group ...), after --ALL--. */
  scope?: string
  defaultValue?: string
  /** `chain` fields: the approval-chains key the chain is saved under, e.g. "leave-request:Annual Leave". */
  chainKey?: (values: Record<string, string | string[]>) => string
  /** `chain` fields: the most approval levels the editor offers (default 5). */
  maxLevels?: number
  /** Shown only when another field has one of these values. */
  showWhen?: { field: string; values: string[] }
}

export type ConstColumn = {
  label: string
  /** Field shown in this column. */
  field?: string
  /** Render a tick when the field equals "Yes". */
  tick?: boolean
  /** With `tick`: a red cross when it does not. */
  cross?: boolean
  /** The Active tick of the row, placed here instead of after Modified On. */
  active?: boolean
  /** Labels for the lines of a `detail` column (field key -> label shown). */
  detailLabels?: Record<string, string>
  /** Compose several fields as "Label : value" lines. */
  detail?: string[]
  /** Show the employee's country, station, department ... (the row's employee field) as lines. */
  person?: boolean
  /** How many lines the `rows` field has. */
  count?: string
  /** An icon that opens every field of the row. */
  details?: boolean
  /** Names of the lines of this `rows` field marked as lead (a Task's team leader). */
  leaderOf?: string
}

/** One box of the filter card. Scope keys (country ... vendor, employee, code, inactive) look at the row's employee; the rest at a field of the row. */
export type ConstFilter = {
  key: string
  label: string
  /** Field of the row this filter reads (default: the key). */
  field?: string
  kind?: 'select' | 'text' | 'year' | 'month' | 'flag' | 'status' | 'from' | 'to'
  /** Fixed choices; otherwise the values the rows have. */
  options?: string[]
  /** Chosen when the screen opens (and after Clear Filters it is --ALL-- again). */
  defaultValue?: string
}

export type ConstantDef = {
  id: string
  /** Sidebar label. */
  label: string
  /** Heading above the table and in the modals. */
  title: string
  add: string
  fields: ConstField[]
  columns: ConstColumn[]
  /** Rows can be made InActive and an Active column is shown. */
  active?: boolean
  /** true: the sample workbook's columns are the field names. An object: rows name an employee (EmployeeCode) and `map` fills the fields. */
  upload?: boolean | { key: string; map: (row: Record<string, string>) => Record<string, string> }
  /** "Created On" instead of "Added On". */
  createdLabel?: boolean
  /** Modal heading when different from `title`. */
  modalTitle?: string
  /** Records screen; constants default to `constant-<id>`. */
  screen?: string
  /** Rows can be deleted (soft delete) from the row menu. */
  deletable?: boolean
  /** "Action" instead of "Actions" as the last heading. */
  actionLabel?: string
  /** Hide the Added On / Modified On columns. */
  noStamps?: boolean
  /** Filter card above the table (the search box only when absent). */
  filters?: ConstFilter[]
  /** Field holding the row's employee ("Name (CODE)"), default `employee`. */
  employeeField?: string
  /** Field holding the row's date, for the Year and Month filters. */
  dateField?: string
  /** Extra add buttons that open the same form with some fields preset (Fund Management: Add VPS). */
  addVariants?: { label: string; title?: string; defaults: Record<string, string> }[]
  /** The row menu gets a "Sync Now" that posts the row's id here (a biometric device). */
  syncPath?: string
  /** A Connection column and "Check Connection": posts the row ids here and gets whether each device answers (a biometric device). A device that was just added is also read. */
  statusPath?: string
  /** The row menu also gets "Set Time" that posts the row's id here (sets the device clock). */
  timePath?: string
  /** The row menu offers Edit only. */
  noDelete?: boolean
  /** Add and Edit open as a page of their own (with Back) instead of a dialog. */
  page?: boolean
  /** Adding picks employees through scope boxes (country ... employee) and creates one row for each employee matched. */
  bulk?: string[]
}

const YES_NO = ['No', 'Yes']

const name = (label: string, extra: Partial<ConstField> = {}): ConstField => ({ key: 'name', label, required: true, ...extra })

const NOT_COUNTRIES = new Set(['AC', 'CP', 'DG', 'EA', 'EU', 'EZ', 'IC', 'QO', 'TA', 'UN', 'XA', 'XB', 'ZZ'])
/** Every country the browser knows (the Country dropdown of the original lists them all, Afghanistan to Zimbabwe). */
const COUNTRIES = (() => {
  const names = new Intl.DisplayNames(['en'], { type: 'region' })
  const found: string[] = []
  for (let a = 65; a <= 90; a += 1) {
    for (let b = 65; b <= 90; b += 1) {
      const code = String.fromCharCode(a, b)
      if (NOT_COUNTRIES.has(code)) continue
      try { const name = names.of(code); if (name && name !== code) found.push(name) } catch { /* not a region code */ }
    }
  }
  return [...new Set(found)].sort((x, y) => x.localeCompare(y))
})()

export const constants: ConstantDef[] = [
  { id: 'employee-group', label: 'Manage Employee Group', title: 'Employee Group', add: 'Add New Employee Group', fields: [name('Employee Group', { placeholder: 'Employee Group' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'entity', label: 'Manage Entity', title: 'Entity', add: 'Add Entity', active: true, fields: [name('Entity', { placeholder: 'Entity' })], columns: [{ label: 'Name', field: 'name' }] },
  {
    id: 'visa-company', label: 'Manage Visa Company', title: 'Visa Company', add: 'Add New Visa Company', active: true,
    fields: [name('Visa Company', { placeholder: 'Visa Company' }), { key: 'entity', label: 'Entity', type: 'select', required: true, from: 'entity' }],
    columns: [{ label: 'Visa Company', field: 'name' }, { label: 'Entity', field: 'entity' }],
  },
  {
    id: 'wps-company', label: 'Manage WPS Company', title: 'WPS Company', add: 'Add New WPS Company', active: true,
    fields: [name('WPS Company', { placeholder: 'WPS Company' }), { key: 'entity', label: 'Entity', type: 'select', required: true, from: 'entity' }],
    columns: [{ label: 'WPS Company', field: 'name' }, { label: 'Entity', field: 'entity' }],
  },
  {
    id: 'license-branch', label: 'Manage License Branch', title: 'License Branch', add: 'Add License Branch', active: true,
    fields: [
      name('License Branch', { placeholder: 'License Branch' }),
      { key: 'wps', label: 'WPS Company', type: 'select', required: true, from: 'wps-company' },
      { key: 'mol', label: 'MOL#', required: true, placeholder: 'MOL#' },
      { key: 'issuance', label: 'Issuance Date', type: 'date', required: true },
      { key: 'validFrom', label: 'Valid From', type: 'date', required: true },
      { key: 'validTo', label: 'Valid To', type: 'date', required: true },
      { key: 'country', label: 'Country', type: 'select', required: true, options: COUNTRIES },
    ],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Details', detail: ['wps', 'mol', 'issuance', 'validFrom', 'validTo', 'country'] }],
  },
  { id: 'visa-designation', label: 'Manage Visa Designation', title: 'Visa Designation', add: 'Add New Visa Designation', active: true, fields: [name('Visa Designation', { placeholder: 'Visa Designation' })], columns: [{ label: 'Name', field: 'name' }] },
  {
    id: 'designation', label: 'Manage Designation', title: 'Designation', add: 'Add New Designation', upload: true, modalTitle: 'Designations',
    fields: [name('Designation Name', { placeholder: 'Designation' }), { key: 'code', label: 'Designation Code', required: true, placeholder: 'Designation' }],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Code', field: 'code' }],
  },
  {
    id: 'employee-status', label: 'Manage Employee Status', title: 'Employee Status', add: 'Add New Status',
    fields: [
      name('Employee Status', { placeholder: 'Employee Status Name' }),
      { key: 'permanent', label: 'Permanent', type: 'select', options: YES_NO, defaultValue: 'No', exclusive: 'contractual' },
      { key: 'contractual', label: 'Contractual', type: 'select', options: YES_NO, defaultValue: 'No', exclusive: 'permanent' },
    ],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Permanent', field: 'permanent', tick: true }, { label: 'Contractual', field: 'contractual', tick: true }],
  },
  {
    id: 'allowance-title', label: 'Manage Allowance Title', title: 'Allowance Title', add: 'Add New Allowance Title',
    fields: [
      name('Allowance Title', { placeholder: 'Allowance Title Name' }),
      { key: 'taxable', label: 'Taxable', type: 'select', options: ['Yes', 'No', 'Both'], defaultValue: 'Both' },
      { key: 'type', label: 'Type', type: 'select', options: ['Days Count', 'Amount Wise', 'Unit Wise'], defaultValue: 'Amount Wise' },
    ],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Type', field: 'type' }],
  },
  {
    id: 'deduction-title', label: 'Manage Deduction Title', title: 'Deduction Title', add: 'Add New Deduction Title', createdLabel: true, noDelete: true,
    fields: [
      { key: 'deductionType', label: 'Deduction Type', type: 'select', options: ['Other'], defaultValue: 'Other' },
      name('Deduction Title', { placeholder: 'Deduction Title Name' }),
      { key: 'isAmount', label: 'Is Amount', type: 'select', options: ['Yes', 'No'], defaultValue: 'Yes' },
    ],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Is Amount', field: 'isAmount', tick: true }],
  },
  {
    id: 'employee-station', label: 'Manage Employee Station', title: 'Employee Station', add: 'Add New Employee Station',
    fields: [
      name('Employee Station', { placeholder: 'Employee Station Name' }),
      { key: 'code', label: 'Employee Station Code', required: true, placeholder: 'Employee Station Code' },
      { key: 'area', label: 'Area', type: 'select', required: true, from: 'area' },
      { key: 'head', label: 'Station Head', type: 'select', employees: true },
      { key: 'hr', label: 'Hr Manager', type: 'select', employees: true },
      { key: 'accounts', label: 'Accounts Manager', type: 'select', employees: true },
      { key: 'timezone', label: 'Time Zone', type: 'select', options: ['Asia/Karachi', 'Asia/Dubai', 'Asia/Riyadh', 'Asia/Kolkata', 'Asia/Dhaka', 'Europe/London', 'America/New_York'], defaultValue: 'Asia/Karachi', hidden: true, showDefault: true },
    ],
    columns: [
      { label: 'Name', field: 'name' }, { label: 'Code', field: 'code' }, { label: 'Area', field: 'area' }, { label: 'Time Zone', field: 'timezone' },
      { label: 'Station Detail', detail: ['head', 'hr', 'accounts'] },
    ],
  },
  {
    id: 'employee-bank', label: 'Manage Employee Bank', title: 'Employee Bank', add: 'Add New Employee Bank',
    fields: [name('Employee Bank', { placeholder: 'Employee Bank Name' }), { key: 'code', label: 'Bank Code', placeholder: 'Employee Bank Code' }],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Code', field: 'code' }],
  },
  {
    id: 'processing-entity', label: 'Manage Processing Entity', title: 'Processing Entity', add: 'Add New Processing Entity',
    fields: [name('Processing Entity', { placeholder: 'Processing Entity' })],
    columns: [{ label: 'Processing Entity', field: 'name' }],
  },
  {
    id: 'job-title', label: 'Manage Job Title', title: 'Job Title', add: 'Add New Job Title',
    fields: [
      name('Job Title', { placeholder: 'Job Title' }),
      { key: 'hiringDays', label: 'Expected Hiring Days', type: 'number', placeholder: 'Expected Hiring Days' },
      { key: 'description', label: 'Job Description', type: 'richtext' },
    ],
    columns: [{ label: 'Name', field: 'name' }],
  },
  { id: 'job-field', label: 'Manage Job Field', title: 'Job Field', add: 'Add New Job Field', fields: [name('Job Field', { placeholder: 'Job Field' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'institute', label: 'Manage Institute/University', title: 'Institute/University', add: 'Add New Institute', fields: [name('Institute/University', { placeholder: 'Institute/University' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'field-of-study', label: 'Manage Field Of Study', title: 'Field Of Study', add: 'Add New Field Of Study', fields: [name('Field Of Study', { placeholder: 'Field Of Study' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'employee-prefix', label: 'Manage Employee Prefix', title: 'Employee Prefix', add: 'Add New Prefix', fields: [name('Employee Prefix', { placeholder: 'Prefix' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'employer-bank', label: 'Manage Employer Bank', title: 'Employer Bank', add: 'Add New Employer Bank', actionLabel: 'Action', fields: [name('Employer Bank', { placeholder: 'Employer Bank Name' })], columns: [{ label: 'Name', field: 'name' }] },
  {
    id: 'bank-branch', label: 'Manage Bank Branch', title: 'Bank Branch', add: 'Add New Bank Branch', actionLabel: 'Action',
    fields: [
      { key: 'bank', label: 'Employer Bank', type: 'select', required: true, from: 'employer-bank' },
      { key: 'city', label: 'City', type: 'select', required: true, from: 'city' },
      name('Branch Name', { placeholder: 'Branch Name' }),
      { key: 'branchNo', label: 'Branch No', required: true, placeholder: 'Branch No' },
      { key: 'accountNo', label: 'Account No', required: true, placeholder: 'Account No' },
      { key: 'accountTitle', label: 'Account Title', required: true, placeholder: 'Account Title' },
    ],
    columns: [{ label: 'Employer Bank Name', field: 'bank' }, { label: 'City', field: 'city' }, { label: 'Bank Account Detail', detail: ['name', 'branchNo', 'accountNo', 'accountTitle'] }],
  },
  {
    id: 'sub-department', label: 'Manage Sub Department', title: 'Sub Department', add: 'Add SubDepartment', active: true,
    fields: [
      name('Sub Department Name', { placeholder: 'Sub Department Name' }),
      { key: 'department', label: 'Department', type: 'select', required: true, departments: true },
      { key: 'head', label: 'Sub Department Head', type: 'select', employees: true },
      { key: 'code', label: 'SubDepartment Code', required: true, placeholder: 'SubDepartment Code' },
    ],
    columns: [{ label: 'Sub Department Name', field: 'name' }, { label: 'Department Name', field: 'department' }, { label: 'Sub Department Head', field: 'head' }, { label: 'SubDepartment Code', field: 'code' }],
  },
  {
    id: 'client-customer', label: 'Manage Client Customer', title: 'Client Customer', add: 'Add New Client Customer',
    fields: [name('Name', { placeholder: 'Name' }), { key: 'websites', label: 'Websites', type: 'lines', placeholder: 'Website' }],
    columns: [{ label: 'Name', field: 'name' }],
  },
  {
    id: 'country', label: 'Manage Country', title: 'Country', add: 'Add New Country',
    fields: [{ key: 'name', label: 'Country Name', type: 'select', required: true, options: COUNTRIES }, { key: 'code', label: 'Country Code', required: true, placeholder: 'Country Code' }],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Code', field: 'code' }],
  },
  {
    id: 'province', label: 'Manage Province', title: 'Province', add: 'Add New Province', upload: true,
    fields: [name('Province Name', { placeholder: 'Province Name' }), { key: 'country', label: 'Country', type: 'select', required: true, from: 'country' }],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Country', field: 'country' }],
  },
  {
    id: 'city', label: 'Manage City', title: 'City', add: 'Add New City', upload: true,
    fields: [
      name('City', { placeholder: 'City Name' }),
      { key: 'country', label: 'Country', type: 'select', required: true, from: 'country' },
      { key: 'province', label: 'Province', type: 'select', required: true, from: 'province', parentField: 'country', matchField: 'country' },
    ],
    columns: [{ label: 'City', field: 'name' }, { label: 'Country', field: 'country' }, { label: 'Province', field: 'province' }],
  },
  {
    id: 'area', label: 'Manage Area', title: 'Area', add: 'Add New Area', upload: true,
    fields: [
      name('Area Name', { placeholder: 'Area Name' }),
      { key: 'country', label: 'Country', type: 'select', required: true, from: 'country' },
      { key: 'province', label: 'Province', type: 'select', required: true, from: 'province', parentField: 'country', matchField: 'country' },
      { key: 'city', label: 'City', type: 'select', required: true, from: 'city', parentField: 'province', matchField: 'province' },
    ],
    columns: [{ label: 'Area Name', field: 'name' }, { label: 'Country', field: 'country' }, { label: 'Province', field: 'province' }, { label: 'City', field: 'city' }],
  },
  {
    id: 'vendor', label: 'Manage Vendor', title: 'Vendor', add: 'Add New Vendor',
    fields: [
      name('Vendor Name', { placeholder: 'Vendor Name' }),
      { key: 'code', label: 'Vendor Code', placeholder: 'Vendor Code' },
      { key: 'country', label: 'Country', type: 'select', required: true, from: 'country' },
      { key: 'charges', label: 'Service Charges', type: 'number', required: true, suffix: '%', placeholder: 'Service Charges' },
      { key: 'vat', label: 'VAT 13%', type: 'select', required: true, options: ['Yes', 'No'] },
    ],
    columns: [{ label: 'Vendor Name', field: 'name' }, { label: 'Vendor Code', field: 'code' }, { label: 'Country', field: 'country' }, { label: 'Service Charges', field: 'charges' }, { label: 'VAT 13%', field: 'vat' }],
  },
  {
    id: 'region', label: 'Manage Region', title: 'Region', add: 'Add New Region',
    fields: [{ key: 'code', label: 'Region Code', required: true, placeholder: 'Region Code' }, name('Region Name', { placeholder: 'Region Name' })],
    columns: [{ label: 'Region Code', field: 'code' }, { label: 'Region Name', field: 'name' }],
  },
  {
    id: 'cost-center', label: 'Manage Cost Center', title: 'Cost Center', add: 'Add New Cost Center',
    fields: [{ key: 'code', label: 'Cost Center Code', required: true, placeholder: 'Code' }, name('Cost Center Name', { placeholder: 'Name' })],
    columns: [{ label: 'Cost Center Code', field: 'code' }, { label: 'Cost Center Name', field: 'name' }],
  },
  {
    id: 'gl-class', label: 'Manage G.L Class', title: 'G.L Class', add: 'Add New G.L Class',
    fields: [{ key: 'code', label: 'Class Code', required: true, placeholder: 'Class Code' }, name('Class Title', { placeholder: 'Class Title' })],
    columns: [{ label: 'Class Code', field: 'code' }, { label: 'Class Title', field: 'name' }],
  },
  { id: 'document-type', label: 'Manage Document Type', title: 'Document Type', add: 'Add Document Type', active: true, createdLabel: true, fields: [name('Document Type', { placeholder: 'Document Type Name' })], columns: [{ label: 'Document Type', field: 'name' }] },
  { id: 'marital-status', label: 'Manage Marital Status', title: 'Marital Status', add: 'Add Marital Status', active: true, fields: [name('Marital Status', { placeholder: 'Marital Status Name' })], columns: [{ label: 'Marital Status', field: 'name' }] },
  {
    id: 'exit-type', label: 'Manage Exit Type', title: 'Exit Type', add: 'Add Exit Type', active: true,
    fields: [name('Exit Type', { placeholder: 'Exit Type Name' }), { key: 'resignDate', label: 'Resign Date Necessary For Exit Type', type: 'select', options: YES_NO, defaultValue: 'No' }],
    columns: [{ label: 'Exit Type', field: 'name' }, { label: 'Resign Date', field: 'resignDate', tick: true }],
  },
  {
    id: 'expense-unit', label: 'Manage Expense Unit', title: 'Expense Unit', add: 'Add New Expense Unit',
    fields: [name('Expense Unit', { placeholder: 'Expense Unit' }), { key: 'distance', label: 'Distance Based', type: 'select', options: YES_NO, defaultValue: 'No' }],
    columns: [{ label: 'Name', field: 'name' }],
  },
  {
    // The company's Separation Reasons Glossary: why people leave, and what each reason means for rehiring and notice. See backend/app/services/separation_policy.py.
    id: 'resign-type', label: 'Manage Resign Type', title: 'Separation Reason', add: 'Add New Separation Reason', active: true,
    fields: [
      name('Separation Reason', { placeholder: 'Separation Reason' }),
      { key: 'category', label: 'Category', type: 'select', options: ['Voluntary', 'Involuntary'], required: true, defaultValue: 'Voluntary' },
      { key: 'rehire', label: 'Eligible for Rehire', type: 'select', options: ['Yes', 'No', 'N/A'], defaultValue: 'Yes' },
      { key: 'cooling', label: 'Cooling Off Period', placeholder: 'e.g. 3 Months, 1 Year, Permanently', defaultValue: 'N/A' },
      { key: 'coolingUnserved', label: 'Cooling Off Period (Notice Not Served)', placeholder: 'e.g. 1 Year', defaultValue: 'N/A', showWhen: { field: 'category', values: ['Voluntary'] } },
      { key: 'deduction', label: 'Notice Period Deduction', type: 'select', options: ['No', 'Yes'], defaultValue: 'No', showWhen: { field: 'category', values: ['Involuntary'] } },
      { key: 'definition', label: 'Definition / When to Use', type: 'textarea' },
      { key: 'comments', label: 'Comments', type: 'textarea' },
    ],
    columns: [{ label: 'Separation Reason', field: 'name' }, { label: 'Category', field: 'category' }, { label: 'Eligible for Rehire', field: 'rehire' }, { label: 'Cooling Off Period', field: 'cooling' },
      { label: 'Notice Not Served', field: 'coolingUnserved' }, { label: 'Notice Deduction', field: 'deduction' }, { label: 'Definition', field: 'definition' }],
  },
  {
    id: 'division', label: 'Manage Division', title: 'Division', add: 'Add New Division',
    fields: [name('Division', { placeholder: 'Division Name' }), { key: 'head', label: 'Division Head', type: 'select', employees: true }],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Division Head', field: 'head' }],
  },
  { id: 'grade', label: 'Manage Grade', title: 'Grade', add: 'Add New Grade', fields: [name('Grade', { placeholder: 'Grade Name' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'floor', label: 'Manage Floor', title: 'Floor', add: 'Add New Floor', fields: [name('Floor', { placeholder: 'Floor Name' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'room', label: 'Manage Room', title: 'Room', add: 'Add New Room', fields: [name('Room', { placeholder: 'Room Name' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'university', label: 'Manage University', title: 'University', add: 'Add New University', active: true, fields: [name('University', { placeholder: 'University Name' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'gender', label: 'Manage Gender', title: 'Gender', add: 'Add New Gender', active: true, fields: [name('Gender', { placeholder: 'Gender Name' })], columns: [{ label: 'Name', field: 'name' }] },
  {
    id: 'minimum-wage', label: 'Manage Minimum Wage', title: 'Minimum Wage', add: 'Add New Minimum Wage', active: true,
    fields: [name('Minimum Wage', { type: 'number', placeholder: 'Minimum Wage' }), { key: 'province', label: 'Province', type: 'select', from: 'province' }],
    columns: [{ label: 'Minimum Wage', field: 'name' }, { label: 'Province', field: 'province' }],
  },
  { id: 'qualification-type', label: 'Manage Qualification Type.', title: 'Qualification Type', add: 'Add New Qualification Type', active: true, fields: [name('Qualification Type', { placeholder: 'Qualification Type' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'health-insurance', label: 'Manage Health Insurance', title: 'Health Insurance', add: 'Add New Health Insurance', active: true, fields: [name('Health Insurance', { placeholder: 'Health Insurance' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'nationality', label: 'Manage Nationality', title: 'Nationality', add: 'Add New Nationality', active: true, fields: [name('Nationality', { placeholder: 'Nationality' })], columns: [{ label: 'Name', field: 'name' }] },
  { id: 'competency-category', label: 'Manage Competency Category', title: 'Competency Category', add: 'Add Competency Category', createdLabel: true, fields: [name('Competency Category', { placeholder: 'Competency Category' })], columns: [{ label: 'Name', field: 'name' }] },
  {
    id: 'competency', label: 'Manage Competency', title: 'Competency', add: 'Add Competency', modalTitle: 'Add Competency',
    fields: [name('Add Competency', { placeholder: 'Add Competency' }), { key: 'category', label: 'Competency Category', type: 'select', required: true, from: 'competency-category' }],
    columns: [{ label: 'Name', field: 'name' }, { label: 'Competency Category', field: 'category' }],
  },
  { id: 'transition-type', label: 'Manage Transition Type', title: 'Transition Type', add: 'Add Transition Type', active: true, modalTitle: 'Add Transition-Type', fields: [name('Transition Type', { placeholder: 'Transition Type' })], columns: [{ label: 'Transition Type', field: 'name' }] },
  {
    id: 'transition-nature', label: 'Manage Transition Nature', title: 'Transition Nature', add: 'Add Transition Nature', active: true, modalTitle: 'Add Transition Nature',
    fields: [name('Transition Nature', { placeholder: 'Transition Nature' }), { key: 'type', label: 'Transition Type', type: 'select', required: true, from: 'transition-type' }],
    columns: [{ label: 'Transition Nature', field: 'name' }, { label: 'Transition Type', field: 'type' }],
  },
]

export const constantById = (id: string) => constants.find((item) => item.id === id)
export const constantScreen = (id: string) => `constant-${id}`

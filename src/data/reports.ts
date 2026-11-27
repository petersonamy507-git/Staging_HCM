import data from './reportDefs.json'

/** One form field of a report. `org` marks an organisation filter, sent to the API under that parameter name. */
export type ReportFilter = {
  key: string
  label: string
  type: 'select' | 'date' | 'text' | 'number' | 'multi'
  required?: boolean
  options?: string[]
  /** A literal, or one of 'today', 'current-month', 'current-year'. */
  default?: string
  org?: string
  /** Options come from a catalog: leave types, payroll setups, projects. */
  source?: 'leave-type' | 'payroll-setup' | 'project' | 'card-template' | 'loan-type' | 'processing-entity'
}

export type ReportDef = {
  id: string
  group: 'hr' | 'attendance' | 'leave' | 'payroll' | 'separation'
  label: string
  title: string
  filters: ReportFilter[]
  toggles: { key: string; label: string; default: 'ON' | 'OFF' }[]
  extras: { label: string; checked: boolean }[]
  /** Opened from its own screen (a View Report button), so it is not listed in the Reports menu. */
  hidden?: boolean
}

export const reportDefs = data.reports as ReportDef[]
export const reportGroupLabels = data.groups as Record<ReportDef['group'], string>

export const reportDefById = (id: string) => reportDefs.find((item) => item.id === id)

/** Result of GET /reports/{id}. */
export type ReportData = {
  id: string
  title: string
  subtitle: string
  columns: string[]
  rows: string[][]
  supported: boolean
  note: string
  /** Row index -> a full-width line shown above that row (one block per employee, a station heading, ...). */
  headers?: Record<string, string>
  /** A band of group titles above the column headings; the spans add up to the number of columns. */
  spans?: { label: string; span: number }[]
  /** A chart drawn above the table. */
  chart?: { type: 'line' | 'bar'; title?: string; labels: string[]; series: { name: string; values: number[] }[] } | null
  /** One page per entry (a payslip, a tax certificate ...) built from sections. */
  documents?: ReportDocument[]
  /** The report has an Excel workbook of its own (`/reports/<id>/xlsx`) in FlowHCM's layout, and prints with the company name above the title. */
  excel?: boolean
  /** The report is a sheet the bank uploads: the Excel button downloads the CSV file (`/reports/<id>/csv`). */
  csv?: boolean
  company?: string
  /** The query the report was generated with (set by the page, so the Excel download uses the same filters). */
  query?: string
  /** Lines printed under the table. */
  footer?: string[]
  printed_by: string
  printed_on: string
  employees: number
}

export type DocSection =
  | { type: 'title'; text: string }
  | { type: 'text'; text: string }
  | { type: 'kv'; title?: string; columns?: number; pairs: [string, string][]; style?: 'grid' | 'certificate' }
  | { type: 'table'; title?: string; columns: string[]; rows: string[][]; boldLast?: boolean }
  | { type: 'split'; columns: { title: string; heading?: string; rows: [string, string][]; total?: [string, string] }[] }
  | { type: 'lines'; rows: [string, string][] }
export type ReportDocument = { title: string; subtitle?: string; sections: DocSection[]; setup?: string }  // setup: the payroll setup of a payslip, whose logo is printed on it

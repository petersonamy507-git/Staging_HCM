import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { distinct, reportById, reportGroups } from '../../data/catalog'
import { PAYROLL_SETUPS_SCREEN } from '../../data/payrollCatalogs'
import { reportDefById, type ReportData, type ReportDef, type ReportFilter } from '../../data/reports'
import { ApiError, api, downloadFile } from '../../lib/api'
import { clock12, todayIso } from '../../lib/dates'
import { canOpenReport } from '../../lib/access'
import { NoAccess } from './NoAccess'
import { constantNames, recordNames } from '../../lib/options'
import { useApp } from '../../state/AppProvider'
import type { Employee } from '../../types'
import { SideNav } from '../layout/SideNav'
import { LineChart, GroupedBarChart, PALETTE } from '../dashboard/Charts'
import { DOCUMENT_PRINT_CSS, DocumentPage, documentHtml } from './ReportDocuments'
import { loadLogo } from '../payroll/PayslipSheet'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { MultiFilter, MultiSelect } from '../ui/MultiSelect'
import { Panel } from '../ui/Panel'
import { cleanInput } from '../../lib/inputRules'

const PAGE = 30
const ORG_FIELD: Record<string, keyof Employee> = {
  country: 'country', province: 'province', city: 'city', area: 'area', vendor: 'vendor', station: 'station', department: 'department', sub_department: 'sub',
  employee_group: 'group', division: 'division', grade: 'grade', status: 'employmentStatus', designation: 'designation',
}
/** Besides the organisation filters, these report filters take several values. The rest (month, year, format, ...) are one choice by nature. */
const SEVERAL = ['payroll_setup', 'processing_entity', 'employee_s_bank', 'designation', 'gender']
const BANK_KEYS = ['employer_s_bank', 'employee_s_bank', 'branch']
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

const resolveDefault = (filter: ReportFilter): string => {
  const now = new Date()
  if (filter.default === 'today') return todayIso()
  if (filter.default === 'current-month') return MONTHS[now.getMonth()]
  if (filter.default === 'current-year') return String(now.getFullYear())
  return filter.default ?? filter.options?.[0] ?? ''
}

const initialValues = (def: ReportDef) => Object.fromEntries(def.filters.map((filter) => [filter.key, filter.type === 'multi' ? '' : resolveDefault(filter)]))

/** Builds the query string the report API reads: organisation filters by their API name, the rest by key, toggles as t_<key>. */
function queryOf(def: ReportDef, values: Record<string, string>, toggles: Record<string, boolean>, extras: Record<string, boolean>) {
  const params = new URLSearchParams()
  for (const filter of def.filters) {
    const value = (values[filter.key] ?? '').trim()
    if (!value || value === '--ALL--' || value === 'Select One') continue
    params.set(filter.key === 'in_active_employees' || filter.key === 'in_active_employee' ? 'inactive_employees' : filter.org ?? filter.key, value)
    if (!filter.org) params.set(filter.key, value)
  }
  def.toggles.forEach((toggle) => { if (toggles[toggle.key]) params.set(`t_${toggle.key}`, 'ON') })
  const ticked = def.extras.filter((item) => extras[item.label]).map((item) => item.label)
  if (ticked.length) params.set('extras', ticked.join('|'))
  return params.toString()
}

const escapeHtml = (text: string) => text.replace(/[&<>"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[char] ?? char))

/** The table rows with each section line (one block per employee, a station heading, ...) put back above the row it introduces. */
function exportRows(result: ReportData): string[][] {
  return result.rows.flatMap((row, index) => (result.headers?.[String(index)] ? [[result.headers[String(index)]], row] : [row]))
}

/** The documents as plain rows for the Excel (CSV) download: each table of each page, one after the other. */
function documentRows(documents: NonNullable<ReportData['documents']>): string[][] {
  return documents.flatMap((doc) => [[doc.title], ...doc.sections.flatMap((section): string[][] => {
    if (section.type === 'kv' || section.type === 'lines') return section.type === 'kv' ? section.pairs : section.rows
    if (section.type === 'table') return [section.columns, ...section.rows]
    if (section.type === 'split') return section.columns.flatMap((column) => [[column.title], ...column.rows, ...(column.total ? [column.total] : [])])
    return []
  }), []])
}

/** Opens the report in its own window and prints it (choose "Save as PDF" there for a PDF). */
async function printReport(result: ReportData, known: Record<string, string> = {}) {
  const win = window.open('', '_blank', 'width=1100,height=800')  // opened first, while the click still counts; the logos of the payslips are fetched before it is filled
  if (!win) return
  const logos = { ...known }
  for (const name of new Set((result.documents ?? []).map((doc) => doc.setup).filter((setup): setup is string => typeof setup === 'string' && setup !== '' && !(setup in logos)))) logos[name] = await loadLogo(name)
  const head = result.columns.map((column) => `<th>${escapeHtml(column)}</th>`).join('')
  const band = result.spans?.length ? `<tr>${result.spans.map((item) => `<th colspan="${item.span}" style="text-align:center">${escapeHtml(item.label)}</th>`).join('')}</tr>` : ''
  const footer = (result.footer ?? []).map((line) => `<p class="foot">${escapeHtml(line)}</p>`).join('')
  const span = Math.max(1, result.columns.length)
  const flow = Boolean(result.excel)  // a report laid out like FlowHCM's PDF: company and title centred, no print date line, centred cells, Grand Total in bold
  const body = result.rows.map((row, at) => {
    const heading = result.headers?.[String(at)]
    return `${heading ? `<tr><td class="section" colspan="${span}">${escapeHtml(heading)}</td></tr>` : ''}<tr${flow && (row[0] === 'Grand Total' || row[1] === 'Total') ? ' class="gt"' : ''}>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`
  }).join('')
  const now = new Date()
  const stamp = `${String(now.getDate()).padStart(2, '0')}/${String(now.getMonth() + 1).padStart(2, '0')}/${now.getFullYear()} ${clock12(`${now.getHours()}:${String(now.getMinutes()).padStart(2, '0')}`)}`
  win.document.write(`<!doctype html><title>${escapeHtml(result.title)}</title><style>
    *{-webkit-print-color-adjust:exact;print-color-adjust:exact} /* colours and logos print even when the print dialog's "Background graphics" is off */
    body{font:12px/1.4 system-ui,sans-serif;margin:16px;color:#222} h1{font-size:18px;margin:0} .meta{display:flex;justify-content:space-between;color:#555;margin:6px 0 12px}
    table{border-collapse:collapse;width:100%} th,td{border:1px solid #bbb;padding:3px 6px;text-align:left} th{background:#eef1f5} .section{background:#f6f8fb;font-weight:600} @media print{@page{size:landscape;margin:10mm}}
    ${flow ? `.co{text-align:center;color:#2f6fb5;font:22px Georgia,serif;margin:4px 0 2px} h1{text-align:center;font-weight:400;font-size:22px;margin-bottom:14px}
    th,td{border-color:#ddd;text-align:center;vertical-align:middle;font-size:9px;padding:3px 2px} thead th{background:#fff;border-top:3px solid #2f6fb5;font-weight:700} tr.gt td{font-weight:700}
    .stamp{margin-top:18px;padding-top:6px;border-top:1px solid #ccc;font-size:11px} @media print{@page{size:landscape;margin:0} body{margin:0;padding:10mm}}` : ''}
  </style>${result.documents?.length ? '' : flow ? `<div class="co">${escapeHtml(result.company ?? '')}</div><h1>${escapeHtml(result.title)}</h1>` : `<h1>${escapeHtml(result.title)}</h1><div class="meta"><span>${escapeHtml(result.subtitle)}</span><span>Print Date: ${escapeHtml(result.printed_on)} · Printed By: ${escapeHtml(result.printed_by)}</span></div>`}
  ${result.documents?.length ? '' : `<table><thead>${band}<tr>${head}</tr></thead><tbody>${body}</tbody></table>${footer}${flow ? `<div class="stamp"><b>${escapeHtml(result.title)}</b><br>${stamp}</div>` : ''}`}`)
  if (result.documents?.length) {
    win.document.write(`<style>${DOCUMENT_PRINT_CSS}</style>${result.documents.map((doc) => documentHtml(doc, escapeHtml, '', logos[doc.setup ?? ''] ?? '')).join('')}`)
  }
  win.document.close()
  win.focus()
  win.print()
}

function Viewer({ result, onClose }: { result: ReportData; onClose: () => void }) {
  const app = useApp()
  const [page, setPage] = useState(1)
  const documents = result.documents ?? []
  // the logo of each payroll setup that the payslips of this report belong to (one request per setup)
  const [logos, setLogos] = useState<Record<string, string>>({})
  useEffect(() => {
    const setups = [...new Set(documents.map((doc) => doc.setup).filter((name): name is string => Boolean(name)))]
    if (!setups.length) { setLogos({}); return }
    void Promise.all(setups.map(async (name) => [name, await loadLogo(name)] as const)).then((pairs) => setLogos(Object.fromEntries(pairs)))
  }, [result]) // eslint-disable-line react-hooks/exhaustive-deps
  const pages = documents.length ? documents.length : Math.max(1, Math.ceil(result.rows.length / PAGE))
  useEffect(() => { setPage(1) }, [result])
  const shown = result.rows.slice((page - 1) * PAGE, page * PAGE)
  const chart = result.chart && result.chart.labels.length ? result.chart : null
  return (
    <div className="result-block" id="report-result">
      <div className="viewer-bar">
        <div className="viewer-pager">
          <button type="button" aria-label="First page" disabled={page === 1} onClick={() => setPage(1)}>&laquo;</button>
          <button type="button" aria-label="Previous page" disabled={page === 1} onClick={() => setPage(page - 1)}>&lsaquo;</button>
          <select className="input mini" aria-label="Page" value={page} onChange={(event) => setPage(Number(event.target.value))}>
            {Array.from({ length: pages }, (_, at) => <option key={at + 1} value={at + 1}>{at + 1}</option>)}
          </select>
          <button type="button" aria-label="Next page" disabled={page === pages} onClick={() => setPage(page + 1)}>&rsaquo;</button>
          <button type="button" aria-label="Last page" disabled={page === pages} onClick={() => setPage(pages)}>&raquo;</button>
        </div>
        <div className="toolbar-btns">
          <Button variant="ghost" disabled={!result.supported} onClick={() => void printReport(result, logos)}>Print</Button>
          <Button variant="ghost" disabled={!result.supported} onClick={() => void printReport(result, logos)}>PDF</Button>
          <Button variant="ghost" disabled={!result.supported || (!result.rows.length && !documents.length)} onClick={() => {
            if (result.csv && result.query !== undefined) {  // a bank sheet: the file as the bank takes it
              downloadFile(`/reports/${result.id}/csv?${result.query}`, '').catch((failure) => app.notify(failure instanceof ApiError ? failure.message : 'Could not download the file.', 'bad'))
              return
            }
            if ((result.excel || result.rows.length || !documents.length) && result.query !== undefined) {  // a table downloads as a workbook with every cell text; report pages as CSV
              downloadFile(`/reports/${result.id}/xlsx?${result.query}`, '').catch((failure) => app.notify(failure instanceof ApiError ? failure.message : 'Could not download the Excel file.', 'bad'))
              return
            }
            app.download(`${result.title.replace(/\W+/g, '')}.csv`, documents.length ? documentRows(documents) : [...(result.spans?.length ? [result.spans.flatMap((item) => [item.label, ...Array(item.span - 1).fill('')])] : []), result.columns, ...exportRows(result)])
          }}>Excel</Button>
          <Button variant="ghost" onClick={onClose}>Close</Button>
        </div>
      </div>
      <h2 style={{ margin: '8px 0 2px' }}>{result.title}</h2>
      <div className="viewer-meta"><span>{result.subtitle}</span>{documents.length ? null : <span>Print Date: {result.printed_on} · Printed By: {result.printed_by}</span>}</div>
      {result.supported && chart ? (
        <div className="report-chart">
          {chart.title ? <h4>{chart.title}</h4> : null}
          {chart.type === 'bar'
            ? <GroupedBarChart categories={chart.labels} series={chart.series.map((item, at) => ({ name: item.name, color: PALETTE[at % PALETTE.length], values: item.values }))} />
            : <LineChart labels={chart.labels} unit="" label={chart.title ?? 'Trend'} series={chart.series.map((item, at) => ({ name: item.name, color: PALETTE[at % PALETTE.length], values: item.values }))} />}
          <div className="chart-legend">{chart.series.map((item, at) => <span key={item.name}><i style={{ background: PALETTE[at % PALETTE.length] }} />{item.name}</span>)}</div>
        </div>
      ) : null}
      {result.supported && documents.length ? <DocumentPage doc={documents[page - 1]} logo={logos[documents[page - 1].setup ?? '']} /> : null}
      {result.supported && !documents.length ? (
        <div className="table-wrap">
          <table className={result.columns.length > 12 ? 'wide fit' : 'wide'}>
            <thead>
              {result.spans?.length ? <tr className="band-row">{result.spans.map((item, at) => <th key={`${item.label}-${at}`} colSpan={item.span} className="band">{item.label}</th>)}</tr> : null}
              <tr>{result.columns.map((column, index) => <th key={`${column}-${index}`}>{column}</th>)}</tr>
            </thead>
            <tbody>
              {shown.map((row, index) => {
                const heading = result.headers?.[String((page - 1) * PAGE + index)]
                return [
                  heading ? <tr key={`h${index}`} className="marked"><td colSpan={Math.max(1, result.columns.length)}><strong style={{ whiteSpace: 'pre-line' }}>{heading}</strong></td></tr> : null,
                  <tr key={index} className={/^total$/i.test(row[1] ?? '') ? 'marked' : undefined}>{row.map((cell, at) => <td key={at} className={cell === 'Y' ? 'yn-yes' : cell === 'N' ? 'yn-no' : undefined}>{cell}</td>)}</tr>,
                ]
              })}
              {shown.length ? null : <tr><td colSpan={Math.max(1, result.columns.length)} className="empty">No Record Found</td></tr>}
            </tbody>
          </table>
        </div>
      ) : <p className="empty">{result.note}</p>}
      {result.supported && !documents.length ? <p className="muted">Records {result.rows.length ? (page - 1) * PAGE + 1 : 0} - {Math.min(page * PAGE, result.rows.length)} of {result.rows.length}</p> : null}
      {result.supported && documents.length ? <p className="muted">Page {page} of {documents.length}</p> : null}
      {result.supported && !documents.length && result.footer?.length ? <div className="report-footer">{result.footer.map((line) => <p key={line}>{line}</p>)}</div> : null}
      {result.supported && result.note ? <p className="muted report-note">{result.note}</p> : null}
    </div>
  )
}

function ReportsView() {
  const { section = 'attendancedetail' } = useParams()
  const current = reportById(section)
  const def = reportDefById(current.id) ?? reportDefById('attendancedetail')!
  const app = useApp()
  const [values, setValues] = useState<Record<string, string>>(() => initialValues(def))
  const [toggles, setToggles] = useState<Record<string, boolean>>(() => Object.fromEntries(def.toggles.map((item) => [item.key, item.default === 'ON'])))
  const [extras, setExtras] = useState<Record<string, boolean>>(() => Object.fromEntries(def.extras.map((item) => [item.label, item.checked])))
  const [result, setResult] = useState<ReportData | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [catalogs, setCatalogs] = useState<Record<string, string[]>>({})
  const [banks, setBanks] = useState<{ employer: string[]; employee: string[]; accounts: { bank: string; label: string }[] }>({ employer: [], employee: [], accounts: [] })

  useEffect(() => {
    setValues(initialValues(def))
    setToggles(Object.fromEntries(def.toggles.map((item) => [item.key, item.default === 'ON'])))
    setExtras(Object.fromEntries(def.extras.map((item) => [item.label, item.checked])))
    setResult(null)
    setError('')
  }, [def])
  useEffect(() => {
    const sources = [...new Set(def.filters.flatMap((filter) => (filter.source ? [filter.source] : [])))]
    sources.forEach((source) => {
      const screen = source === 'leave-type' ? 'catalog-leave-type' : source === 'payroll-setup' ? PAYROLL_SETUPS_SCREEN : source === 'processing-entity' ? 'constant-processing-entity' : source === 'card-template' ? 'org-card-template' : source === 'loan-type' ? 'catalog-loan-type' : 'project'
      recordNames(screen).then((names) => setCatalogs((state) => ({ ...state, [source]: names }))).catch(() => undefined)
    })
  }, [def])

  // The bank lists come from Organization > Constant (Employer Bank, Employee Bank, Bank Branch), the same lists Salary Setup uses; a branch reads "<branch> - <account title>" as it does there.
  const wantsBanks = def.filters.some((filter) => BANK_KEYS.includes(filter.key))
  useEffect(() => {
    if (!wantsBanks) return
    Promise.all([constantNames('employer-bank').catch(() => [] as string[]), constantNames('employee-bank').catch(() => [] as string[]), api<{ items: { cells: unknown[]; status: string }[] }>('/records/constant-bank-branch?size=200').catch(() => ({ items: [] }))])
      .then(([employer, employee, branches]) => setBanks({
        employer, employee,
        accounts: branches.items.filter((row) => row.status !== 'Inactive').map((row) => { const [bank = '', , branch = '', , , title = ''] = row.cells.map(String); return { bank, label: title ? `${branch} - ${title}` : branch } }).filter((item) => item.label),
      }))
  }, [wantsBanks])

  const groups = useMemo(() => [...new Set(app.employees.map((employee) => employee.group).filter(Boolean))], [app.employees])
  const inactive = useMemo(() => [...new Set(app.employees.filter((employee) => employee.accountStatus !== 'Active').map((employee) => employee.name))].sort((a, b) => a.localeCompare(b)), [app.employees])
  const showsInactive = (values.in_active_employees ?? values.in_active_employee ?? '') === 'inactive employees'
  const optionsOf = (filter: ReportFilter): string[] => {
    if (filter.org) {
      const field = ORG_FIELD[filter.org]
      // Employee lists the active people; with In-Active Employees = "inactive employees" it lists only the people who left.
      const list = filter.org === 'employee' ? (showsInactive ? inactive : [...new Set(app.employees.filter((e) => e.accountStatus === 'Active').map((e) => e.name))]) : field ? distinct(app.employees, field) : []
      return ['--ALL--', ...list.sort((a, b) => a.localeCompare(b))]
    }
    if (filter.key === 'employer_s_bank') return ['Select One', ...[...new Set([...banks.employer, ...banks.accounts.map((item) => item.bank)])].sort((a, b) => a.localeCompare(b))]
    if (filter.key === 'employee_s_bank') return ['--ALL--', ...banks.employee]
    if (filter.key === 'branch' && BANK_KEYS.includes('branch')) {
      const bank = (values.employer_s_bank ?? '').toLowerCase()
      return ['Select One', ...banks.accounts.filter((item) => !bank || bank === 'select one' || item.bank.toLowerCase() === bank).map((item) => item.label).sort((a, b) => a.localeCompare(b))]
    }
    if (filter.key === 'gender') return ['--ALL--', 'Male', 'Female', 'Other']
    if (filter.key === 'designation') return ['--ALL--', ...distinct(app.employees, 'designation').sort((a, b) => a.localeCompare(b))]
    if (filter.source && catalogs[filter.source]) return ['--ALL--', ...catalogs[filter.source]]
    return filter.options?.length ? filter.options : ['--ALL--']
  }
  // Payroll Setup and Employee Group both apply: choosing a setup that is also the name of a group picks that group too (Inoviotech Pvt Ltd does not bring in the Ivertex Labs people
  // who happen to be paid through it); setting the group back to --ALL-- includes them. A bank and its branch go together the same way.
  const set = (key: string, value: string) => setValues((state) => {
    const next = { ...state, [key]: value }
    if (key === 'payroll_setup' && 'employee_group' in state) next.employee_group = value && value !== '--ALL--' && value.split('|').every((item) => groups.includes(item)) ? value : '--ALL--'
    if (key === 'employer_s_bank' && 'branch' in state) next.branch = 'Select One'
    if ((key === 'in_active_employees' || key === 'in_active_employee') && 'employee' in state) next.employee = '--ALL--'  // the Employee list changes with it
    return next
  })

  const generate = async () => {
    const missing = def.filters.filter((filter) => filter.required && !(values[filter.key] ?? '').trim()).map((filter) => filter.label)
    if (missing.length) { setError(`Required: ${missing.join(', ')}.`); return }
    setError('')
    setBusy(true)
    try {
      const query = queryOf(def, values, toggles, extras)
      const data = await api<ReportData>(`/reports/${def.id}?${query}`)
      setResult({ ...data, title: data.title || def.title, query })
      setValues(initialValues(def))
      requestAnimationFrame(() => document.getElementById('report-result')?.scrollIntoView({ block: 'nearest' }))
    } catch (failure) {
      setResult(null)
      setError(failure instanceof ApiError ? failure.message : 'Could not generate the report.')
    } finally {
      setBusy(false)
    }
  }

  const field = (filter: ReportFilter) => {
    const value = values[filter.key] ?? ''
    const label = <span>{filter.label}{filter.required ? <b className="req"> *</b> : null}</span>
    if (filter.type === 'multi') {
      return <div className="field" key={filter.key}>{label}<MultiSelect label={filter.label} placeholder="" value={value ? value.split(',') : []} options={inactive} onChange={(next) => set(filter.key, next.join(','))} /></div>
    }
    if (filter.type === 'date') return <label className="field" key={filter.key}>{label}<input className="input" type="date" value={value} onChange={(event) => set(filter.key, event.target.value)} /></label>
    if (filter.type === 'text' || filter.type === 'number') {
      return <label className="field" key={filter.key}>{label}<input className="input" type={filter.type} value={value} placeholder={filter.label} onChange={(event) => set(filter.key, filter.type === 'text' ? cleanInput(filter.key, filter.label, event.target.value) : event.target.value)} /></label>
    }
    const options = optionsOf(filter)
    if (filter.org || SEVERAL.includes(filter.key)) {  // the filters that take several values
      const blanks = ['', '--ALL--', 'ALL', 'Select One', '(blank) / --ALL--']
      const all = options.find((option) => blanks.includes(option)) ?? '--ALL--'
      return <div className="field" key={filter.key}>{label}<MultiFilter label={filter.label} all={all} value={value} options={options.filter((option) => !blanks.includes(option))} onChange={(next) => set(filter.key, next)} /></div>
    }
    return (
      <label className="field" key={filter.key}>{label}
        <select className="input" value={value} onChange={(event) => set(filter.key, event.target.value)}>
          {value && !options.includes(value) ? <option>{value}</option> : null}
          {options.map((option) => <option key={option}>{option}</option>)}
        </select>
      </label>
    )
  }

  return (
    <div className="module">
      <SideNav title="Reports">
        {reportGroups.filter((item) => canOpenReport(app.account, item.id)).map((item) => {
          // A group the person has opened or closed stays that way; until then the group of the report on screen is open.
          const open = item.id in app.reportOpen ? app.reportOpen[item.id] : item.children.some((child) => child.id === current.id)
          return (
            <div key={item.id}>
              <button type="button" className={`group-btn${open ? ' open' : ''}`} onClick={() => app.toggleReportGroup(item.id, open)}>
                <Icon name={item.icon} /><span>{item.label}</span><Icon name="chevron-right" className="chev" />
              </button>
              {open ? (
                <div className="group-children">
                  {item.children.filter((child) => !child.hidden).map((child) => (
                    <Link key={child.id} className={child.id === current.id ? 'active' : ''} to={`/reports/${child.id}`}>{child.label}</Link>
                  ))}
                </div>
              ) : null}
            </div>
          )
        })}
      </SideNav>
      <div className="module-main">
        <Panel title={def.title}>
          <form className="report-form" onSubmit={(event) => { event.preventDefault(); void generate() }}>
            {def.filters.map(field)}
            {def.extras.length ? (
              <div className="extra-box">
                <div className="extra-tools">
                  <button type="button" className="linkish" onClick={() => setExtras(Object.fromEntries(def.extras.map((item) => [item.label, true])))}>Check All</button>
                  <button type="button" className="linkish" onClick={() => setExtras({})}>UnCheck All</button>
                </div>
                <div className="extra-scroll">
                  {def.extras.map((item) => (
                    <label className="chk" key={item.label}>
                      <input type="checkbox" checked={Boolean(extras[item.label])} onChange={(event) => setExtras({ ...extras, [item.label]: event.target.checked })} /> {item.label}
                    </label>
                  ))}
                </div>
              </div>
            ) : null}
            {def.toggles.length ? (
              <div className="stack">
                {def.toggles.map((toggle) => (
                  <div key={toggle.key} className={`switch${toggles[toggle.key] ? ' on' : ''}`}>
                    <button type="button" role="switch" aria-checked={Boolean(toggles[toggle.key])} aria-label={toggle.label} className="switch-knob" onClick={() => setToggles({ ...toggles, [toggle.key]: !toggles[toggle.key] })}>
                      <i aria-hidden="true">{toggles[toggle.key] ? 'On' : 'Off'}</i>
                    </button>
                    <span>{toggle.label}</span>
                  </div>
                ))}
              </div>
            ) : null}
            {error ? <p className="form-error" role="alert">{error}</p> : null}
            <div className="filter-actions" style={{ paddingLeft: 0 }}>
              <Button type="submit" disabled={busy}>{busy ? 'Generating…' : 'Generate Report'}</Button>
              <Button variant="ghost" onClick={() => { setResult(null); setError(''); setValues(initialValues(def)) }}>Cancel</Button>
            </div>
          </form>
          {result ? <Viewer result={result} onClose={() => setResult(null)} /> : null}
        </Panel>
      </div>
    </div>
  )
}

/** The reports screen; Finance gets the payroll reports only. */
export function ReportsPage() {
  const { section = 'attendancedetail' } = useParams()
  const app = useApp()
  return canOpenReport(app.account, reportById(section).group) ? <ReportsView key={section} /> : <NoAccess />
}

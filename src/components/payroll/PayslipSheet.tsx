import { useEffect, useState } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { api } from '../../lib/api'
import { MONTHS } from '../../lib/attendance'
import { displayDate } from '../../lib/dates'
import type { ReportDocument } from '../../data/reports'
import { DOCUMENT_PRINT_CSS, DocumentPage, documentHtml } from '../pages/ReportDocuments'
import type { Payslip } from './PayrollRuns'

const money = (value: string | number) => Number(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const sum = (rows: [string, string][]) => rows.reduce((total, [, amount]) => total + Number(amount || 0), 0)

/** The payslip as a document: who, earnings beside deductions, the net salary and the attendance it used. Shown in the dialog and printed as it is. */
/** The logo saved with a payslip's payroll setup ('' when it has none). */
export const loadLogo = (setup: string) => (setup ? api<Record<string, string>>(`/settings/${encodeURIComponent(`payroll-setup:${setup}`)}`).then((values) => values.payslipLogo || '').catch(() => '') : Promise.resolve(''))

/** The status line above a payslip: Approved, Disbursed, who paid and when, and the hold. */
const statusLine = (slip: Payslip) => {
  const lines = slip.lines ?? {}
  return `${slip.status}${slip.held ? ' · Salary on hold' : ''}${slip.disbursed ? ' · Disbursed' : ''}${lines.disbursement?.entity ? ` · Paid by ${lines.disbursement.entity}` : ''}${lines.disbursement?.date ? ` on ${displayDate(lines.disbursement.date)}` : ''}`
}

const escapeHtml = (text: string) => text.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] as string)

/** Every payslip is the same page as the Payslips report (FlowHCM's layout: logo, title and period, employee box, Earning / Deduction / Total Years To Date, net payment in words); the server builds it, so the report, this dialog and the print never differ. */
export function PayslipSheet({ slip, logo }: { slip: Payslip; logo?: string }) {
  const [page, setPage] = useState<(ReportDocument & { logo?: string }) | null>(null)
  const [failed, setFailed] = useState(false)
  const [own, setOwn] = useState('')
  useEffect(() => {
    setFailed(false)
    api<ReportDocument & { logo?: string }>(`/payroll/payslips/${slip.id}/document`).then(setPage).catch(() => setFailed(true))
  }, [slip.id, slip.net, slip.status, slip.lines])
  useEffect(() => { if (logo === undefined) void loadLogo(slip.payroll_setup).then(setOwn) }, [logo, slip.payroll_setup])
  const picture = logo ?? (page?.logo || own)
  if (failed || !page) return failed ? <PayslipTable slip={slip} logo={logo} /> : <p className="muted">Loading the payslip…</p>
  const edited = slip.lines?.edited?.[slip.lines.edited.length - 1]
  return (
    <div className="payslip-doc">
      <div className="payslip-status payslip-status-line">{statusLine(slip)}</div>
      <DocumentPage doc={page} logo={picture} />
      {edited ? <p className="muted">Edited by {edited.by} on {edited.at}: {edited.remark}</p> : null}
    </div>
  )
}

/** The plain table layout, kept only for when the page cannot be loaded. */
function PayslipTable({ slip, logo }: { slip: Payslip; logo?: string }) {
  const [own, setOwn] = useState('')
  useEffect(() => { if (logo === undefined) void loadLogo(slip.payroll_setup).then(setOwn) }, [logo, slip.payroll_setup])
  const picture = logo ?? own
  const lines = slip.lines ?? {}
  const earnings: [string, string][] = [...(lines.earnings ?? []), ...(lines.additions ?? [])]
  // A deduction made from a Deduction request is stored as "Deduction: <title>" so reports can tell it apart; the payslip shows the title as typed.
  // One Income Tax line: fold titled Income Tax / Tax / Tax Deduction rows into slip.tax (same rule as payslip_document).
  let taxTotal = Number(slip.tax) || 0
  const deductionLines: [string, string][] = []
  for (const [raw, amount] of lines.deductions ?? []) {
    const label = raw.replace(/^Deduction:\s*/i, '')
    if (/^(income tax|tax|tax deduction)$/i.test(label.trim())) { taxTotal += Number(amount) || 0; continue }
    deductionLines.push([label, amount])
  }
  // No empty "Income Tax 0" beside another tax that has an amount (same rule as payslip_document).
  const otherTax = deductionLines.some(([label, amount]) => /\btax\b/i.test(label) && Number(amount))
  const deductions: [string, string][] = taxTotal || !otherTax ? [...deductionLines, ['Income Tax', String(taxTotal)]] : deductionLines
  const rows = Math.max(earnings.length, deductions.length, 1)
  const attendance = lines.attendance
  const details = slip.details ?? {}
  return (
    <div className="payslip-doc">
      <div className="payslip-title">
        <div>{picture ? <img className="payslip-logo" src={picture} alt="" /> : null}<h2>Payslip</h2><span>{MONTHS[slip.month - 1]} {slip.year} · {slip.payslip_period}</span></div>
        <div className="payslip-status">{slip.status}{slip.held ? ' · Salary on hold' : ''}{slip.disbursed ? ' · Disbursed' : ''}{lines.disbursement?.entity ? ` · Paid by ${lines.disbursement.entity}` : ''}{lines.disbursement?.date ? ` on ${displayDate(lines.disbursement.date)}` : ''}</div>
      </div>
      <table className="payslip-who">
        <tbody>
          <tr><th>Employee</th><td>{slip.name}</td><th>Employee Code</th><td>{slip.code}</td></tr>
          <tr><th>Department</th><td>{details.department || '--'}</td><th>Sub Department</th><td>{details.sub || '--'}</td></tr>
          <tr><th>Station</th><td>{details.station || '--'}</td><th>Employee Group</th><td>{details.group || '--'}</td></tr>
          <tr><th>Payroll Setup</th><td>{slip.payroll_setup || '--'}</td><th>Payslip Type</th><td>{slip.payslip_type === 'FnF' ? 'Final Settlement' : 'Salary'}</td></tr>
        </tbody>
      </table>
      <table className="payslip-money">
        <thead><tr><th>Earnings</th><th className="num">Amount</th><th>Deductions</th><th className="num">Amount</th></tr></thead>
        <tbody>
          {Array.from({ length: rows }, (_, index) => (
            <tr key={index}>
              <td>{earnings[index]?.[0] ?? ''}</td><td className="num">{earnings[index] ? money(earnings[index][1]) : ''}</td>
              <td>{deductions[index]?.[0] ?? ''}</td><td className="num">{deductions[index] ? money(deductions[index][1]) : ''}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr><th>Total Earnings</th><th className="num">{money(Number(slip.gross) + Number(slip.additions))}</th><th>Total Deductions</th><th className="num">{money(Number(slip.deductions) + Number(slip.tax))}</th></tr>
        </tfoot>
      </table>
      <div className="payslip-net"><span>Net Salary</span><b>{money(slip.net)}</b></div>
      {lines.edited?.length ? <p className="muted">Edited by {lines.edited[lines.edited.length - 1].by} on {lines.edited[lines.edited.length - 1].at}: {lines.edited[lines.edited.length - 1].remark}</p> : null}
      {lines.employer?.length ? (
        <table className="payslip-money small">
          <thead><tr><th>Employer's Contribution</th><th className="num">Amount</th></tr></thead>
          <tbody>{lines.employer.map(([label, amount], index) => <tr key={`${label}-${index}`}><td>{label}</td><td className="num">{money(amount)}</td></tr>)}</tbody>
          <tfoot><tr><th>Total</th><th className="num">{money(sum(lines.employer))}</th></tr></tfoot>
        </table>
      ) : null}
      {attendance ? (
        <table className="payslip-who">
          <tbody>
            <tr><th>Paid Days</th><td>{String(attendance.paid_days ?? '--')}</td><th>Absent</th><td>{String(attendance.absent ?? '--')}</td></tr>
            <tr><th>LWOP</th><td>{String(attendance.lwop ?? '--')}</td><th>Penalty Days</th><td>{String(attendance.penalty ?? '--')}</td></tr>
          </tbody>
        </table>
      ) : null}
    </div>
  )
}

/** Prints the payslip alone, on one page, in its own window (the dashboard behind the dialog is not printed). */
export async function printPayslip(slip: Payslip) {
  const win = window.open('', '_blank', 'width=900,height=1100')  // opened first, while the click still counts, then filled once the page and logo are known
  if (!win) return
  try {
    const [page, own] = await Promise.all([api<ReportDocument & { logo?: string }>(`/payroll/payslips/${slip.id}/document`), loadLogo(slip.payroll_setup)])
    const logo = page.logo || own
    win.document.write(`<!doctype html><title>Payslip ${MONTHS[slip.month - 1]} ${slip.year} - ${escapeHtml(String(slip.code))}</title><style>body{font:12px/1.45 system-ui,'Segoe UI',sans-serif;color:#1c2430;margin:0;padding:14mm} .status{text-align:right;font-weight:700;color:#51607a;margin-bottom:6px}</style><style>${DOCUMENT_PRINT_CSS}</style><div class="status">${escapeHtml(statusLine(slip))}</div>${documentHtml(page, escapeHtml, '', logo)}`)
  } catch {
    win.document.write('<!doctype html><title>Payslip</title><p>The payslip could not be loaded.</p>')
  }
  win.document.close()
  win.focus()
  win.setTimeout(() => win.print(), 400)
}

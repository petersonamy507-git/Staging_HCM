import { useEffect, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { experienceText, toIso } from '../../lib/dates'
import { Button } from '../ui/Button'
import type { EmployeeDetail } from './EmployeeForm'
import { Loading } from '../ui/Loading'

type Row = Record<string, string>
const rows = (value: unknown): Row[] => (Array.isArray(value) ? value.filter((item): item is Row => typeof item === 'object' && item !== null) : [])

function Block({ title, pairs }: { title: string; pairs: [string, string][] }) {
  return (
    <section className="rep-block">
      <h3>{title}</h3>
      <dl>{pairs.map(([label, value]) => <div key={label}><dt>{label}:</dt><dd>{value || '--'}</dd></div>)}</dl>
    </section>
  )
}

const FULL_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
/** "13/December/1995" as the FlowHCM profile prints a date; text that is not a date is kept. */
const day = (value: string) => { const iso = toIso(value); return iso ? `${iso.slice(8)}/${FULL_MONTHS[Number(iso.slice(5, 7)) - 1]}/${iso.slice(0, 4)}` : value }

/** The printable Employee Profile report (Employee List > View Employee). */
export function EmployeeProfileView({ id, onClose }: { id: string; onClose: () => void }) {
  const app = useApp()
  const [employee, setEmployee] = useState<EmployeeDetail | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api<EmployeeDetail>(`/employees/${id}`).then(setEmployee).catch((failure) => setError(failure instanceof ApiError ? failure.message : 'Could not load the employee.'))
  }, [id])

  if (error) return <p className="form-error" role="alert">{error}</p>
  if (!employee) return <p className="muted"><Loading /></p>
  const p = (employee.profile ?? {}) as Record<string, unknown>
  const t = (key: string) => (typeof p[key] === 'string' ? (p[key] as string) : '')
  const d = (key: string) => day(t(key))
  /** "Code (date)" of the other record of a rehired person (`_rehiredAs` on the old one, `_rehireOf` on the new one). */
  const link = (key: string) => { const other = p[key] as { code?: string; on?: string; left?: string } | undefined; return other?.code ? `${other.code}${other.on || other.left ? ` (${other.on || other.left})` : ''}` : '' }
  const photo = t('_photo')
  const printed = new Date().toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })

  return (
    <div className="rep-page">
      <div className="rep-bar no-print">
        <button type="button" className="link-btn" onClick={onClose}>&laquo; Back</button>
        <Button size="sm" onClick={() => window.print()}>Print</Button>
        <Button size="sm" variant="ghost" onClick={() => window.print()}>PDF</Button>
      </div>
      <div className="rep-head">
        <div><b>{app.company}</b><div className="muted">Print date: {printed}</div><div className="muted">Printed by: {app.account?.name}</div></div>
        <h2>Employee Profile</h2>
      </div>
      <h1 className="rep-name">{employee.name}</h1>
      <div className="rep-top">
        <Block title="General Information" pairs={[
          ['Employee Code', employee.code], ['Punch Code', employee.punch], ['First Name', t('FirstName')], ['Last Name', t('LastName')],
          ['Father Name', t('FatherName')], ['Email', employee.username], ['Manager', employee.reports_to], ['Mobile No', t('MobileNo')], ['User Name', employee.username],
        ]} />
        <div className="emp-avatar large">{photo ? <img src={photo} alt={employee.name} /> : <span aria-hidden="true">&#128100;</span>}</div>
      </div>
      <Block title="Additional Information" pairs={[
        ['Marital Status', t('MaritalStatus')], ['Gender', t('Gender')], ['Date Of Birth', day(employee.birthday)], ['Place Of Birth', t('PlaceOfBirth')],
        ['Nationality', t('Nationality')], ['Religion', t('Religion')], ['Address', t('Address')], ['State', t('State')], ['ZipCode', t('ZipCode')],
        ['Processing Entity', t('ProcessingEntity')], ['Emerg C.Person', t('EmergencyContactPerson')], ['Relationship', t('RelationShip')], ['Emerg Number', t('RelativeMobileNo')], ['Family Code', t('FamilyCode')],
      ]} />
      <Block title="Government Registration" pairs={[
        ['Cnic NO', employee.cnic], ['Cnic Issuance Date', d('CnicIssuanceDate')], ['Cnic Expiry Date', d('CnicExpiryDate')], ['EOBI Reg No', t('EobiRegistrationNo')],
        ['EOBI Entry Date', d('EobiEntryDate')], ['Social Security No', t('SocialSecurityNo')], ['Passport No', t('PassportNo')], ['Passport Issuance Date', d('PassportIssuanceDate')],
        ['Passport Expiry Date', d('PassportExpiryDate')], ['Visa No', t('VisaNo')], ['Visa Issuance Date', d('VisaIssuanceDate')], ['Visa Expiry Date', d('VisaExpiryDate')],
        ['Emirates ID', employee.emirates_id], ['Emirates ID Issuance Date', d('EmiratesIDIssuanceDate')], ['Emirates ID Expiry Date', d('EmiratesIDExpiryDate')], ['NTN No', t('NTNNo')],
      ]} />
      <Block title="Health Insurance" pairs={[
        ['Insurance Title', t('InsuranceTitle')], ['Health Insurance Policy Number', t('HealthInsurancePolicyNumber')],
        ['Health Insurance Policy Issuance Date', d('HealthInsurancePolicyIssuanceDate')], ['Health Insurance Policy Expiry Date', d('HealthInsurancePolicyExpiryDate')],
      ]} />
      <Block title="Company Information" pairs={[
        ['Country', employee.country], ['Province', employee.province], ['City', employee.city], ['Area', employee.area], ['Station', employee.station],
        ['Department', employee.department_name ?? ''], ['Sub Department', employee.sub_department], ['Employee Group', employee.employee_group], ['Division', employee.division],
        ['Grade', employee.grade], ['Designation', employee.designation], ['Employee Status', employee.employment_status], ['Vendor', employee.vendor], ['Region', t('Region')],
        ['Cost Center', t('CostCenter')], ['Joining Date', day(employee.joining_date)], ['Confirmation Date', d('ConfirmationDate')], ['Resign Date', d('ResignDate')],
        ['Leaving Date', d('LeavingDate')], ['Leaving Reason', t('LeavingReason')],
        ['Previous Employee Code', t('PreviousCode')], ['Rehired As', link('_rehiredAs')], ['Rehired From', link('_rehireOf')],
      ]} />
      <section className="rep-block">
        <h3>Academic Qualification</h3>
        <table className="wide">
          <thead><tr><th>S#</th><th>University/Institute</th><th>Qualification Level</th><th>Field Of Study</th><th>Grade/CGPA</th><th>Date From</th><th>Date To</th><th>Majors</th><th>Summary</th></tr></thead>
          <tbody>
            {rows(p._education).map((row, index) => <tr key={index}><td>{index + 1}</td><td>{row.institute}</td><td>{row.qualification}</td><td>{row.field}</td><td>{row.grade}</td><td>{row.from}</td><td>{row.to}</td><td>{row.majors}</td><td>{row.description}</td></tr>)}
            {rows(p._education).length ? null : <tr><td colSpan={9} className="empty">No Record Found</td></tr>}
          </tbody>
        </table>
      </section>
      <section className="rep-block">
        <h3>Experience</h3>
        <table className="wide">
          <thead><tr><th>S#</th><th>Organisation</th><th>Designation</th><th>Job Field</th><th>Experience</th><th>Reason For Leaving</th><th>Summary</th></tr></thead>
          <tbody>
            {rows(p._work_history).map((row, index) => <tr key={index}><td>{index + 1}</td><td>{row.organization}</td><td>{row.designation}</td><td>{row.jobField}</td><td>{row.experience || experienceText(row.start, row.end, row.current === 'Yes') || '--'}</td><td>{row.reason}</td><td>{row.description}</td></tr>)}
            {rows(p._work_history).length ? null : <tr><td colSpan={7} className="empty">No Record Found</td></tr>}
          </tbody>
        </table>
      </section>
    </div>
  )
}

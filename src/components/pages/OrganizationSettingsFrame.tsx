import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { ApiError, api } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Loading } from '../ui/Loading'
import { Panel } from '../ui/Panel'

/** The screens the original reaches from the left menu inside Organization Settings, in its order. */
export const ORG_SETTINGS_TABS: [string, string][] = [
  ['OrganizationSetting', 'System Configuration'], ['customFields', 'Custom Fields'], ['companySettings', 'Company Settings'], ['biometricDeviceSettings', 'Biometric Device Settings'],
  ['documentManagement', 'Document Management'], ['IdCardTemplate', 'Card Template'], ['emailDomainSetting', 'Email Domain Setting'], ['emailSettings', 'Email Settings'],
]
export const ORG_SETTINGS_IDS = new Set(ORG_SETTINGS_TABS.map(([id]) => id))

/** Organization Settings: a menu of its own on the left and the chosen screen on the right. */
export function OrganizationSettingsFrame({ children }: { children: ReactNode }) {
  return (
    <section className="panel org-settings">
      <header className="panel-head"><h1>Organization Settings</h1></header>
      <div className="const-layout">
        <nav className="const-nav" aria-label="Organization Settings">
          {ORG_SETTINGS_TABS.map(([id, label]) => <NavLink key={id} to={`/organization/${id}`}>{label}</NavLink>)}
        </nav>
        <div className="const-main">{children}</div>
      </div>
    </section>
  )
}

type Flag = { key: string; label: string; on: boolean }
/** The switches of System Configuration, by section, with the position each starts in. */
const SECTIONS: { title: string; flags: Flag[] }[] = [
  { title: 'Attendance', flags: [
    { key: 'calculateBreak', label: 'Calculates Break of Employees', on: false },
    { key: 'excludeBreakFromWorkingHours', label: 'Exclude Break Time From Working Hours', on: true },
    { key: 'askReasonOnBreak', label: 'When Avail Break then ask for Reason', on: false },
  ] },
  { title: 'Leave', flags: [
    { key: 'leaveAbsentShiftWise', label: 'Apply Leave/Absent Shift Wise', on: false },
    { key: 'previousEmployeeLeaveQuota', label: 'Allow to Create Previous Employee Wise Leave Quota', on: true },
    { key: 'checkPayrollOnCompensationLeave', label: 'Check Payroll Creation when Compensation leave is requested', on: true },
  ] },
  { title: 'Payroll', flags: [
    { key: 'absentDeductionInTax', label: 'Include Absent Deduction In Tax Calculation', on: true },
    { key: 'restrictFutureAllowanceDeduction', label: 'Restrict To Request Allowance/Deduction For Future Days', on: false },
    { key: 'allowanceDeductionInEstimatedSalary', label: 'Include Allowance And Deduction In Estimated Salary', on: false },
  ] },
  { title: 'Employee', flags: [
    { key: 'enterPunchCode', label: 'Allow to Enter Employee Punch Code When Creating new Employee', on: true },
    { key: 'autoGenerateCodes', label: 'Auto Generate Employee Code and Punch Code', on: false },
    { key: 'askSalaryOnCreation', label: 'Ask For Salary On Employee Creation', on: true },
  ] },
  { title: 'Dashboard', flags: [
    { key: 'showAllFilters', label: 'Show All Filters in Application', on: true },
    { key: 'dashboardTileByModule', label: 'Show Dashboard Tile On the Basis Of Modules', on: false },
    { key: 'twoFactorAuthentication', label: 'Show Two Factor Authentication', on: false },
  ] },
  { title: 'Employee Separation', flags: [
    { key: 'leaveDeductionOnFnF', label: 'Is Leave Deduction on FnF', on: false },
  ] },
]

const SCREEN = 'org-system-config'

/** Organization Settings > System Configuration: company-wide switches in sections. A switch saves as soon as it is moved. */
export function SystemConfiguration() {
  const app = useApp()
  const [values, setValues] = useState<Record<string, string> | null>(null)
  const [open, setOpen] = useState<string>('Attendance')
  const [error, setError] = useState('')

  const load = useCallback(() => api<Record<string, string>>(`/settings/${SCREEN}`).then(setValues).catch((failure) => { setValues({}); setError(failure instanceof ApiError ? failure.message : 'Could not load the settings.') }), [])
  useEffect(() => { void load() }, [load])

  const isOn = (flag: Flag) => (values?.[flag.key] ? values[flag.key] === 'Yes' : flag.on)
  const toggle = async (flag: Flag) => {
    const next = isOn(flag) ? 'No' : 'Yes'
    setValues((current) => ({ ...(current ?? {}), [flag.key]: next }))
    try {
      await api(`/settings/${SCREEN}`, { method: 'PUT', body: { values: { [flag.key]: next } } })
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not save the setting.', 'bad')
      void load()
    }
  }

  return (
    <Panel title="System Configuration">
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {values === null ? <Loading /> : (
        <div className="sys-config">
          {SECTIONS.map((section) => (
            <div key={section.title} className={`sys-section${open === section.title ? ' open' : ''}`}>
              <button type="button" className="sys-head" aria-expanded={open === section.title} onClick={() => setOpen(open === section.title ? '' : section.title)}>
                <span>{section.title}</span><span aria-hidden="true">{open === section.title ? '▾' : '◂'}</span>
              </button>
              {open === section.title ? (
                <div className="sys-body">
                  <table className="wide slim">
                    <thead><tr><th>S#</th><th>Description</th><th>Status</th></tr></thead>
                    <tbody>
                      {section.flags.map((flag, index) => (
                        <tr key={flag.key}>
                          <td>{index + 1}</td>
                          <td><span className="sys-label">{flag.label}</span></td>
                          <td>
                            <button type="button" role="switch" aria-checked={isOn(flag)} aria-label={flag.label} className={`cfg-switch${isOn(flag) ? ' on' : ''}`} onClick={() => void toggle(flag)}>
                              <i aria-hidden="true" /><span>{isOn(flag) ? 'ON' : 'OFF'}</span>
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </Panel>
  )
}
